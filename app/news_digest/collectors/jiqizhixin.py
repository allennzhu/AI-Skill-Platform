from __future__ import annotations

import httpx
from bs4 import BeautifulSoup

from app.news_digest.collectors.base import (
    absolutize,
    decode_response_text,
    title_matches_keywords,
)
from app.news_digest.models import Article

# 机器之心首页（分类页常被数据服务页拦截）
LIST_URL = "https://www.jiqizhixin.com/"


class JiqizhixinEmbodiedCollector:
    source_id = "jiqizhixin_embodied"
    source_name = "机器之心·具身/机器人"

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
            if "/articles/" not in href and "/article/" not in href:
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
