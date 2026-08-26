from __future__ import annotations

import httpx
from bs4 import BeautifulSoup

from app.news_digest.collectors.base import absolutize, decode_response_text
from app.news_digest.models import Article

LIST_URL = "https://www.gg-robot.com/"


class GgRobotCollector:
    source_id = "gg_robot"
    source_name = "高工机器人"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        # 站点证书偶发过期：使用独立 Client 放宽校验
        with httpx.Client(
            timeout=http.timeout,
            follow_redirects=True,
            verify=False,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as insecure:
            resp = insecure.get(LIST_URL)
        resp.raise_for_status()
        return self.parse_html(decode_response_text(resp), base_url=str(resp.url))

    def parse_html(self, html: str, *, base_url: str = LIST_URL) -> list[Article]:
        soup = BeautifulSoup(html, "lxml")
        items: list[Article] = []
        seen: set[str] = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            title = a.get_text(" ", strip=True)
            if len(title) < 8:
                continue
            if "asdisp" not in href and "/news" not in href and "gg-robot.com" not in href:
                continue
            if href in {"/", "#", LIST_URL}:
                continue
            url = absolutize(base_url, href)
            if "gg-robot.com" not in url:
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
        return items[:30]
