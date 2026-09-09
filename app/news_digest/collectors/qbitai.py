from __future__ import annotations

import re
from datetime import datetime

import httpx
from bs4 import BeautifulSoup

from app.news_digest.collectors.base import (
    absolutize,
    decode_response_text,
    title_matches_keywords,
)
from app.news_digest.models import Article

LIST_URL = "https://www.qbitai.com/"
_ARTICLE_RE = re.compile(r"qbitai\.com/(\d{4})/(\d{2})/(\d+)\.html")


def _published_from_url(url: str) -> datetime | None:
    m = _ARTICLE_RE.search(url)
    if not m:
        return None
    try:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


class QbitaiRoboticsCollector:
    source_id = "qbitai_robotics"
    source_name = "量子位·机器人/具身"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        resp = http.get(LIST_URL, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        return self.parse_html(decode_response_text(resp), base_url=str(resp.url))

    def parse_html(self, html: str, *, base_url: str = LIST_URL) -> list[Article]:
        soup = BeautifulSoup(html, "lxml")
        items: list[Article] = []
        seen: set[str] = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if not _ARTICLE_RE.search(href):
                continue
            title = a.get_text(" ", strip=True) or (a.get("title") or "").strip()
            if len(title) < 6 or not title_matches_keywords(title):
                continue
            url = absolutize(base_url, href)
            if url in seen:
                continue
            seen.add(url)
            items.append(
                Article(
                    title=title,
                    url=url,
                    source_id=self.source_id,
                    source_name=self.source_name,
                    published_at=_published_from_url(url),
                )
            )
        return items
