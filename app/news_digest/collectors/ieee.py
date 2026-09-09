from __future__ import annotations

import httpx

from app.news_digest.collectors.rss_util import fetch_feed
from app.news_digest.keywords import title_matches
from app.news_digest.models import Article

FEED = "https://spectrum.ieee.org/feeds/topic/robotics.rss"
HOME = "https://spectrum.ieee.org/topic/robotics"


class IeeeRoboticsCollector:
    source_id = "ieee_robotics"
    source_name = "IEEE Spectrum Robotics"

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
        matched = [a for a in items if title_matches(a.title)]
        return (matched or items)[:20]
