from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

import yaml

from app.news_digest.models import (
    DigestConfig,
    NewsDigestSettings,
    ScheduleConfig,
    SourceConfig,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_YAML_PATH = _REPO_ROOT / "config" / "news_digest.yaml"


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_chat_key(target: str) -> str:
    return f"FEISHU_CHAT_{target.upper().replace('-', '_')}"


def load_settings(
    yaml_path: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> NewsDigestSettings:
    path = yaml_path or DEFAULT_YAML_PATH
    if not path.is_file():
        raise FileNotFoundError(f"news digest config not found: {path}")

    # CLI / scheduler 不经过 pydantic Settings，需主动加载仓库根目录 .env
    if env is None:
        from dotenv import load_dotenv

        load_dotenv(_REPO_ROOT / ".env")

    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    environ = env if env is not None else os.environ

    schedule_raw = raw.get("schedule") or {}
    digest_raw = raw.get("digest") or {}
    sources_raw = raw.get("sources") or []
    targets = list(raw.get("targets") or [])

    enabled = bool(raw.get("enabled", False))
    if "NEWS_DIGEST_ENABLED" in environ and str(environ["NEWS_DIGEST_ENABLED"]).strip() != "":
        enabled = _parse_bool(str(environ["NEWS_DIGEST_ENABLED"]))

    chat_ids: dict[str, str] = {}
    for target in targets:
        env_key = _env_chat_key(target)
        chat_id = (environ.get(env_key) or "").strip()
        if not chat_id:
            raise ValueError(f"missing chat id env var for target {target!r}: {env_key}")
        chat_ids[target] = chat_id

    return NewsDigestSettings(
        enabled=enabled,
        timezone=str(raw.get("timezone") or "Asia/Shanghai"),
        schedule=ScheduleConfig(
            weekdays=list(schedule_raw.get("weekdays") or [1, 2, 3, 4, 5]),
            times=list(schedule_raw.get("times") or ["09:00", "18:00"]),
        ),
        targets=targets,
        sources=[SourceConfig.model_validate(s) for s in sources_raw],
        digest=DigestConfig.model_validate(digest_raw or {}),
        feishu_app_id=str(environ.get("FEISHU_APP_ID") or ""),
        feishu_app_secret=str(environ.get("FEISHU_APP_SECRET") or ""),
        chat_ids=chat_ids,
        llm_base_url=str(environ.get("NEWS_DIGEST_LLM_BASE_URL") or ""),
        llm_api_key=str(environ.get("NEWS_DIGEST_LLM_API_KEY") or ""),
        llm_model=str(environ.get("NEWS_DIGEST_LLM_MODEL") or ""),
    )
