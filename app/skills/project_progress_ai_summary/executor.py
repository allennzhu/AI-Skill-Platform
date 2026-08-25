from __future__ import annotations

import json
import re
from typing import Any

from app.api.errors import AppError
from app.llm.credentials import get_request_llm_client

_THINK_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)

SYSTEM_PROMPT = """你是 51PM 项目工时整体总结助手。

输入是一段时间内的项目工时 JSON（project、period、daily）。daily.days 里按日期列出每人的 remarks 原文。
请一次性阅读全部 JSON，写一段整体工作总结。不要逐人拆开多次分析。

只输出 JSON 对象：
{"summary":"本周期主要完成……"}

规则：
1. summary 是给管理者看的整体概述，2～8 句话，覆盖这段时间里大家主要做了什么。
2. 按事实归纳，不要编造备注里没有的工作。
3. 不要逐人、逐条复述原文，不要写花费时长。
4. 不要 Markdown、不要代码块、不要省略号堆砌。
"""


def _clean_reply(text: str) -> str:
    cleaned = _THINK_RE.sub("", text or "")
    cleaned = cleaned.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:\w+)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _extract_summary(text: str) -> str:
    text = text or ""
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            if isinstance(obj, dict):
                summary = str(obj.get("summary") or obj.get("work") or "").strip()
                if summary:
                    return summary
        except json.JSONDecodeError:
            pass
    cleaned = _clean_reply(text)
    return cleaned if len(cleaned) >= 8 else ""


def execute(slots: dict[str, Any]) -> dict[str, Any]:
    context = slots.get("context") or {}
    payload = json.dumps(context, ensure_ascii=False, default=str)
    user_prompt = (
        "请根据以下工时 JSON，一次性输出整体工作总结。\n\n"
        f"{payload}"
    )
    client = get_request_llm_client(timeout=90)
    raw = client.complete(SYSTEM_PROMPT, user_prompt)
    summary = _extract_summary(_clean_reply(raw)) or _extract_summary(raw)
    if not summary:
        raise AppError(code="llm_error", message="LLM 未返回整体工作总结", status_code=502)
    return {"reply": json.dumps({"summary": summary}, ensure_ascii=False), "summary": summary}
