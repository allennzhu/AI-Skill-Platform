from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.news_digest.models import DigestPayload

_SHANGHAI = ZoneInfo("Asia/Shanghai")


def build_blue_header_card(payload: DigestPayload) -> dict:
    local = payload.generated_at
    if local.tzinfo is None:
        local = local.replace(tzinfo=_SHANGHAI)
    else:
        local = local.astimezone(_SHANGHAI)

    title = f"{local.month}月{local.day}日 {payload.slot_label}"
    elements: list[dict] = []

    if payload.insight:
        elements.append(
            {
                "tag": "markdown",
                "content": f"**今日看点**\n{payload.insight}",
            }
        )

    elements.append(
        {
            "tag": "markdown",
            "content": f"精选资讯 · {len(payload.items)} 条",
        }
    )

    for idx, item in enumerate(payload.items, start=1):
        snippet = (item.snippet or "").strip()
        lines = [f"**{idx}. [{item.title}]({item.url})**", item.source_name]
        if snippet:
            lines.append(snippet)
        elements.append({"tag": "markdown", "content": "\n".join(lines)})

    elements.append(
        {
            "tag": "markdown",
            "content": f"点击标题可跳转原文 · 共 {len(payload.items)} 条",
        }
    )

    return {
        "schema": "2.0",
        "config": {"update_multi": True, "width_mode": "fill"},
        "header": {
            "template": "blue",
            "title": {"tag": "plain_text", "content": title},
            "subtitle": {"tag": "plain_text", "content": "物理 AI 行业简报 · 工作日"},
        },
        "body": {"direction": "vertical", "elements": elements},
    }
