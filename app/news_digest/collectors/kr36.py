from __future__ import annotations

import httpx
from bs4 import BeautifulSoup

from app.news_digest.collectors.base import (
    DEFAULT_HEADERS,
    absolutize,
    decode_response_text,
    title_matches_keywords,
)
from app.news_digest.models import Article

# 36氪：英文 TechCrunch 的中文产业资讯对等来源
LIST_URL = "https://36kr.com/search/articles/%E5%85%B7%E8%BA%AB%E6%99%BA%E8%83%BD"
HOME = "https://36kr.com/"


class Kr36EmbodiedCollector:
    source_id = "kr36_embodied"
    source_name = "36氪·具身智能"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        resp = http.get(LIST_URL, headers=DEFAULT_HEADERS, follow_redirects=True)
        resp.raise_for_status()
        return self.parse_html(decode_response_text(resp), base_url=str(resp.url))

    def parse_html(self, html: str, *, base_url: str = LIST_URL) -> list[Article]:
        soup = BeautifulSoup(html, "lxml")
        items: list[Article] = []
        seen: set[str] = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "/p/" not in href and "/newsflashes/" not in href:
                continue
            title = a.get_text(" ", strip=True)
            if len(title) < 8:
                continue
            if not title_matches_keywords(
                title,
                (
                    "具身",
                    "人形",
                    "机器人",
                    "物理AI",
                    "Physical AI",
                    "世界模型",
                    "智驾",
                    "自动驾驶",
                ),
            ):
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
                    source_home_url=HOME,
                )
            )
        return items[:20]
