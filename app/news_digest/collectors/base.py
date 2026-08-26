from __future__ import annotations

import logging
from typing import Protocol
from urllib.parse import urljoin

import httpx

from app.news_digest.models import Article

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}

PHYSICAL_AI_KEYWORDS = (
    "物理AI",
    "物理 AI",
    "Physical AI",
    "具身",
    "人形机器人",
    "机器人",
    "世界模型",
    "自动驾驶",
)


class Collector(Protocol):
    source_id: str
    source_name: str

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]: ...


def decode_response_text(resp: httpx.Response) -> str:
    for enc in (resp.charset_encoding, "utf-8", "gbk", "gb2312"):
        if not enc:
            continue
        try:
            return resp.content.decode(enc)
        except UnicodeDecodeError:
            continue
    return resp.content.decode("utf-8", errors="replace")


def absolutize(base: str, href: str) -> str:
    if href.startswith("//"):
        return "https:" + href
    return urljoin(base, href)


def title_matches_keywords(title: str, keywords: tuple[str, ...] = PHYSICAL_AI_KEYWORDS) -> bool:
    return any(k.lower() in title.lower() for k in keywords)


def get_collector(source_id: str) -> Collector:
    from app.news_digest.collectors import (
        gg_robot,
        jiqizhixin,
        qbitai,
        zaker,
        zhiding,
    )

    mapping: dict[str, Collector] = {
        zhiding.ZhidingPhysicalAICollector.source_id: zhiding.ZhidingPhysicalAICollector(),
        zaker.ZakerPhysicalAICollector.source_id: zaker.ZakerPhysicalAICollector(),
        jiqizhixin.JiqizhixinEmbodiedCollector.source_id: jiqizhixin.JiqizhixinEmbodiedCollector(),
        qbitai.QbitaiRoboticsCollector.source_id: qbitai.QbitaiRoboticsCollector(),
        gg_robot.GgRobotCollector.source_id: gg_robot.GgRobotCollector(),
    }
    if source_id not in mapping:
        raise KeyError(f"unknown source_id: {source_id}")
    return mapping[source_id]


def collect_all(
    source_ids: list[str],
    *,
    http: httpx.Client,
    lookback_hours: int,
) -> list[Article]:
    articles: list[Article] = []
    for source_id in source_ids:
        try:
            collector = get_collector(source_id)
            articles.extend(collector.fetch(http=http, lookback_hours=lookback_hours))
        except Exception:
            logger.exception("collector failed for %s", source_id)
    return articles
