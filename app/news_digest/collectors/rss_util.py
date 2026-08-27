from __future__ import annotations

import re
from datetime import datetime
from html import unescape
from xml.etree import ElementTree as ET

import httpx

from app.news_digest.collectors.base import DEFAULT_HEADERS, decode_response_text
from app.news_digest.models import Article

_TAG_RE = re.compile(r"<[^>]+>")


def _clean_snippet(raw: str | None, *, limit: int = 300) -> str | None:
    if not raw:
        return None
    text = unescape(_TAG_RE.sub(" ", raw))
    text = " ".join(text.split()).strip()
    return text[:limit] or None

_ATOM_NS = {"a": "http://www.w3.org/2005/Atom"}
_RSS_DATE_FORMATS = (
    "%a, %d %b %Y %H:%M:%S %z",
    "%a, %d %b %Y %H:%M:%S %Z",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%d",
)


def _parse_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+0000"
    text = text.replace("GMT", "+0000")
    for fmt in _RSS_DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    # atom often has fractional seconds
    if "T" in text:
        try:
            base = text.split(".")[0]
            if "+" in text[10:] or text.endswith("+0000"):
                return datetime.strptime(text[:19] + "+0000", "%Y-%m-%dT%H:%M:%S%z")
            return datetime.strptime(base, "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            return None
    return None


def parse_feed_articles(
    xml_text: str,
    *,
    source_id: str,
    source_name: str,
    source_home_url: str | None = None,
    limit: int = 20,
) -> list[Article]:
    root = ET.fromstring(xml_text)
    items: list[Article] = []

    # RSS 2.0
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub = item.findtext("pubDate") or item.findtext("published")
        desc = item.findtext("description") or item.findtext("summary")
        if title and link:
            items.append(
                Article(
                    title=title,
                    url=link,
                    source_id=source_id,
                    source_name=source_name,
                    published_at=_parse_date(pub),
                    snippet=_clean_snippet(desc),
                    source_home_url=source_home_url,
                )
            )
        if len(items) >= limit:
            return items

    # Atom
    for entry in root.findall(".//{http://www.w3.org/2005/Atom}entry"):
        title = (entry.findtext("{http://www.w3.org/2005/Atom}title") or "").strip()
        link = ""
        for link_el in entry.findall("{http://www.w3.org/2005/Atom}link"):
            href = link_el.attrib.get("href") or ""
            rel = link_el.attrib.get("rel", "alternate")
            if href and rel in {"alternate", ""}:
                link = href
                break
            if not link and href:
                link = href
        pub = entry.findtext("{http://www.w3.org/2005/Atom}published") or entry.findtext(
            "{http://www.w3.org/2005/Atom}updated"
        )
        summary = entry.findtext("{http://www.w3.org/2005/Atom}summary") or ""
        if title and link:
            items.append(
                Article(
                    title=title,
                    url=link,
                    source_id=source_id,
                    source_name=source_name,
                    published_at=_parse_date(pub),
                    snippet=_clean_snippet(summary),
                    source_home_url=source_home_url,
                )
            )
        if len(items) >= limit:
            break

    return items


def fetch_feed(
    url: str,
    *,
    http: httpx.Client,
    source_id: str,
    source_name: str,
    source_home_url: str | None = None,
    limit: int = 20,
) -> list[Article]:
    resp = http.get(url, headers=DEFAULT_HEADERS, follow_redirects=True, timeout=30.0)
    resp.raise_for_status()
    return parse_feed_articles(
        decode_response_text(resp),
        source_id=source_id,
        source_name=source_name,
        source_home_url=source_home_url,
        limit=limit,
    )
