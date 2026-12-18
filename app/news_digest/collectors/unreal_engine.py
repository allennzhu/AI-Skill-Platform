from __future__ import annotations

import re

import httpx

from app.news_digest.collectors.rss_util import fetch_feed
from app.news_digest.models import Article

_UE_KEYWORDS = (
    "unreal",
    "ue5",
    "ue 5",
    "epic games",
    "epic ",
    "虚幻引擎",
    "虚幻5",
    "metahuman",
    "nanite",
    "lumen",
    "niagara",
    "pcg",
    "3dgs",
    "gaussian splat",
    "ray tracing",
    "rendering",
    "simulation",
    "digital twin",
)

# 过滤非中/英文的小语种社区翻译帖（如西里尔/阿拉伯/土耳其等）
_NON_EN_ZH_RE = re.compile(r"[\u0400-\u04FF\u0600-\u06FF\u0100-\u017F\u0180-\u024F]")


def _matches_ue(title: str) -> bool:
    lower = title.lower()
    return any(k in lower for k in _UE_KEYWORDS)


class Level80UECollector:
    source_id = "ue_80lv"
    source_name = "80 Level·UE/3D"
    FEED = "https://80.lv/feed"
    HOME = "https://80.lv/"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        items = fetch_feed(
            self.FEED,
            http=http,
            source_id=self.source_id,
            source_name=self.source_name,
            source_home_url=self.HOME,
            limit=30,
        )
        return [a for a in items if _matches_ue(a.title)][:12]


class CGChannelUECollector:
    source_id = "ue_cgchannel"
    source_name = "CG Channel·UE/渲染"
    FEED = "https://www.cgchannel.com/feed/"
    HOME = "https://www.cgchannel.com/"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        items = fetch_feed(
            self.FEED,
            http=http,
            source_id=self.source_id,
            source_name=self.source_name,
            source_home_url=self.HOME,
            limit=30,
        )
        return [a for a in items if _matches_ue(a.title)][:12]


class UnrealForumsCollector:
    source_id = "ue_forums"
    source_name = "Unreal Engine 官方社区"
    FEEDS = (
        "https://forums.unrealengine.com/c/general/10.rss",
        "https://forums.unrealengine.com/c/development-discussion/11.rss",
    )
    HOME = "https://forums.unrealengine.com/"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        out: list[Article] = []
        seen: set[str] = set()
        for feed in self.FEEDS:
            try:
                items = fetch_feed(
                    feed,
                    http=http,
                    source_id=self.source_id,
                    source_name=self.source_name,
                    source_home_url=self.HOME,
                    limit=20,
                )
            except Exception:
                continue
            for a in items:
                if a.url in seen:
                    continue
                if _NON_EN_ZH_RE.search(a.title):
                    continue
                if not _matches_ue(a.title):
                    continue
                seen.add(a.url)
                out.append(a)
        return out[:12]
