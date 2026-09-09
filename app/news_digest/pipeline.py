from __future__ import annotations

from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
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


def _titles_similar(a: str, b: str, *, threshold: float = 0.9) -> bool:
    """文档建议：标题相似度 > 0.9 判重（轻量版，无 Embedding）。"""
    if not a or not b:
        return False
    if a == b:
        return True
    ratio = SequenceMatcher(None, a, b).ratio()
    return ratio >= threshold


def filter_by_lookback(
    items: list[Article],
    *,
    now: datetime,
    lookback_hours: int,
) -> list[Article]:
    """lookback_hours <= 0 时不按发布时间过滤，保留站点历史文章进池。"""
    if lookback_hours <= 0:
        return list(items)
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
    kept_titles: list[str] = []
    out: list[Article] = []
    for item in items:
        url_key = normalize_url(item.url)
        title_key = _normalize_title(item.title)
        if url_key in seen_urls:
            continue
        if any(_titles_similar(title_key, t) for t in kept_titles):
            continue
        seen_urls.add(url_key)
        kept_titles.append(title_key)
        out.append(item)
    return out


def _article_timestamp(article: Article) -> float:
    if article.published_at is None:
        return 0.0
    ts = article.published_at
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.timestamp()


def _recency_sort_key(article: Article) -> tuple[bool, float, float]:
    ts = _article_timestamp(article)
    return (ts > 0, ts, float(article.importance_score or 0.0))


def select_articles(
    items: list[Article],
    *,
    max_items: int,
    min_score: float = 0.0,
    prefer_recency: bool = True,
) -> list[Article]:
    """优先高分最新稿；不足 max_items 时用相关低分稿补满（已推过的由上层 suppress 过滤）。"""
    if max_items <= 0 or not items:
        return []

    from app.news_digest.keywords import matched_topics, score_article

    scored: list[Article] = []
    for article in items:
        score = article.importance_score
        if score is None:
            score = score_article(article.title, article.source_id)
        topics = article.topics or matched_topics(article.title, source_id=article.source_id)
        scored.append(
            article.model_copy(update={"importance_score": score, "topics": topics})
        )

    if not scored:
        return []

    preferred = [a for a in scored if float(a.importance_score or 0.0) >= min_score]
    fillers = [a for a in scored if float(a.importance_score or 0.0) < min_score]

    if prefer_recency:
        preferred.sort(key=_recency_sort_key, reverse=True)
        fillers.sort(key=_recency_sort_key, reverse=True)
        return (preferred + fillers)[:max_items]

    def sort_key(article: Article) -> tuple[float, int, float]:
        score = float(article.importance_score or 0.0)
        if article.published_at is None:
            return (-score, 1, 0.0)
        ts = article.published_at
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (-score, 0, -ts.timestamp())

    by_source: dict[str, list[Article]] = {}
    for article in sorted(scored, key=sort_key):
        by_source.setdefault(article.source_id, []).append(article)

    source_order: list[str] = []
    seen_sources: set[str] = set()
    for article in scored:
        if article.source_id not in seen_sources:
            seen_sources.add(article.source_id)
            source_order.append(article.source_id)
    source_order.sort(
        key=lambda sid: -(by_source[sid][0].importance_score or 0.0) if by_source.get(sid) else 0.0
    )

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
