from __future__ import annotations

import httpx

from app.news_digest.collectors.rss_util import fetch_feed
from app.news_digest.keywords import title_matches
from app.news_digest.models import Article

FEED = "https://huggingface.co/blog/feed.xml"
HOME = "https://huggingface.co/blog"


class HuggingFaceBlogCollector:
    source_id = "huggingface_blog"
    source_name = "Hugging Face Blog"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        items = fetch_feed(
            FEED,
            http=http,
            source_id=self.source_id,
            source_name=self.source_name,
            source_home_url=HOME,
            limit=30,
        )
        return [a for a in items if title_matches(a.title)][:12]
