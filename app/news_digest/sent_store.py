from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.news_digest.models import Article
from app.news_digest.pipeline import _normalize_title, _titles_similar, normalize_url

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SENT_PATH = _REPO_ROOT / ".news_digest_sent.json"


def _parse_ts(raw: str) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        ts = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts


def _aware(now: datetime) -> datetime:
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now


def _row_chat_id(row: dict) -> str:
    return str(row.get("chat_id") or "").strip()


def _same_chat(row: dict, chat_id: str | None) -> bool:
    """无 chat_id 的旧记录视为全局已推，避免升级后立刻重发。"""
    if not chat_id:
        return True
    prev = _row_chat_id(row)
    if not prev:
        return True
    return prev == chat_id


def load_sent(path: Path | None = None) -> list[dict]:
    p = path or DEFAULT_SENT_PATH
    if not p.is_file():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8") or "{}")
    except json.JSONDecodeError:
        logger.warning("sent history unreadable: %s", p)
        return []
    items = raw.get("items") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    return [x for x in items if isinstance(x, dict)]


def prune_sent(entries: list[dict], *, now: datetime, hours: int) -> list[dict]:
    now = _aware(now)
    cutoff = now - timedelta(hours=max(hours, 0))
    kept: list[dict] = []
    for row in entries:
        ts = _parse_ts(str(row.get("sent_at") or ""))
        if ts is None or ts >= cutoff:
            kept.append(row)
    return kept


def is_recently_sent(
    article: Article,
    entries: list[dict],
    *,
    now: datetime,
    hours: int,
    chat_id: str | None = None,
) -> bool:
    now = _aware(now)
    cutoff = now - timedelta(hours=max(hours, 0))
    url_key = normalize_url(article.url)
    title_key = _normalize_title(article.title)
    for row in entries:
        if not _same_chat(row, chat_id):
            continue
        ts = _parse_ts(str(row.get("sent_at") or ""))
        if ts is not None and ts < cutoff:
            continue
        if url_key and normalize_url(str(row.get("url") or "")) == url_key:
            return True
        prev_title = _normalize_title(str(row.get("title") or ""))
        if prev_title and _titles_similar(title_key, prev_title):
            return True
    return False


def filter_recently_sent(
    items: list[Article],
    entries: list[dict],
    *,
    now: datetime,
    hours: int,
    chat_id: str | None = None,
) -> list[Article]:
    if hours <= 0 or not entries:
        return list(items)
    kept: list[Article] = []
    skipped = 0
    for article in items:
        if is_recently_sent(article, entries, now=now, hours=hours, chat_id=chat_id):
            skipped += 1
            continue
        kept.append(article)
    if skipped:
        logger.info(
            "suppressed %s recently sent article(s) within %sh chat=%s",
            skipped,
            hours,
            (chat_id or "")[:12] or "-",
        )
    return kept


def record_sent(
    articles: list[Article],
    *,
    now: datetime,
    hours: int,
    path: Path | None = None,
    chat_id: str | None = None,
    target: str | None = None,
) -> None:
    p = path or DEFAULT_SENT_PATH
    now = _aware(now)
    existing = prune_sent(load_sent(p), now=now, hours=hours)
    stamp = now.isoformat()
    for article in articles:
        row: dict = {
            "url": normalize_url(article.url),
            "title": article.title,
            "sent_at": stamp,
        }
        if chat_id:
            row["chat_id"] = chat_id
        if target:
            row["target"] = target
        existing.append(row)
    p.write_text(
        json.dumps({"items": existing}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
