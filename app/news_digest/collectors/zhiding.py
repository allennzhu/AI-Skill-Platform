from __future__ import annotations

from datetime import datetime
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from app.news_digest.collectors.base import absolutize, decode_response_text
from app.news_digest.models import Article

LIST_URL = "https://www.zhiding.cn/files/klist-0-357853-1.htm"
MAX_PAGES = 3


class ZhidingPhysicalAICollector:
    source_id = "zhiding_physical_ai"
    source_name = "至顶网·物理AI"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        items: list[Article] = []
        seen: set[str] = set()
        for page in range(1, MAX_PAGES + 1):
            url = LIST_URL if page == 1 else LIST_URL.replace("-1.htm", f"-{page}.htm")
            resp = http.get(url, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code != 200:
                break
            batch = self.parse_html(decode_response_text(resp), base_url=str(resp.url))
            new = 0
            for article in batch:
                if article.url in seen:
                    continue
                seen.add(article.url)
                items.append(article)
                new += 1
            if page > 1 and new == 0:
                break
        return items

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

            snippet = None
            p = art.select_one(".conts > p, p")
            if p:
                text = p.get_text(" ", strip=True)
                if len(text) >= 12:
                    snippet = text

            published_at = None
            times = art.select_one(".times")
            if times:
                raw = times.get_text(strip=True)
                try:
                    published_at = datetime.strptime(raw, "%Y-%m-%d")
                except ValueError:
                    published_at = None

            items.append(
                Article(
                    title=title,
                    url=url,
                    source_id=self.source_id,
                    source_name=self.source_name,
                    published_at=published_at,
                    snippet=snippet,
                )
            )
        return items
