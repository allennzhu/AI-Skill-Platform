from __future__ import annotations

from datetime import datetime
from xml.etree import ElementTree as ET

import httpx

from app.news_digest.collectors.base import DEFAULT_HEADERS, decode_response_text
from app.news_digest.models import Article

# 学术论文：英文原文 + 中文 AI 阅读摘要（无稳定中文镜像时保留 arXiv）
API_URL = (
    "https://export.arxiv.org/api/query"
    "?search_query="
    "(all:%22Physical+AI%22+OR+all:%22Embodied+AI%22+OR+all:%22world+model%22"
    "+OR+all:%22Vision-Language-Action%22+OR+all:VLA"
    "+OR+all:%22humanoid+robot%22+OR+all:Sim2Real+OR+all:%22digital+twin%22"
    "+OR+all:%22synthetic+data%22+OR+all:%22Isaac+Sim%22+OR+all:Omniverse"
    "+OR+all:%22robot+learning%22+OR+all:MuJoCo)"
    "+AND+(cat:cs.RO+OR+cat:cs.AI+OR+cat:cs.CV+OR+cat:cs.LG)"
    "&start=0&max_results=20&sortBy=submittedDate&sortOrder=descending"
)
HOME = "https://arxiv.org/"


class ArxivPhysicalAICollector:
    source_id = "arxiv_physical_ai"
    source_name = "arXiv·Physical AI"

    def fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]:
        del lookback_hours
        resp = http.get(API_URL, headers=DEFAULT_HEADERS, follow_redirects=True, timeout=40.0)
        resp.raise_for_status()
        return self.parse_atom(decode_response_text(resp))

    def parse_atom(self, xml_text: str) -> list[Article]:
        root = ET.fromstring(xml_text)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        items: list[Article] = []
        for entry in root.findall("a:entry", ns):
            title = " ".join((entry.findtext("a:title", default="", namespaces=ns) or "").split())
            link = ""
            for link_el in entry.findall("a:link", ns):
                if link_el.attrib.get("type") == "text/html" or link_el.attrib.get("rel") == "alternate":
                    link = link_el.attrib.get("href") or ""
                    if link:
                        break
            if not link:
                for link_el in entry.findall("a:link", ns):
                    href = link_el.attrib.get("href") or ""
                    if href:
                        link = href
                        break
            summary = " ".join(
                (entry.findtext("a:summary", default="", namespaces=ns) or "").split()
            )
            published = entry.findtext("a:published", default="", namespaces=ns)
            published_at = None
            if published:
                try:
                    published_at = datetime.strptime(published[:19], "%Y-%m-%dT%H:%M:%S")
                except ValueError:
                    published_at = None
            if not title or not link:
                continue
            # 优先 abs 页便于阅读
            if "/pdf/" in link:
                link = link.replace("/pdf/", "/abs/").removesuffix(".pdf")
            items.append(
                Article(
                    title=title,
                    url=link,
                    source_id=self.source_id,
                    source_name=self.source_name,
                    published_at=published_at,
                    snippet=summary[:400] if summary else None,
                    source_home_url=HOME,
                )
            )
        return items
