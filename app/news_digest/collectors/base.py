from __future__ import annotations

import logging
from typing import Protocol
from urllib.parse import urljoin

import httpx

from app.news_digest.keywords import title_matches as _title_matches
from app.news_digest.models import Article

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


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


def title_matches_keywords(title: str, keywords: tuple[str, ...] | None = None) -> bool:
    """兼容旧调用；优先走可配置关键词表。"""
    if keywords is None:
        return _title_matches(title)
    lower = title.lower()
    return any(k.lower() in lower for k in keywords)


def get_collector(source_id: str) -> Collector:
    from app.news_digest.collectors import (
        arxiv_pai,
        huggingface,
        ieee,
        international_news,
        nvidia,
        nvidia_news,
        qbitai,
        techcrunch,
        unreal_engine,
        zaker,
        zhiding,
    )

    mapping: dict[str, Collector] = {
        zhiding.ZhidingPhysicalAICollector.source_id: zhiding.ZhidingPhysicalAICollector(),
        zaker.ZakerPhysicalAICollector.source_id: zaker.ZakerPhysicalAICollector(),
        qbitai.QbitaiRoboticsCollector.source_id: qbitai.QbitaiRoboticsCollector(),
        nvidia.NvidiaPhysicalAICollector.source_id: nvidia.NvidiaPhysicalAICollector(),
        nvidia_news.NvidiaNewsroomCollector.source_id: nvidia_news.NvidiaNewsroomCollector(),
        arxiv_pai.ArxivPhysicalAICollector.source_id: arxiv_pai.ArxivPhysicalAICollector(),
        huggingface.HuggingFaceBlogCollector.source_id: huggingface.HuggingFaceBlogCollector(),
        ieee.IeeeRoboticsCollector.source_id: ieee.IeeeRoboticsCollector(),
        techcrunch.TechCrunchAICollector.source_id: techcrunch.TechCrunchAICollector(),
        international_news.RoboticsTomorrowCollector.source_id: international_news.RoboticsTomorrowCollector,
        international_news.NewAtlasRoboticsCollector.source_id: international_news.NewAtlasRoboticsCollector,
        international_news.TheVergeAICollector.source_id: international_news.TheVergeAICollector,
        international_news.WiredAICollector.source_id: international_news.WiredAICollector,
        international_news.MitTrAICollector.source_id: international_news.MitTrAICollector,
        international_news.ArsTechnicaCollector.source_id: international_news.ArsTechnicaCollector,
        international_news.IeeeSpectrumAICollector.source_id: international_news.IeeeSpectrumAICollector,
        international_news.BbcTechCollector.source_id: international_news.BbcTechCollector,
        unreal_engine.Level80UECollector.source_id: unreal_engine.Level80UECollector(),
        unreal_engine.CGChannelUECollector.source_id: unreal_engine.CGChannelUECollector(),
        unreal_engine.UnrealForumsCollector.source_id: unreal_engine.UnrealForumsCollector(),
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
