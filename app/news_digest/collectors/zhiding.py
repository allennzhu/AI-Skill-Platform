from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from app.news_digest.collectors.base import absolutize, decode_response_text
from app.news_digest.models import Article

# 频道首页最新；「查看更多」翻页列表
CHANNEL_URL = "https://www.zhiding.cn/physical-ai/"
LIST_URL_TMPL = "https://www.zhiding.cn/list-249-1-{page}-0-0.htm"
MAX_LIST_PAGES = 12
_DATE_IN_URL = re.compile(r"/(\d{4})/(\d{4})/")


def _published_from_url(url: str) -> datetime | None:
    m = _DATE_IN_URL.search(url)
    if not m:
        return None
    try:
        year = int(m.group(1))
        month = int(m.group(2)[:2])
        day = int(m.group(2)[2:])
        return datetime(year, month, day)
    except ValueError:
        return None


class ZhidingPhysicalAICollector:
    source_id = "zhiding_physical_ai"
    source_name = "至顶网·物理AI"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        items: list[Article] = []
        seen: set[str] = set()

        def merge(batch: list[Article]) -> int:
            new = 0
            for article in batch:
                if article.url in seen:
                    continue
                seen.add(article.url)
                items.append(article)
                new += 1
            return new

        try:
            resp = http.get(CHANNEL_URL, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            merge(self.parse_html(decode_response_text(resp), base_url=str(resp.url)))
        except Exception:
            pass

        for page in range(1, MAX_LIST_PAGES + 1):
            url = LIST_URL_TMPL.format(page=page)
            resp = http.get(url, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code != 200:
                break
            added = merge(self.parse_html(decode_response_text(resp), base_url=str(resp.url)))
            if page > 1 and added == 0:
                break
        return items

    def parse_html(self, html: str, *, base_url: str = CHANNEL_URL) -> list[Article]:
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
            if published_at is None:
                published_at = _published_from_url(url)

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
