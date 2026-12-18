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


# 同一次推送内的主题分流（避免全是汽车/同一事件）
_THEME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "auto": (
        "cybercab",
        "robotaxi",
        "特斯拉",
        "tesla",
        "小米",
        "suv",
        "汽车",
        "造车",
        "waymo",
        "自动驾驶",
        "智能驾驶",
        "无人驾驶",
    ),
    "humanoid": ("人形", "humanoid", "optimus", "iron", "具身"),
    "nvidia": ("nvidia", "英伟达", "omniverse", "isaac", "orin", "thor", "gr00t", "cuda"),
    "sim": ("仿真", "simulation", "sim2real", "数字孪生", "world model", "世界模型"),
    "funding": ("融资", "ipo", "募资", "估值", "funding", "raises"),
}

def _detect_themes(title: str) -> list[str]:
    lower = title.lower()
    themes: list[str] = []
    for theme, keys in _THEME_KEYWORDS.items():
        if any(k.lower() in lower or k in title for k in keys):
            themes.append(theme)
    return themes or ["general"]


def _event_key(title: str) -> str | None:
    lower = title.lower()
    if "cybercab" in lower or (
        ("特斯拉" in title or "tesla" in lower) and ("调查" in title or "nhtsa" in lower)
    ):
        return "tesla_cybercab"
    if ("小鹏" in title or "xpeng" in lower) and ("iron" in lower or "人形" in title or "量产" in title):
        return "xpeng_iron"
    if ("小米" in title or "xiaomi" in lower) and (
        "suv" in lower or "skynomad" in lower or "汽车" in title or "车型" in title
    ):
        return "xiaomi_auto"
    return None


def _conflicts_with_selected(
    article: Article,
    selected: list[Article],
    *,
    title_threshold: float = 0.52,
) -> bool:
    title_key = _normalize_title(article.title)
    event = _event_key(article.title)
    for prev in selected:
        if _titles_similar(title_key, _normalize_title(prev.title), threshold=title_threshold):
            return True
        prev_event = _event_key(prev.title)
        if event and prev_event and event == prev_event:
            return True
    return False


def select_articles(
    items: list[Article],
    *,
    max_items: int,
    min_score: float = 0.0,
    prefer_recency: bool = True,
) -> list[Article]:
    """优先高分最新稿；控制来源/主题多样性；不足时再补满。"""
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
    preferred.sort(key=_recency_sort_key, reverse=True)
    fillers.sort(key=_recency_sort_key, reverse=True)
    candidates = preferred + fillers

    if not prefer_recency:
        # 旧路径：来源轮询
        by_source: dict[str, list[Article]] = {}
        for article in sorted(scored, key=lambda a: (-float(a.importance_score or 0.0), -_article_timestamp(a))):
            by_source.setdefault(article.source_id, []).append(article)
        source_order = sorted(
            by_source.keys(),
            key=lambda sid: -(by_source[sid][0].importance_score or 0.0),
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

    max_per_source = 2 if max_items >= 4 else 1
    max_per_theme = 2 if max_items >= 4 else 1
    # 行业资讯尽量带上英伟达源（若池子里有）
    guarantee_sources = ("nvidia_newsroom", "nvidia_physical_ai")

    selected: list[Article] = []
    source_counts: dict[str, int] = {}
    theme_counts: dict[str, int] = {}

    def try_add(article: Article, *, relax_theme: bool = False) -> bool:
        if any(a.url == article.url for a in selected):
            return False
        if source_counts.get(article.source_id, 0) >= max_per_source:
            return False
        if _conflicts_with_selected(article, selected):
            return False
        themes = _detect_themes(article.title)
        if not relax_theme:
            for theme in themes:
                if theme != "general" and theme_counts.get(theme, 0) >= max_per_theme:
                    return False
        selected.append(article)
        source_counts[article.source_id] = source_counts.get(article.source_id, 0) + 1
        for theme in themes:
            if theme != "general":
                theme_counts[theme] = theme_counts.get(theme, 0) + 1
        return True

    # 1) 若有英伟达稿，先占 1 席（仍服从同事件去重）
    for article in candidates:
        if article.source_id in guarantee_sources and try_add(article):
            break

    # 2) 来源轮询混排：避免至顶网连占多席
    by_source: dict[str, list[Article]] = {}
    for article in candidates:
        by_source.setdefault(article.source_id, []).append(article)
    # 高价值源稍靠前，但仍轮询
    source_priority = {
        "nvidia_newsroom": 0,
        "nvidia_physical_ai": 0,
        "zhiding_physical_ai": 1,
        "qbitai_robotics": 1,
        "robotics_tomorrow": 1,
        "ue_80lv": 1,
        "ue_cgchannel": 1,
        "ue_forums": 2,
        "ieee_robotics": 2,
    }
    source_order = sorted(
        by_source.keys(),
        key=lambda sid: (
            source_priority.get(sid, 3),
            -(by_source[sid][0].importance_score or 0.0),
        ),
    )
    pointers = {sid: 0 for sid in source_order}
    while len(selected) < max_items:
        progressed = False
        for sid in source_order:
            bucket = by_source.get(sid) or []
            idx = pointers[sid]
            while idx < len(bucket):
                article = bucket[idx]
                idx += 1
                pointers[sid] = idx
                if try_add(article):
                    progressed = True
                    break
            if len(selected) >= max_items:
                break
        if not progressed:
            break

    # 3) 仍不足：放宽主题上限，只保留同事件/标题去重与来源上限
    if len(selected) < max_items:
        for article in candidates:
            if try_add(article, relax_theme=True) and len(selected) >= max_items:
                break

    return selected[:max_items]