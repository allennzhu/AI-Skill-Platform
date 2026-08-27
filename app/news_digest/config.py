from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

import yaml

from app.news_digest.models import (
    DigestConfig,
    NewsDigestSettings,
    PushConfig,
    ScheduleConfig,
    SourceConfig,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_YAML_PATH = _REPO_ROOT / "config" / "news_digest.yaml"


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_chat_key(target: str) -> str:
    return f"FEISHU_CHAT_{target.upper().replace('-', '_')}"


def _default_pushes(times: list[str]) -> list[PushConfig]:
    """兼容旧配置：仅 times 时，早间=资讯、晚间=技术。"""
    if not times:
        times = ["09:00", "18:00"]
    news_times = [t for t in times if t < "15:00"] or [times[0]]
    tech_times = [t for t in times if t >= "15:00"] or ([times[-1]] if len(times) > 1 else ["18:00"])
    return [
        PushConfig(
            id="news",
            channel="news",
            times=news_times,
            title_suffix="行业资讯",
            subtitle="物理 AI 行业资讯 · 工作日",
        ),
        PushConfig(
            id="tech",
            channel="tech",
            times=tech_times,
            title_suffix="技术情报",
            subtitle="物理 AI 技术情报 · 工作日",
        ),
    ]


def load_settings(
    yaml_path: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> NewsDigestSettings:
    path = yaml_path or DEFAULT_YAML_PATH
    if not path.is_file():
        raise FileNotFoundError(f"news digest config not found: {path}")

    if env is None:
        from dotenv import load_dotenv

        load_dotenv(_REPO_ROOT / ".env")

    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    environ = env if env is not None else os.environ

    schedule_raw = raw.get("schedule") or {}
    digest_raw = raw.get("digest") or {}
    sources_raw = raw.get("sources") or []
    targets = list(raw.get("targets") or [])
    pushes_raw = schedule_raw.get("pushes") or raw.get("pushes") or []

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

    times = list(schedule_raw.get("times") or [])
    if pushes_raw:
        pushes = [PushConfig.model_validate(p) for p in pushes_raw]
    else:
        pushes = _default_pushes(times)

    return NewsDigestSettings(
        enabled=enabled,
        timezone=str(raw.get("timezone") or "Asia/Shanghai"),
        schedule=ScheduleConfig(
            weekdays=list(schedule_raw.get("weekdays") or [1, 2, 3, 4, 5]),
            times=times,
        ),
        pushes=pushes,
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
