from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from app.news_digest.card import build_blue_header_card
from app.news_digest.collectors import collect_all
from app.news_digest.feishu import FeishuClient
from app.news_digest.llm import build_insight, enrich_snippets
from app.news_digest.models import Article, DigestPayload, NewsDigestSettings
from app.news_digest.pipeline import dedupe_articles, filter_by_lookback, select_articles

logger = logging.getLogger(__name__)

CollectFn = Callable[..., list[Article]]


def _slot_label(now: datetime, timezone_name: str) -> str:
    local = now
    if local.tzinfo is None:
        local = local.replace(tzinfo=ZoneInfo(timezone_name))
    else:
        local = local.astimezone(ZoneInfo(timezone_name))
    return "早间看点" if local.hour < 15 else "晚间看点"


def run_digest(
    *,
    settings: NewsDigestSettings,
    dry_run: bool = False,
    force: bool = False,
    now: datetime | None = None,
    http: httpx.Client | None = None,
    collect_fn: CollectFn | None = None,
) -> DigestPayload | None:
    owns_http = http is None
    client = http or httpx.Client(timeout=180.0, follow_redirects=True)
    generated_at = now or datetime.now(tz=ZoneInfo(settings.timezone))
    try:
        enabled_ids = [s.id for s in settings.sources if s.enabled]
        collector = collect_fn or collect_all
        raw = collector(
            enabled_ids,
            http=client,
            lookback_hours=settings.digest.lookback_hours,
        )
        counts = Counter(a.source_id for a in raw)
        logger.info("collected sources=%s", dict(counts))
        filtered = filter_by_lookback(
            raw,
            now=generated_at,
            lookback_hours=settings.digest.lookback_hours,
        )
        selected = select_articles(
            dedupe_articles(filtered),
            max_items=settings.digest.max_items,
        )
        logger.info(
            "selected sources=%s",
            dict(Counter(a.source_id for a in selected)),
        )

        if not selected:
            if settings.digest.skip_if_empty and not force:
                logger.info("news digest skipped: empty selection")
                return None
            raise RuntimeError("news digest has no articles to send")

        # 无论 LLM 是否可用，都确保每条有摘要（缺则兜底）
        selected = enrich_snippets(
            selected,
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            http=client,
        )

        insight = None
        if settings.llm_base_url and settings.llm_api_key and settings.llm_model:
            insight = build_insight(
                selected,
                base_url=settings.llm_base_url,
                api_key=settings.llm_api_key,
                model=settings.llm_model,
                http=client,
            )

        payload = DigestPayload(
            slot_label=_slot_label(generated_at, settings.timezone),
            insight=insight,
            items=selected,
            generated_at=generated_at,
        )
        card = build_blue_header_card(payload)

        if dry_run:
            logger.info("dry-run card keys=%s items=%s", list(card.keys()), len(selected))
            return payload

        feishu = FeishuClient(
            settings.feishu_app_id,
            settings.feishu_app_secret,
            http=client,
        )
        feishu.send_to_targets(settings.chat_ids, settings.targets, card)
        return payload
    finally:
        if owns_http:
            client.close()
