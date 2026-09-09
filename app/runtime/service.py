from typing import Any

from app.api.errors import AppError
from app.models.runtime import RuntimeResult
from app.runtime.executor import SkillExecutor
from app.runtime.registry import SkillRegistry
from app.runtime.router import Router
from app.runtime.session import SessionStore
from app.runtime.slot_manager import SlotManager


class RuntimeService:
    def __init__(
        self,
        registry: SkillRegistry,
        sessions: SessionStore,
        router: Router | None = None,
        slot_manager: SlotManager | None = None,
        executor: SkillExecutor | None = None,
    ) -> None:
        self.registry = registry
        self.sessions = sessions
        self.router = router or Router(registry)
        self.slot_manager = slot_manager or SlotManager()
        self.executor = executor or SkillExecutor()

    def run(
        self,
        intent: str,
        slots: dict[str, Any],
        session_id: str | None,
    ) -> RuntimeResult:
        session = self.sessions.get(session_id) if session_id else None
        if session is None:
            session = self.sessions.create(session_id)

        self.sessions.merge_slots(session, intent, slots)

        try:
            registered = self.router.resolve(intent)
        except AppError as exc:
            if exc.code != "unknown_intent":
                raise
            self.sessions.save(session)
            return RuntimeResult(
                session_id=session.session_id,
                status="unknown_intent",
                intent=intent,
                slots=dict(session.slots),
            )

        missing_slots = self.slot_manager.missing(
            registered.manifest.required_slots,
            session.slots,
        )
        if missing_slots:
            self.sessions.save(session)
            ask = [name for name in missing_slots if name != "context"]
            if ask:
                reply = f"请补充: {', '.join(ask)}"
            elif "context" in missing_slots:
                reply = (
                    "该功能需要在 51PM Web 页面中使用。"
                    "在飞书里你可以直接问：「web端开发 部门产能」或「张三这周工时」。"
                )
            else:
                reply = f"请补充: {', '.join(missing_slots)}"
            return RuntimeResult(
                session_id=session.session_id,
                status="need_slot",
                intent=intent,
                slots=dict(session.slots),
                missing_slots=missing_slots,
                reply=reply,
            )

        response = self.executor.run(registered.skill, session.slots)
        self.sessions.save(session)
        return RuntimeResult(
            session_id=session.session_id,
            status="ok",
            intent=intent,
            slots=dict(session.slots),
            result=response.get("result"),
            reply=response.get("reply"),
        )

    def route(
        self,
        intent: str,
        slots: dict[str, Any],
        session_id: str | None,
    ) -> RuntimeResult:
        session = self.sessions.get(session_id) if session_id else None
        if session is None:
            session = self.sessions.create(session_id)

        self.sessions.merge_slots(session, intent, slots)

        try:
            registered = self.router.resolve(intent)
        except AppError as exc:
            if exc.code != "unknown_intent":
                raise
            self.sessions.save(session)
            return RuntimeResult(
                session_id=session.session_id,
                status="unknown_intent",
                intent=intent,
                slots=dict(session.slots),
            )

        missing_slots = self.slot_manager.missing(
            registered.manifest.required_slots,
            session.slots,
        )
        self.sessions.save(session)
        if missing_slots:
            labels = []
            desc_map = {item.name: item.description or item.name for item in registered.manifest.slots}
            for name in missing_slots:
                if name == "context":
                    continue
                labels.append(desc_map.get(name) or name)
            reply = ""
            ask = [name for name in missing_slots if name != "context"]
            if ask:
                reply = "还需要补充：" + "、".join(labels or ask)
            elif "context" in missing_slots:
                reply = (
                    "该功能需要在 51PM Web 页面中使用（需前端传入数据上下文）。"
                    "在飞书里你可以直接问数据查询，例如：「web端开发 部门产能」「张三这周工时」。"
                )
            return RuntimeResult(
                session_id=session.session_id,
                status="need_slot",
                intent=intent,
                slots=dict(session.slots),
                missing_slots=missing_slots,
                reply=reply,
            )
        return RuntimeResult(
            session_id=session.session_id,
            status="routed",
            intent=intent,
            slots=dict(session.slots),
        )
