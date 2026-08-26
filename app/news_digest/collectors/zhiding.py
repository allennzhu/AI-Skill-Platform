from __future__ import annotations

from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from app.news_digest.collectors.base import absolutize, decode_response_text
from app.news_digest.models import Article

LIST_URL = "https://www.zhiding.cn/files/klist-0-357853-1.htm"


class ZhidingPhysicalAICollector:
    source_id = "zhiding_physical_ai"
    source_name = "至顶网·物理AI"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours  # published_at often absent on list pages
        resp = http.get(LIST_URL, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        html = decode_response_text(resp)
        return self.parse_html(html, base_url=str(resp.url))

    def parse_html(self, html: str, *, base_url: str = LIST_URL) -> list[Article]:
        soup = BeautifulSoup(html, "lxml")
        items: list[Article] = []
        seen: set[str] = set()
        for art in soup.select("article"):
            a = art.select_one("h3 a")
            if not a or not a.get("href"):
                continue
            title = a.get_text(" ", strip=True)
            url = absolutize(base_url, a["href"])
            if len(title) < 4:
                continue
            path = urlparse(url).path
            if "/physical-ai/" not in path and not path.endswith(".shtml"):
                continue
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
