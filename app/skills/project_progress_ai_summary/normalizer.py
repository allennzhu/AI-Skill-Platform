from typing import Any


def normalize(slots: dict[str, Any]) -> dict[str, Any]:
    context = slots.get("context") or {}
    if not isinstance(context, dict):
        raise ValueError("context must be an object")
    return {"context": context}
