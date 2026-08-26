from __future__ import annotations

import logging
from typing import Any

import httpx

from app.news_digest.models import Article

logger = logging.getLogger(__name__)


def generate_insight(
    items: list[Article],
    *,
    base_url: str,
    api_key: str,
    model: str,
    http: httpx.Client | None = None,
    timeout: float = 60.0,
) -> str:
    if not items:
        raise ValueError("no items for insight")
    owns = http is None
    client = http or httpx.Client(timeout=timeout)
    try:
        lines = [f"- {a.title}（{a.source_name}）" for a in items]
        prompt = (
            "你是行业分析助手。根据下列物理 AI / 具身智能相关资讯标题，"
            "用中文写一段「今日看点」，60～120 字，概括市场与技术动向。"
            "不要编造条目中未出现的公司名或数字。\n\n"
            + "\n".join(lines)
        )
        url = base_url.rstrip("/") + "/chat/completions"
        resp = client.post(
            url,
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "messages": [
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.4,
            },
        )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        content = data["choices"][0]["message"]["content"]
        text = str(content).strip()
        if not text:
            raise RuntimeError("empty insight content")
        return text
    finally:
        if owns:
            client.close()


def build_insight(
    items: list[Article],
    *,
    base_url: str,
    api_key: str,
    model: str,
    http: httpx.Client | None = None,
) -> str | None:
    try:
        return generate_insight(
            items,
            base_url=base_url,
            api_key=api_key,
            model=model,
            http=http,
        )
    except Exception:
        logger.exception("insight generation failed")
        return None
