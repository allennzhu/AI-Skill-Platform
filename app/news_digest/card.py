from __future__ import annotations

from zoneinfo import ZoneInfo

from app.news_digest.models import Article, DigestPayload

_SHANGHAI = ZoneInfo("Asia/Shanghai")

SOURCE_HOME_URLS: dict[str, str] = {
    "zhiding_physical_ai": "https://www.zhiding.cn/physical-ai/",
    "zaker_physical_ai": "https://www.myzaker.com/?_search=%E7%89%A9%E7%90%86AI",
    "qbitai_robotics": "https://www.qbitai.com/",
    "techcrunch_ai": "https://techcrunch.com/category/artificial-intelligence/",
    "robotics_tomorrow": "https://www.roboticstomorrow.com/",
    "newatlas_robotics": "https://newatlas.com/robotics/",
    "theverge_ai": "https://www.theverge.com/ai-artificial-intelligence",
    "wired_ai": "https://www.wired.com/tag/artificial-intelligence/",
    "mit_tr_ai": "https://www.technologyreview.com/topic/artificial-intelligence/",
    "ars_technica": "https://arstechnica.com/",
    "ieee_ai": "https://spectrum.ieee.org/topic/artificial-intelligence",
    "bbc_tech": "https://www.bbc.com/news/technology",
    "nvidia_physical_ai": "https://blogs.nvidia.cn/",
    "nvidia_newsroom": "https://nvidianews.nvidia.com/",
    "ieee_robotics": "https://spectrum.ieee.org/topic/robotics",
    "arxiv_physical_ai": "https://arxiv.org/",
    "huggingface_blog": "https://huggingface.co/blog",
    "ue_80lv": "https://80.lv/",
    "ue_cgchannel": "https://www.cgchannel.com/",
    "ue_forums": "https://forums.unrealengine.com/",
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
    channel_tag = "行业资讯" if payload.channel == "news" else "技术情报"
    elements: list[dict] = []

    if payload.insight:
        insight_title = "今日资讯看点" if payload.channel == "news" else "今日技术看点"
        elements.append(
            {
                "tag": "markdown",
                "content": f"**{insight_title}**\n{payload.insight}",
            }
        )
        elements.append({"tag": "hr"})

    elements.append(
        {
            "tag": "markdown",
            "content": f"**精选{channel_tag}** · 共 {len(payload.items)} 条",
        }
    )

    for idx, item in enumerate(payload.items, start=1):
        snippet = (item.snippet or "").strip() or "（暂无摘要，点击原文查看）"
        topic_line = ""
        if item.topics:
            topic_line = "标签：" + " · ".join(item.topics[:4]) + "\n"
        block = "\n".join(
            [
                f"**{idx}. [{item.title}]({item.url})**",
                _source_line(item),
                f"{topic_line}> {snippet}",
            ]
        )
        elements.append({"tag": "markdown", "content": block})
        if idx < len(payload.items):
            elements.append({"tag": "hr"})

    elements.append(
        {
            "tag": "markdown",
            "content": "_标题与「阅读原文」可跳转 · 摘要均为中文 AI 阅读_",
        }
    )

    return {
        "schema": "2.0",
        "config": {"update_multi": True, "width_mode": "fill"},
        "header": {
            "template": "blue" if payload.channel == "news" else "turquoise",
            "title": {"tag": "plain_text", "content": title},
            "subtitle": {"tag": "plain_text", "content": payload.subtitle},
        },
        "body": {"direction": "vertical", "elements": elements},
    }
