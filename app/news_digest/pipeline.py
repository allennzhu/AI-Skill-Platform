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
            # 列表页常只有日期：按「当天 23:59:59」本地理解，避免整日稿被误杀
            if (
                published.hour == 0
                and published.minute == 0
                and published.second == 0
                and published.microsecond == 0
            ):
                published = published.replace(
                    hour=23, minute=59, second=59, tzinfo=now.tzinfo
                )
            else:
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
    """按来源轮询混排，避免单一网站占满名额。"""
    if max_items <= 0 or not items:
        return []

    def sort_key(article: Article) -> tuple[int, float]:
        if article.published_at is None:
            return (1, 0.0)
        ts = article.published_at
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (0, -ts.timestamp())

    by_source: dict[str, list[Article]] = {}
    for article in sorted(items, key=sort_key):
        by_source.setdefault(article.source_id, []).append(article)

    # 来源顺序：按各自首条出现顺序（即原始采集顺序）稳定排列
    source_order: list[str] = []
    seen_sources: set[str] = set()
    for article in items:
        if article.source_id not in seen_sources:
            seen_sources.add(article.source_id)
            source_order.append(article.source_id)

    queues = {sid: list(arts) for sid, arts in by_source.items()}
    out: list[Article] = []
    while len(out) < max_items:
        progressed = False
        for sid in source_order:
            bucket = queues.get(sid) or []
            if not bucket:
                continue
            out.append(bucket.pop(0))
            progressed = True
            if len(out) >= max_items:
                break
        if not progressed:
            break
    return out
