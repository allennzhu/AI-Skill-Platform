from __future__ import annotations

import json
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
MESSAGE_URL = "https://open.feishu.cn/open-apis/im/v1/messages"


class FeishuAPIError(RuntimeError):
    pass


class FeishuClient:
    def __init__(
        self,
        app_id: str,
        app_secret: str,
        *,
        http: httpx.Client | None = None,
    ) -> None:
        self._app_id = app_id
        self._app_secret = app_secret
        self._http = http or httpx.Client(timeout=30.0)
        self._owns_http = http is None

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def get_tenant_access_token(self) -> str:
        resp = self._http.post(
            TOKEN_URL,
            json={"app_id": self._app_id, "app_secret": self._app_secret},
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise FeishuAPIError(f"token error: {data}")
        token = data.get("tenant_access_token")
        if not token:
            raise FeishuAPIError(f"token missing in response: {data}")
        return str(token)

    def send_interactive(self, chat_id: str, card: dict[str, Any]) -> None:
        token = self.get_tenant_access_token()
        resp = self._http.post(
            MESSAGE_URL,
            params={"receive_id_type": "chat_id"},
            headers={"Authorization": f"Bearer {token}"},
            json={
                "receive_id": chat_id,
                "msg_type": "interactive",
                "content": json.dumps(card, ensure_ascii=False),
            },
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise FeishuAPIError(f"send error: {data}")

    def send_to_targets(
        self,
        chat_ids: dict[str, str],
        targets: list[str],
        card: dict[str, Any],
    ) -> list[str]:
        succeeded: list[str] = []
        errors: list[str] = []
        for key in targets:
            chat_id = chat_ids.get(key)
            if not chat_id:
                errors.append(f"{key}: missing chat_id")
                continue
            try:
                self.send_interactive(chat_id, card)
                succeeded.append(key)
            except Exception as exc:  # noqa: BLE001 — per-target isolation
                logger.warning("feishu send failed for %s: %s", key, exc)
                errors.append(f"{key}: {exc}")
        if not succeeded and errors:
            raise FeishuAPIError("; ".join(errors))
        return succeeded
