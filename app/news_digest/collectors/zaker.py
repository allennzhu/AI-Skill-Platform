from __future__ import annotations

import httpx
from bs4 import BeautifulSoup

from app.news_digest.collectors.base import (
    absolutize,
    decode_response_text,
    title_matches_keywords,
)
from app.news_digest.models import Article

# ZAKER 站内搜索「物理AI」；再按标题关键词过滤噪声
LIST_URL = "https://www.myzaker.com/?_search=%E7%89%A9%E7%90%86AI"


class ZakerPhysicalAICollector:
    source_id = "zaker_physical_ai"
    source_name = "ZAKER·物理AI"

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
            if "/article/" not in href and "article.php" not in href:
                continue
            title = a.get_text(" ", strip=True)
            if len(title) < 8 or not title_matches_keywords(title):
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
                )
            )
        return items
