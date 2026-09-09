from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx

from app.api.errors import AppError
from app.config import Settings, get_settings


@dataclass
class ToolInvokeResult:
    status: str
    data: Any = None
    reply: str | None = None
    candidates: list[dict[str, Any]] = field(default_factory=list)
    resolved_entities: dict[str, Any] = field(default_factory=dict)


class BizToolClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def invoke(
        self,
        tool_id: str,
        params: dict[str, Any] | None,
        *,
        user_id: int,
    ) -> ToolInvokeResult:
        if user_id <= 0:
            raise AppError("unauthorized", "operator user id required for tools", status_code=401)
        if not self.settings.biz_base_url or not self.settings.biz_internal_secret:
            raise AppError(
                code="llm_error",
                message="Agent 未配置 BIZ_BASE_URL / BIZ_INTERNAL_SECRET",
                status_code=502,
            )
        url = f"{self.settings.biz_base_url.rstrip('/')}/internal_api/agent_tools/invoke"
        try:
            response = httpx.post(
                url,
                headers={
                    "X-Internal-Secret": self.settings.biz_internal_secret,
                    "X-Internal-User-Id": str(user_id),
                    "Content-Type": "application/json",
                },
                json={"tool_id": tool_id, "params": params or {}},
                timeout=self.settings.biz_resolve_timeout_seconds,
            )
            body = response.json()
        except httpx.HTTPError as exc:
            raise AppError(code="llm_error", message=f"工具调用失败：{exc}", status_code=502) from exc

        code = body.get("code")
        if response.status_code == 403 or code == 403:
            raise AppError(code="llm_error", message="51PM 拒绝工具调用（403）", status_code=502)
        if code != 0:
            raise AppError(
                code="llm_error",
                message=str(body.get("msg") or "工具调用失败"),
                status_code=502,
            )
        data = body.get("data") or {}
        return ToolInvokeResult(
            status=str(data.get("status") or "error"),
            data=data.get("data"),
            reply=data.get("reply"),
            candidates=list(data.get("candidates") or []),
            resolved_entities=dict(data.get("resolved_entities") or {}),
        )

    def list_capabilities_text(self, *, user_id: int) -> str:
        result = self.invoke("meta.list_capabilities", {}, user_id=user_id)
        if result.reply:
            return result.reply
        if isinstance(result.data, dict):
            return str(result.data.get("text") or "")
        return "暂无可查询能力。"
