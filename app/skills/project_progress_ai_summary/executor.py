from __future__ import annotations

import json
import re
from typing import Any

from app.api.errors import AppError
from app.llm.credentials import get_request_llm_client

_THINK_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)
_THINK_UNCLOSED_RE = re.compile(r"<think>[\s\S]*$", re.IGNORECASE)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_BAD_SUMMARY_RE = re.compile(
    r"(Weighted score|Comprehensive Score|Output/Delivery|Let's analyze|"
    r"Improvement Suggestions|Next Actions|Risks/Blocks|Project Investment|"
    r"⭐⭐|维度得分|综合评分)",
    re.IGNORECASE,
)

SYSTEM_PROMPT = """你是 51PM 项目工时整体总结助手。

输入是一段时间内的项目工时 JSON（project、period、daily）。daily.days 里按日期列出每人的 remarks 原文。
请一次性阅读全部 JSON，写一段给管理者看的整体工作总结。

硬性要求：
1. 必须使用简体中文撰写 summary，禁止英文正文、禁止英文小节标题。
2. 只输出一行 JSON 对象，不要 Markdown、不要代码块、不要思考过程、不要评分。
3. JSON 格式严格为：{"summary":"本周期主要完成……"}
4. summary 2～8 句，按事实归纳大家主要做了什么；不要逐人复述，不要写花费时长。
5. 不要编造备注里没有的工作；不要输出 Top5、五维评分、加权分、改进建议等绩效分析内容。
"""


def _clean_reply(text: str) -> str:
    cleaned = _THINK_RE.sub("", text or "")
    cleaned = _THINK_UNCLOSED_RE.sub("", cleaned)
    cleaned = cleaned.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:\w+)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _is_usable_summary(summary: str) -> bool:
    summary = (summary or "").strip()
    if len(summary) < 8:
        return False
    if _BAD_SUMMARY_RE.search(summary):
        return False
    cjk = len(_CJK_RE.findall(summary))
    if cjk < 8:
        return False
    # 中文占比过低，基本是英文推理被误当成总结
    if cjk * 2 < len(summary):
        return False
    return True


def _extract_summary(text: str) -> str:
    text = text or ""
    for candidate in (text, _clean_reply(text)):
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start < 0 or end <= start:
            continue
        try:
            obj = json.loads(candidate[start : end + 1])
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        summary = str(obj.get("summary") or "").strip()
        if _is_usable_summary(summary):
            return summary
    return ""


def execute(slots: dict[str, Any]) -> dict[str, Any]:
    context = slots.get("context") or {}
    payload = json.dumps(context, ensure_ascii=False, default=str)
    user_prompt = (
        "请根据以下工时 JSON，一次性输出整体工作总结。"
        "只输出 JSON：{\"summary\":\"……\"}，summary 必须是简体中文。\n\n"
        f"{payload}"
    )
    client = get_request_llm_client(timeout=90)
    raw = client.complete(SYSTEM_PROMPT, user_prompt)
    summary = _extract_summary(raw)
    if not summary:
        raise AppError(code="llm_error", message="LLM 未返回可用的中文整体工作总结", status_code=502)
    return {"reply": json.dumps({"summary": summary}, ensure_ascii=False), "summary": summary}
