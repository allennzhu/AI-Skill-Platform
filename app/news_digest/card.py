from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.news_digest.models import Article, DigestPayload

_SHANGHAI = ZoneInfo("Asia/Shanghai")

# 来源站点入口（列表/频道页），用于卡片「来源」可点击
SOURCE_HOME_URLS: dict[str, str] = {
    "zhiding_physical_ai": "https://www.zhiding.cn/files/klist-0-357853-1.htm",
    "zaker_physical_ai": "https://www.myzaker.com/?_search=%E7%89%A9%E7%90%86AI",
    "jiqizhixin_embodied": "https://www.jiqizhixin.com/",
    "qbitai_robotics": "https://www.qbitai.com/",
    "gg_robot": "https://www.gg-robot.com/",
}


def _source_line(item: Article) -> str:
    home = (item.source_home_url or SOURCE_HOME_URLS.get(item.source_id) or "").strip()
    if home:
        return f"来源：[{item.source_name}]({home})　[阅读原文]({item.url})"
    return f"来源：{item.source_name}　[阅读原文]({item.url})"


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
        elements.append({"tag": "hr"})

    elements.append(
        {
            "tag": "markdown",
            "content": f"**精选资讯** · 共 {len(payload.items)} 条",
        }
    )

    for idx, item in enumerate(payload.items, start=1):
        snippet = (item.snippet or "").strip() or "（暂无摘要，点击原文查看）"
        block = "\n".join(
            [
                f"**{idx}. [{item.title}]({item.url})**",
                _source_line(item),
                f"> {snippet}",
            ]
        )
        elements.append({"tag": "markdown", "content": block})
        if idx < len(payload.items):
            elements.append({"tag": "hr"})

    elements.append(
        {
            "tag": "markdown",
            "content": "_标题与「阅读原文」可跳转 · 来源链到频道页_",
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
