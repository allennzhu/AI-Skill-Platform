import re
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
from app.tools.orchestrator import ToolOrchestrator


DATA_QUERY_HINTS = (
    "产能",
    "部门产能",
    "剩余工时",
    "工时",
    "bug",
    "缺陷",
    "项目列表",
    "项目详情",
    "项目动态",
    "项目成本",
    "成本",
    "你能查",
    "查什么",
    "qa",
    "查询",
    "递交",
)

DATA_QUERY_INTENT = "data_query"
_SJ_REPLY_RE = re.compile(r"^\s*SJ\d+\s*$", re.IGNORECASE)

# 依赖 Web 端装配 context 的 Skill；飞书/闲聊入口改走 data_query 工具
WEB_CONTEXT_SKILLS = frozenset({
    "dept_capacity_ai_analysis",
    "project_cost_ai_analysis",
    "qa_board_analysis",
    "project_progress_ai_summary",
    "qa_notes_ai_fill",
})


class ConversationController:
    def __init__(
        self,
        runtime: RuntimeService,
        llm: LLMClient | None = None,
        chat_service: ChatService | None = None,
        tool_orchestrator: ToolOrchestrator | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.runtime = runtime
        self.llm = llm
        self.chat_service = chat_service
        self.tool_orchestrator = tool_orchestrator
        self.settings = settings or get_settings()

    def _tools(self) -> ToolOrchestrator:
        if self.tool_orchestrator is None:
            self.tool_orchestrator = ToolOrchestrator(self.runtime.sessions, self.settings)
        return self.tool_orchestrator

    def _data_query_catalog_line(self) -> str:
        return (
            f"- {DATA_QUERY_INTENT}: 查询 51PM 业务数据（工时统计、项目列表、用户搜索、部门产能、Bug、QA 指标等）。"
            " 用户问「查一下」「多少」「列表」「统计」「对比」「产能分析」「产能面板」「你能查什么」等数据类问题时使用；"
            "不要用于写工作总结或填工时；不要选 dept_capacity_ai_analysis（那是 Web 端专用）。"
            "\n  slots: none"
        )

    def _should_use_tools_instead_of_skill(self, intent: str, slots: dict[str, Any]) -> bool:
        if not self.settings.tools_enabled:
            return False
        if intent in WEB_CONTEXT_SKILLS and not slots.get("context"):
            return True
        return False

    def _looks_like_data_query(self, message: str) -> bool:
        text = message.strip()
        if not text:
            return False
        if _SJ_REPLY_RE.match(text):
            return True
        if "总结" in text and "产能" not in text and "工时" not in text:
            return False
        lowered = text.lower()
        return any(h in text or h in lowered for h in DATA_QUERY_HINTS)

    def _reset_skill_session(self, session) -> None:
        session.intent = None
        session.slots = {}
        self.runtime.sessions.save(session)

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
            self.runtime.registry.prompt_catalog() + "\n" + self._data_query_catalog_line(),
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

        session = self.runtime.sessions.get(session_id) if session_id else None

        if self.settings.tools_enabled and session:
            if session.pending_tool_call or session.pending_disambiguation:
                self.runtime.sessions.clear_messages(session)
                return self._tools().run(message, session.session_id)

        if self.settings.tools_enabled and self._looks_like_data_query(message):
            skill_intents = {"work_hours_ai_summary", "moment_meeting_ai_fill"}
            pending_skill = session and session.intent in skill_intents
            if intent not in skill_intents and not pending_skill:
                if session and session.intent in WEB_CONTEXT_SKILLS:
                    self.runtime.sessions.clear_messages(session)
                    self._reset_skill_session(session)
                return self._tools().run(message, session_id)

        if (
            session
            and session.intent in WEB_CONTEXT_SKILLS
            and not session.slots.get("context")
            and ToolOrchestrator._is_clarification_question(message)
        ):
            return RuntimeResult(
                session_id=session.session_id,
                status="need_slot",
                intent="data_query",
                reply=(
                    "在飞书里请直接说想查的数据，例如："
                    "「web端开发 部门产能」「张三 这周工时」「6月 QA 指标」。"
                ),
            )

        if intent == DATA_QUERY_INTENT:
            if not self.settings.tools_enabled:
                return self._unknown_result(session_id, intent, slots, execute=execute)
            if session:
                self.runtime.sessions.clear_messages(session)
            return self._tools().run(message, session_id)

        if self._should_use_tools_instead_of_skill(intent, slots):
            session = self.runtime.sessions.get(session_id) if session_id else None
            if session:
                self.runtime.sessions.clear_messages(session)
                self._reset_skill_session(session)
            return self._tools().run(message, session_id)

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
