from __future__ import annotations

import httpx

from app.news_digest.collectors.rss_util import fetch_feed
from app.news_digest.keywords import title_matches
from app.news_digest.models import Article

FEED = "https://techcrunch.com/category/artificial-intelligence/feed/"
HOME = "https://techcrunch.com/category/artificial-intelligence/"


class TechCrunchAICollector:
    source_id = "techcrunch_ai"
    source_name = "TechCrunch AI"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        items = fetch_feed(
            FEED,
            http=http,
            source_id=self.source_id,
            source_name=self.source_name,
            source_home_url=HOME,
            limit=40,
        )
        # AI 大类很宽，必须命中 Physical AI 相关关键词
        return [a for a in items if title_matches(a.title)][:12]
