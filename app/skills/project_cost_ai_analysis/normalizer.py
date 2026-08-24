from __future__ import annotations

import json
from typing import Any

# LLM 上下文预算（字符数）。成本归因的核心价值在「告警项目 + 其工时去向线索」，
# 故降级时优先砍全量项目清单与分组聚合，最后才动 alert_project_clues 的非产出样本。
_MAX_CHARS = 16000

_MAX_PROJECTS = 40           # 全量项目清单上限（超出后按预算体量截断）
_MAX_ALERT_PROJECTS = 8      # 告警项目上限
_MAX_CLUE_ITEMS = 5          # 每类线索（人员/任务/需求）条目上限
_MAX_SAMPLES = 8             # 每个项目的非产出原始备注样本上限
_MAX_TEXT = 220


def _trim(value: Any) -> Any:
    if isinstance(value, str) and len(value) > _MAX_TEXT:
        return value[:_MAX_TEXT] + "…"
    return value


def _pick(source: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    return {k: source[k] for k in keys if k in source and source[k] is not None}


_PROJECT_KEYS = [
    "name", "group", "pm",
    "standard_hours", "initial_demand_hours", "new_hours", "change_hours",
    "spent_hours", "output_hours", "output_spent_hours",
    "non_output_hours", "other_hours", "feedback_hours", "progress",
    "spent_ratio", "non_output_ratio", "other_ratio", "feedback_ratio", "scope_growth_ratio",
    "cpi", "dev_index", "eac", "health", "alerts",
]


def _slim_project(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _trim(v) for k, v in _pick(row, _PROJECT_KEYS).items()}


def _slim_clue(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = _pick(row, ["project", "record_count", "date_range"])
    for key in ("top_tasks", "top_employees", "top_requirements"):
        items = row.get(key)
        if isinstance(items, list) and items:
            out[key] = [_pick(i, ["name", "hours"]) for i in items[:_MAX_CLUE_ITEMS] if isinstance(i, dict)]
    samples = row.get("non_output_samples")
    if isinstance(samples, list) and samples:
        out["non_output_samples"] = [
            {k: _trim(v) for k, v in _pick(s, ["date", "employee", "task", "hours", "remark"]).items()}
            for s in samples[:_MAX_SAMPLES] if isinstance(s, dict)
        ]
    return out


def _slim_record(row: dict[str, Any]) -> dict[str, Any]:
    keep = _pick(row, ["date", "employee", "hours", "demand_type", "is_rework", "task", "requirement", "remark"])
    return {k: _trim(v) for k, v in keep.items()}


def _normalize_single_project(raw_ctx: dict[str, Any], question: Any) -> dict[str, Any]:
    """
    单项目归因：聚合维度必须保持全量无损（AI 据此复原任意分布），
    降级只削「原始明细」，且顺序为 产出样本 → 日期聚合 → 返工 → 非产出（非产出最后削，它是归因核心）。
    """
    context: dict[str, Any] = {
        "scope": "single_project",
        "period": raw_ctx.get("period"),
        "metric_definitions": raw_ctx.get("metric_definitions") or {},
        "project": raw_ctx.get("project") or {},
        "hour_overview": raw_ctx.get("hour_overview") or {},
        "record_totals": raw_ctx.get("record_totals") or {},
    }

    for key in ("by_employee", "by_task", "by_requirement", "by_date"):
        rows = raw_ctx.get(key)
        if isinstance(rows, list) and rows:
            context[key] = [dict(r) for r in rows if isinstance(r, dict)]

    for key in ("non_output_records", "rework_records", "output_records_sample"):
        rows = raw_ctx.get(key)
        if isinstance(rows, list) and rows:
            context[key] = [_slim_record(r) for r in rows if isinstance(r, dict)]

    if isinstance(question, str) and question.strip():
        context["question"] = question.strip()[:500]

    def _size(ctx: dict[str, Any]) -> int:
        return len(json.dumps(ctx, ensure_ascii=False, default=str))

    if _size(context) > _MAX_CHARS and isinstance(context.get("output_records_sample"), list):
        context["output_records_sample"] = context["output_records_sample"][:15]
    if _size(context) > _MAX_CHARS and isinstance(context.get("by_date"), list):
        context.pop("by_date", None)
        context["_dropped"] = "by_date"
    if _size(context) > _MAX_CHARS and isinstance(context.get("rework_records"), list):
        context["rework_records"] = context["rework_records"][:30]
    if _size(context) > _MAX_CHARS and isinstance(context.get("non_output_records"), list):
        context["non_output_records"] = context["non_output_records"][:40]
        context["_truncated"] = True

    return context


def normalize(slots: dict[str, Any]) -> dict[str, Any]:
    raw_ctx = slots.get("context") or {}
    question = slots.get("question")

    if (raw_ctx.get("scope") or "portfolio") == "single_project":
        normalized: dict[str, Any] = {"context": _normalize_single_project(raw_ctx, question)}
        if isinstance(question, str) and question.strip():
            normalized["question"] = question.strip()[:500]
        return normalized

    context: dict[str, Any] = {
        "scope": "portfolio",
        "period": raw_ctx.get("period"),
        "filters": raw_ctx.get("filters"),
        "metric_definitions": raw_ctx.get("metric_definitions") or {},
        "portfolio": raw_ctx.get("portfolio") or {},
    }

    health = raw_ctx.get("health_distribution")
    if isinstance(health, list) and health:
        context["health_distribution"] = [_pick(h, ["name", "value"]) for h in health if isinstance(h, dict)]

    groups = raw_ctx.get("group_stats")
    if isinstance(groups, list) and groups:
        context["group_stats"] = [dict(g) for g in groups[:12] if isinstance(g, dict)]

    projects = raw_ctx.get("projects")
    if isinstance(projects, list) and projects:
        ordered = sorted(
            [p for p in projects if isinstance(p, dict)],
            key=lambda p: float(p.get("standard_hours") or 0),
            reverse=True,
        )
        context["projects"] = [_slim_project(p) for p in ordered[:_MAX_PROJECTS]]

    alerts = raw_ctx.get("alert_projects")
    if isinstance(alerts, list) and alerts:
        context["alert_projects"] = [
            {**_slim_project(p), "alert_details": p.get("alert_details") or []}
            for p in alerts[:_MAX_ALERT_PROJECTS] if isinstance(p, dict)
        ]

    clues = raw_ctx.get("alert_project_clues")
    if isinstance(clues, list) and clues:
        context["alert_project_clues"] = [_slim_clue(c) for c in clues[:_MAX_ALERT_PROJECTS] if isinstance(c, dict)]

    notes = raw_ctx.get("data_quality_notes")
    if isinstance(notes, list) and notes:
        context["data_quality_notes"] = [_trim(n) for n in notes[:6]]

    if isinstance(question, str) and question.strip():
        context["question"] = question.strip()[:500]

    def _size(ctx: dict[str, Any]) -> int:
        return len(json.dumps(ctx, ensure_ascii=False, default=str))

    # 降级序列：先砍全量项目清单与分组聚合，最后才削告警项目的工时去向线索
    if _size(context) > _MAX_CHARS and isinstance(context.get("projects"), list):
        context["projects"] = context["projects"][:20]
    if _size(context) > _MAX_CHARS and isinstance(context.get("group_stats"), list):
        context["group_stats"] = context["group_stats"][:6]
    if _size(context) > _MAX_CHARS and isinstance(context.get("alert_project_clues"), list):
        for clue in context["alert_project_clues"]:
            if isinstance(clue.get("non_output_samples"), list):
                clue["non_output_samples"] = clue["non_output_samples"][:4]
    if _size(context) > _MAX_CHARS and isinstance(context.get("projects"), list):
        context["projects"] = context["projects"][:10]
    if _size(context) > _MAX_CHARS and isinstance(context.get("alert_project_clues"), list):
        context["alert_project_clues"] = context["alert_project_clues"][:4]
        context["_truncated"] = True

    normalized: dict[str, Any] = {"context": context}
    if isinstance(question, str) and question.strip():
        normalized["question"] = question.strip()[:500]
    return normalized
