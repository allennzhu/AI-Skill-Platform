from typing import Any

from app.api.errors import AppError
from app.config import Settings, get_settings
from app.conversation.chat import ChatService
from app.llm.client import LLMClient
from app.llm.credentials import get_request_llm_client
from app.llm.parse import parse_intent_json
from app.llm.prompt import build_system_prompt
from app.models.runtime import RuntimeResult
from app.runtime.service import RuntimeService


class ConversationController:
    def __init__(
        self,
        runtime: RuntimeService,
        llm: LLMClient | None = None,
        chat_service: ChatService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.runtime = runtime
        self.llm = llm
        self.chat_service = chat_service
        self.settings = settings or get_settings()

    def _parse_message(
        self,
        message: str,
        session_id: str | None,
        today: str | None = None,
    ) -> RuntimeResult | dict[str, Any]:
        if not message or not message.strip():
            raise AppError("bad_request", "message is required")

        pending = self.runtime.sessions.get(session_id) if session_id else None
        pending_intent = pending.intent if pending else None
        pending_slots = dict(pending.slots) if pending else None
        missing_slots = None
        if pending and pending.intent:
            registered = self.runtime.registry.get(pending.intent)
            if registered:
                missing_slots = self.runtime.slot_manager.missing(
                    registered.manifest.required_slots,
                    pending.slots,
                )

        system = build_system_prompt(
            self.runtime.registry.prompt_catalog(),
            today=today,
            pending_intent=pending_intent,
            pending_slots=pending_slots,
            missing_slots=missing_slots,
        )
        try:
            client = self.llm or get_request_llm_client()
            raw = client.complete(system, message)
            return parse_intent_json(raw)
        except AppError as exc:
            if exc.code != "llm_error":
                raise
            session = (
                self.runtime.sessions.get(session_id)
                if session_id
                else None
            )
            if session is None:
                session = self.runtime.sessions.create(session_id)
            return RuntimeResult(
                session_id=session.session_id,
                status="llm_error",
                reply=exc.message,
            )

    def _unknown_result(
        self,
        session_id: str | None,
        intent: str,
        slots: dict[str, Any],
        *,
        execute: bool,
    ) -> RuntimeResult:
        session = self.runtime.sessions.get(session_id) if session_id else None
        if session is None:
            session = self.runtime.sessions.create(session_id)
        self.runtime.sessions.merge_slots(session, intent, slots)
        self.runtime.sessions.save(session)
        reply = None
        if not execute:
            reply = (
                "暂时无法处理这句话，请换一种说法，或说明你想做工作总结、填工时还是确认工时。"
            )
        return RuntimeResult(
            session_id=session.session_id,
            status="unknown_intent",
            intent=intent,
            slots=dict(session.slots),
            reply=reply,
        )

    def _dispatch(
        self,
        parsed: dict[str, Any],
        message: str,
        session_id: str | None,
        *,
        execute: bool,
    ) -> RuntimeResult:
        intent = parsed["intent"]
        slots = parsed.get("slots") or {}

        if intent == "unknown":
            if not self.settings.chat_enabled:
                return self._unknown_result(session_id, intent, slots, execute=execute)
            chat_svc = self.chat_service or ChatService(
                self.runtime.sessions,
                self.settings,
            )
            return chat_svc.reply(session_id, message)

        session = self.runtime.sessions.get(session_id) if session_id else None
        if session:
            self.runtime.sessions.clear_messages(session)

        if execute:
            return self.runtime.run(intent, slots, session_id)
        return self.runtime.route(intent, slots, session_id)

    def handle_chat(
        self,
        message: str,
        session_id: str | None,
        today: str | None = None,
    ) -> RuntimeResult:
        parsed = self._parse_message(message, session_id, today)
        if isinstance(parsed, RuntimeResult):
            return parsed
        return self._dispatch(parsed, message, session_id, execute=True)

    def handle_route(
        self,
        message: str,
        session_id: str | None,
        today: str | None = None,
    ) -> RuntimeResult:
        parsed = self._parse_message(message, session_id, today)
        if isinstance(parsed, RuntimeResult):
            return parsed
        return self._dispatch(parsed, message, session_id, execute=False)
