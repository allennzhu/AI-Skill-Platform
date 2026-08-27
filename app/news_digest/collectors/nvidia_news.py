from __future__ import annotations

import httpx

from app.news_digest.collectors.rss_util import fetch_feed
from app.news_digest.keywords import title_matches
from app.news_digest.models import Article

FEED = "https://nvidianews.nvidia.com/rss.xml"
HOME = "https://nvidianews.nvidia.com/"


class NvidiaNewsroomCollector:
    source_id = "nvidia_newsroom"
    source_name = "NVIDIA Newsroom"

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
        return [a for a in items if title_matches(a.title)][:15]
