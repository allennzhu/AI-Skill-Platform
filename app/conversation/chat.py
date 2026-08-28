import re

from app.api.errors import AppError
from app.config import Settings
from app.llm.credentials import get_request_llm_client
from app.models.runtime import RuntimeResult
from app.runtime.session import SessionStore
_MD_HEADER_RE = re.compile(r"^#{1,6}\s*", re.MULTILINE)
_MD_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_MD_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")
_MD_CODE_FENCE_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)
_MD_INLINE_CODE_RE = re.compile(r"`([^`]+)`")


def format_for_feishim(text: str) -> str:
    """飞书 text 消息不渲染 Markdown，去掉常见标记避免原样露出。"""
    cleaned = (text or "").strip()
    if not cleaned:
        return cleaned
    cleaned = _MD_CODE_FENCE_RE.sub("", cleaned)
    cleaned = _MD_HEADER_RE.sub("", cleaned)
    cleaned = _MD_BOLD_RE.sub(r"\1", cleaned)
    cleaned = _MD_ITALIC_RE.sub(r"\1", cleaned)
    cleaned = _MD_INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


class ChatService:
    def __init__(        self,
        sessions: SessionStore,
        settings: Settings,
        llm=None,
    ) -> None:
        self.sessions = sessions
        self.settings = settings
        self.llm = llm

    def reply(self, session_id: str | None, user_message: str) -> RuntimeResult:
        session = self.sessions.get(session_id) if session_id else None
        if session is None:
            session = self.sessions.create(session_id)

        self.sessions.append_message(session, "user", user_message)
        self.sessions.trim_messages(session, self.settings.chat_history_limit)

        system = self.settings.resolve_chat_system_prompt()
        messages = [{"role": "system", "content": system}, *session.messages]
        client = self.llm or get_request_llm_client()
        try:
            reply = client.complete_messages(
                messages,
                temperature=self.settings.chat_temperature,
            )
            reply = format_for_feishim(reply)
        except AppError as exc:
            if session.messages and session.messages[-1]["role"] == "user":
                session.messages.pop()
            self.sessions.save(session)
            return RuntimeResult(
                session_id=session.session_id,
                status="llm_error",
                reply=exc.message,
            )

        self.sessions.append_message(session, "assistant", reply)
        self.sessions.save(session)
        return RuntimeResult(
            session_id=session.session_id,
            status="chat",
            reply=reply,
        )
