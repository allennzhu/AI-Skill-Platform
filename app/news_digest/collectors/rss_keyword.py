from __future__ import annotations

import httpx

from app.news_digest.collectors.rss_util import fetch_feed
from app.news_digest.keywords import title_matches
from app.news_digest.models import Article


class RssKeywordCollector:
    """通用 RSS 采集器：标题命中 keywords 配置才保留。"""

    def __init__(
        self,
        *,
        source_id: str,
        source_name: str,
        feed: str,
        home: str,
        limit: int = 40,
        max_out: int = 15,
    ) -> None:
        self.source_id = source_id
        self.source_name = source_name
        self._feed = feed
        self._home = home
        self._limit = limit
        self._max_out = max_out

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        items = fetch_feed(
            self._feed,
            http=http,
            source_id=self.source_id,
            source_name=self.source_name,
            source_home_url=self._home,
            limit=self._limit,
        )
        return [a for a in items if title_matches(a.title)][: self._max_out]
