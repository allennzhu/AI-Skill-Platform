from __future__ import annotations

import httpx
from bs4 import BeautifulSoup

from app.news_digest.collectors.base import (
    DEFAULT_HEADERS,
    absolutize,
    decode_response_text,
    title_matches_keywords,
)
from app.news_digest.collectors.rss_util import fetch_feed
from app.news_digest.models import Article

# 英文 NVIDIA Blog Physical AI → 优先中文站 + 英文 RSS（摘要一律中文 AI）
CN_HOME = "https://blogs.nvidia.cn/"
EN_FEED = "https://blogs.nvidia.com/blog/tag/physical-ai/feed/"


class NvidiaPhysicalAICollector:
    source_id = "nvidia_physical_ai"
    source_name = "NVIDIA·Physical AI"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        items: list[Article] = []
        # 1) 中文博客列表
        try:
            resp = http.get(CN_HOME, headers=DEFAULT_HEADERS, follow_redirects=True)
            resp.raise_for_status()
            items.extend(self._parse_cn(decode_response_text(resp), base_url=str(resp.url)))
        except Exception:
            pass
        # 2) 英文 Physical AI tag RSS（正文 AI 阅读会出中文总结）
        try:
            feed_items = fetch_feed(
                EN_FEED,
                http=http,
                source_id=self.source_id,
                source_name=self.source_name,
                source_home_url=CN_HOME,
                limit=12,
            )
            items.extend(feed_items)
        except Exception:
            pass
        # 去重 URL
        seen: set[str] = set()
        out: list[Article] = []
        for a in items:
            if a.url in seen:
                continue
            seen.add(a.url)
            out.append(a)
        return out[:20]

    def _parse_cn(self, html: str, *, base_url: str) -> list[Article]:
        soup = BeautifulSoup(html, "lxml")
        items: list[Article] = []
        seen: set[str] = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            title = a.get_text(" ", strip=True)
            if len(title) < 8:
                continue
            if "blogs.nvidia.cn" not in absolutize(base_url, href) and not href.startswith("/"):
                continue
            if not title_matches_keywords(title):
                continue
            url = absolutize(base_url, href)
            if "/blog/" not in url and "blogs.nvidia.cn" not in url:
                continue
            if url.rstrip("/") == CN_HOME.rstrip("/"):
                continue
            if url in seen:
                continue
            seen.add(url)
            items.append(
                Article(
                    title=title,
                    url=url,
                    source_id=self.source_id,
                    source_name="英伟达中文博客",
                    source_home_url=CN_HOME,
                )
            )
        return items[:15]
