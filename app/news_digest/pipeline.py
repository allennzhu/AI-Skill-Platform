from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse, urlunparse

from app.news_digest.llm import build_insight
from app.news_digest.models import Article

__all__ = [
    "normalize_url",
    "filter_by_lookback",
    "dedupe_articles",
    "select_articles",
    "build_insight",
]


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    path = parsed.path or ""
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return urlunparse((scheme, netloc, path, "", parsed.query, ""))


def _normalize_title(title: str) -> str:
    return " ".join(title.lower().split())


def filter_by_lookback(
    items: list[Article],
    *,
    now: datetime,
    lookback_hours: int,
) -> list[Article]:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    cutoff = now - timedelta(hours=lookback_hours)
    kept: list[Article] = []
    for item in items:
        if item.published_at is None:
            kept.append(item)
            continue
        published = item.published_at
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        if published >= cutoff:
            kept.append(item)
    return kept


def dedupe_articles(items: list[Article]) -> list[Article]:
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    out: list[Article] = []
    for item in items:
        url_key = normalize_url(item.url)
        title_key = _normalize_title(item.title)
        if url_key in seen_urls or title_key in seen_titles:
            continue
        seen_urls.add(url_key)
        seen_titles.add(title_key)
        out.append(item)
    return out


def select_articles(items: list[Article], *, max_items: int) -> list[Article]:
    def sort_key(article: Article) -> tuple[int, float]:
        if article.published_at is None:
            return (1, 0.0)
        ts = article.published_at
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (0, -ts.timestamp())

    ordered = sorted(items, key=sort_key)
    return ordered[: max(0, max_items)]
