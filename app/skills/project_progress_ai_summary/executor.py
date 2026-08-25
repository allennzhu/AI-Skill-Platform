from __future__ import annotations

import json
import re
from typing import Any

from app.api.errors import AppError
from app.llm.credentials import get_request_llm_client

_THINK_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)
_THINK_UNCLOSED_RE = re.compile(r"<think>[\s\S]*$", re.IGNORECASE)

SYSTEM_PROMPT = """你是 51PM 工时精炼助手。根据每人当天的完整花费备注，自己总结他做了什么。

备注是自由文本：可能是模板、流水账、会议记录，也可能完全没有「事项」二字。不要等特定字段，要自己读懂并提炼。

只输出 JSON 数组，不要 Markdown、不要代码块、不要解释。格式：
[{"date":"2026-08-21","name":"李赵波","work":"项目底板调整推进、底板效果内审会议"}]

规则：
1. 每人每天一条。name、date 必须与输入一致。
2. work 用自己的话概括当天关键工作，多项用顿号「、」连接，像短标题，不要整段复述。
3. 正确风格：项目底板调整推进、底板效果内审会议
4. 禁止照抄模板套话（当日完成工作、进展、结果、过程验收人、明日工作计划）。
5. 禁止写花费时长、小时数、省略号（… 或 ...）。
6. 禁止编造备注里没有依据的工作。work 尽量不超过 40 字。
7. 若 daily.empty 为 true：输出 []。
"""


def _clean_reply(text: str) -> str:
    cleaned = _THINK_RE.sub("", text or "")
    cleaned = _THINK_UNCLOSED_RE.sub("", cleaned)
    cleaned = cleaned.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:\w+)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def execute(slots: dict[str, Any]) -> dict[str, Any]:
    context = slots.get("context") or {}
    payload = json.dumps(context, ensure_ascii=False, default=str)
    user_prompt = (
        "请阅读每人 remarks 全文，自行总结当天做了什么。"
        "不要依赖「事项」二字是否出现。只输出 JSON 数组。\n\n"
        f"{payload}"
    )
    client = get_request_llm_client()
    try:
        raw = client.complete(SYSTEM_PROMPT, user_prompt)
    except AppError:
        raise
    reply = _clean_reply(raw)
    if not reply:
        raise AppError(code="llm_error", message="LLM 未返回工时事项总结", status_code=502)
    return {"reply": reply, "context_keys": sorted(context.keys())}
