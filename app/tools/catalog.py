from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def openai_function_name(tool_id: str) -> str:
    """OpenAI/OpenRouter 工具名只允许字母数字下划线，51PM tool_id 中的点需替换。"""
    return str(tool_id).replace(".", "_")


def tool_id_from_openai_name(name: str) -> str:
    """将 LLM 返回的 function name 还原为 51PM tool_id。"""
    text = str(name).strip()
    if "." in text:
        return text
    if "_" not in text:
        return text
    return text.replace("_", ".", 1)


def _normalize_parameters(params: dict[str, Any] | None) -> dict[str, Any]:
    schema = dict(params or {})
    if "type" not in schema:
        schema["type"] = "object"
    if schema.get("type") == "object" and "properties" not in schema:
        schema["properties"] = {}
    return schema


def load_tool_catalog(path: Path | None = None) -> list[dict[str, Any]]:
    catalog_path = path or Path(__file__).resolve().parents[2] / "config" / "agent_tools_catalog.yaml"
    if not catalog_path.is_file():
        return _default_tools()
    raw = yaml.safe_load(catalog_path.read_text(encoding="utf-8")) or {}
    tools = raw.get("tools") or []
    return tools if isinstance(tools, list) else _default_tools()


def openai_tools(catalog: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    items = catalog or load_tool_catalog()
    out: list[dict[str, Any]] = []
    for item in items:
        tool_id = item.get("id")
        if not tool_id:
            continue
        out.append(
            {
                "type": "function",
                "function": {
                    "name": openai_function_name(tool_id),
                    "description": item.get("description") or tool_id,
                    "parameters": _normalize_parameters(item.get("parameters")),
                },
            }
        )
    return out


def _default_tools() -> list[dict[str, Any]]:
    return [
        {
            "id": "meta.list_capabilities",
            "description": "列出当前可查询的数据能力；用户问你能查什么、有什么功能时调用",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "id": "work_hour.statistics",
            "description": "查询工时数据总览，可按人员、部门、项目、时间范围统计",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_date": {"type": "string", "description": "开始日期 YYYY-MM-DD 或 这周/上周/今天"},
                    "end_date": {"type": "string", "description": "结束日期 YYYY-MM-DD"},
                    "person_name": {"type": "string", "description": "人员昵称"},
                    "dept_name": {"type": "string", "description": "部门名称或简称"},
                    "project_name": {"type": "string", "description": "项目名称或商机号"},
                },
            },
        },
        {
            "id": "project.list",
            "description": "查询项目列表，可按关键词筛选",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "项目名或商机号关键词"},
                },
            },
        },
        {
            "id": "user.search",
            "description": "按昵称搜索用户",
            "parameters": {
                "type": "object",
                "properties": {
                    "nick_name": {"type": "string", "description": "用户昵称"},
                },
                "required": ["nick_name"],
            },
        },
    ]
