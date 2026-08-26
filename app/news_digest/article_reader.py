from __future__ import annotations

import logging
import re

import httpx
from bs4 import BeautifulSoup

from app.news_digest.collectors.base import DEFAULT_HEADERS, decode_response_text

logger = logging.getLogger(__name__)

_MAX_CHARS = 6000


def _clean_soup(soup: BeautifulSoup) -> None:
    for tag in soup(["script", "style", "noscript", "iframe", "svg", "nav", "footer", "header"]):
        tag.decompose()


def extract_main_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    _clean_soup(soup)

    candidates: list[str] = []
    for sel in (
        "article",
        ".article-content",
        ".article_content",
        ".post-content",
        ".entry-content",
        "#article_content",
        ".content",
        "main",
    ):
        node = soup.select_one(sel)
        if node:
            text = node.get_text("\n", strip=True)
            if len(text) >= 80:
                candidates.append(text)

    if not candidates:
        paras = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
        paras = [p for p in paras if len(p) >= 20]
        if paras:
            candidates.append("\n".join(paras))

    if not candidates:
        meta = soup.find("meta", attrs={"name": re.compile(r"description", re.I)})
        if meta and meta.get("content"):
            return str(meta["content"]).strip()
        og = soup.find("meta", attrs={"property": "og:description"})
        if og and og.get("content"):
            return str(og["content"]).strip()
        return ""

    text = max(candidates, key=len)
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text) > _MAX_CHARS:
        # 仅截取送入模型的正文，用明确标记，避免与摘要省略号混淆
        text = text[:_MAX_CHARS] + "\n\n（正文过长，已截取前部供总结）"
    return text


def fetch_article_text(url: str, *, http: httpx.Client) -> str:
    try:
        resp = http.get(url, headers=DEFAULT_HEADERS, follow_redirects=True, timeout=25.0)
        resp.raise_for_status()
        return extract_main_text(decode_response_text(resp))
    except Exception:
        logger.warning("failed to fetch article body: %s", url, exc_info=True)
        return ""
