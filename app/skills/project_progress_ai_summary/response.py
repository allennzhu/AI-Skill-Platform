from typing import Any


def build_response(result: dict[str, Any]) -> dict[str, Any]:
    reply = (result or {}).get("reply") or ""
    summary = (result or {}).get("summary") or ""
    return {
        "result": {
            "reply": reply,
            "summary": summary,
        },
        "reply": reply,
    }
