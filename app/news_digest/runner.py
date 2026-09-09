from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

import httpx

from app.news_digest.card import build_blue_header_card
from app.news_digest.collectors import collect_all
from app.news_digest.feishu import FeishuClient
from app.news_digest.llm import build_insight, enrich_snippets
from app.news_digest.models import Article, DigestPayload, NewsDigestSettings, PushConfig
from app.news_digest.pipeline import dedupe_articles, filter_by_lookback, select_articles
from app.news_digest.sent_store import filter_recently_sent, load_sent, record_sent

logger = logging.getLogger(__name__)

CollectFn = Callable[..., list[Article]]


def _resolve_push(
    settings: NewsDigestSettings,
    *,
    channel: Literal["news", "tech"] | None,
    push_id: str | None,
) -> PushConfig:
    if push_id:
        for p in settings.pushes:
            if p.id == push_id:
                return p
        raise ValueError(f"unknown push id: {push_id}")
    if channel:
        for p in settings.pushes:
            if p.channel == channel:
                return p
        raise ValueError(f"no push configured for channel={channel}")
    if settings.pushes:
        return settings.pushes[0]
    return PushConfig(
        id="news",
        channel="news",
        times=["09:00"],
        title_suffix="行业资讯",
        subtitle="物理 AI 行业资讯 · 工作日",
    )


def _slot_label(push: PushConfig, now: datetime, timezone_name: str) -> str:
    local = now
    if local.tzinfo is None:
        local = local.replace(tzinfo=ZoneInfo(timezone_name))
    else:
        local = local.astimezone(ZoneInfo(timezone_name))
    period = "早间" if local.hour < 15 else "晚间"
    suffix = push.title_suffix or ("行业资讯" if push.channel == "news" else "技术情报")
    return f"{period}{suffix}"


def run_digest(
    *,
    settings: NewsDigestSettings,
    dry_run: bool = False,
    force: bool = False,
    now: datetime | None = None,
    http: httpx.Client | None = None,
    collect_fn: CollectFn | None = None,
    channel: Literal["news", "tech"] | None = None,
    push_id: str | None = None,
) -> DigestPayload | None:
    push = _resolve_push(settings, channel=channel, push_id=push_id)
    owns_http = http is None
    client = http or httpx.Client(timeout=180.0, follow_redirects=True)
    generated_at = now or datetime.now(tz=ZoneInfo(settings.timezone))
    try:
        enabled_ids = [
            s.id
            for s in settings.sources
            if s.enabled and (s.channel == push.channel or s.channel == "both")
        ]
        if not enabled_ids:
            logger.warning("no enabled sources for channel=%s", push.channel)
            if settings.digest.skip_if_empty and not force:
                return None
            raise RuntimeError(f"no sources for channel={push.channel}")

        collector = collect_fn or collect_all
        lookback_hours = settings.digest.lookback_for(push.channel)
        raw = collector(
            enabled_ids,
            http=client,
            lookback_hours=lookback_hours,
        )
        counts = Counter(a.source_id for a in raw)
        logger.info(
            "channel=%s lookback_hours=%s collected sources=%s",
            push.channel,
            lookback_hours,
            dict(counts),
        )
        filtered = filter_by_lookback(
            raw,
            now=generated_at,
            lookback_hours=lookback_hours,
        )
        deduped = dedupe_articles(filtered)
        sent_entries = load_sent()

        def pick_for_chat(chat_id: str | None) -> list[Article]:
            pool = filter_recently_sent(
                deduped,
                sent_entries,
                now=generated_at,
                hours=settings.digest.suppress_hours,
                chat_id=chat_id,
            )
            selected = select_articles(
                pool,
                max_items=settings.digest.max_items,
                min_score=settings.digest.min_score,
                prefer_recency=True,
            )
            logger.info(
                "channel=%s chat=%s pool=%s selected=%s/%s",
                push.channel,
                (chat_id or "")[:12] or "-",
                len(pool),
                len(selected),
                settings.digest.max_items,
            )
            return selected

        def assemble(selected: list[Article]) -> DigestPayload:
            filled = enrich_snippets(
                selected,
                base_url=settings.llm_base_url,
                api_key=settings.llm_api_key,
                model=settings.llm_model,
                http=client,
            )
            insight = None
            if settings.llm_base_url and settings.llm_api_key and settings.llm_model:
                insight = build_insight(
                    filled,
                    base_url=settings.llm_base_url,
                    api_key=settings.llm_api_key,
                    model=settings.llm_model,
                    http=client,
                    channel=push.channel,
                )
            return DigestPayload(
                slot_label=_slot_label(push, generated_at, settings.timezone),
                insight=insight,
                items=filled,
                generated_at=generated_at,
                channel=push.channel,
                subtitle=push.subtitle,
            )

        if dry_run:
            preview_target = settings.targets[0] if settings.targets else None
            preview_chat = settings.chat_ids.get(preview_target or "") if preview_target else None
            selected = pick_for_chat(preview_chat)
            logger.info(
                "channel=%s target=%s selected sources=%s scores=%s",
                push.channel,
                preview_target or "-",
                dict(Counter(a.source_id for a in selected)),
                [round(a.importance_score or 0, 1) for a in selected],
            )
            if not selected:
                if settings.digest.skip_if_empty and not force:
                    logger.info("news digest skipped: empty selection channel=%s", push.channel)
                    return None
                raise RuntimeError("news digest has no articles to send")
            payload = assemble(selected)
            card = build_blue_header_card(payload)
            logger.info(
                "dry-run channel=%s card keys=%s items=%s",
                push.channel,
                list(card.keys()),
                len(payload.items),
            )
            return payload

        last_payload: DigestPayload | None = None
        sent_any = False
        feishu = FeishuClient(
            settings.feishu_app_id,
            settings.feishu_app_secret,
            http=client,
        )
        for target in settings.targets:
            chat_id = (settings.chat_ids.get(target) or "").strip()
            if not chat_id:
                logger.warning("skip target=%s: missing chat_id", target)
                continue
            selected = pick_for_chat(chat_id)
            logger.info(
                "channel=%s target=%s selected sources=%s scores=%s",
                push.channel,
                target,
                dict(Counter(a.source_id for a in selected)),
                [round(a.importance_score or 0, 1) for a in selected],
            )
            if not selected:
                logger.info("news digest skipped: empty selection channel=%s target=%s", push.channel, target)
                continue
            payload = assemble(selected)
            try:
                feishu.send_interactive(chat_id, build_blue_header_card(payload))
            except Exception:
                logger.exception("feishu send failed target=%s; not recording sent cache", target)
                continue
            record_sent(
                payload.items,
                now=generated_at,
                hours=settings.digest.suppress_hours,
                chat_id=chat_id,
                target=target,
            )
            logger.info(
                "recorded %s sent article(s) target=%s",
                len(payload.items),
                target,
            )
            sent_any = True
            last_payload = payload

        if not sent_any:
            if settings.digest.skip_if_empty and not force:
                return None
            raise RuntimeError("news digest has no articles to send")
        return last_payload
    finally:
        if owns_http:
            client.close()
