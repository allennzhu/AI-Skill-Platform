from typing import Any

_PORTFOLIO_KEYS = ("portfolio", "projects", "alert_projects")
_PROJECT_KEYS = ("project", "hour_overview", "by_employee", "by_task", "by_requirement")


def validate(slots: dict[str, Any]) -> None:
    context = slots.get("context")
    if context is None:
        raise ValueError("context required")
    if not isinstance(context, dict):
        raise ValueError("context must be an object")

    period = context.get("period")
    if not isinstance(period, dict) or not period.get("period_key"):
        raise ValueError("context.period with period_key required")

    scope = context.get("scope") or "portfolio"
    if scope not in ("portfolio", "single_project"):
        raise ValueError("context.scope must be 'portfolio' or 'single_project'")

    # 两种口径各自的最小数据要求（禁止无中生有）
    required = _PROJECT_KEYS if scope == "single_project" else _PORTFOLIO_KEYS
    if not any(isinstance(context.get(k), (dict, list)) and context.get(k) for k in required):
        raise ValueError(f"context must contain at least one of {' / '.join(required)}")

    question = slots.get("question")
    if question is not None and not isinstance(question, str):
        raise ValueError("question must be a string")
