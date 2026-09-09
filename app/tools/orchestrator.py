from __future__ import annotations

import json
import logging
import re
from datetime import date
from typing import Any

from app.api.errors import AppError
from app.config import Settings, get_settings
from app.conversation.chat import format_for_feishim
from app.llm.client import LLMToolCall
from app.llm.credentials import get_request_llm_client
from app.llm.parse import parse_tool_plan_json
from app.models.runtime import RuntimeResult
from app.runtime.session import SessionStore
from app.tools.biz_invoke import BizToolClient
from app.tools.catalog import load_tool_catalog, openai_function_name, openai_tools, tool_id_from_openai_name
from app.tools.context import get_operator_user_id

logger = logging.getLogger(__name__)

_DATE_RANGE_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2})\s*(?:到|~|至|-)\s*(\d{4}-\d{2}-\d{2})"
)
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_MONTH_RE = re.compile(r"(?:(\d{4})年)?(\d{1,2})月")
_YM_RE = re.compile(r"(\d{4})-(\d{2})")
_SJ_RE = re.compile(r"(SJ\d+)", re.IGNORECASE)
_FAST_FINALIZE_TOOLS = frozenset({
    "qa_stat.publish",
    "qa_stat.kpi",
    "qa_stat.bug",
    "qa_stat.summary",
    "dept.capacity_panel",
    "project_cost.stat",
})


class ToolOrchestrator:
    _SLOT_LABELS = {
        "start_date": "开始日期（如：这周、2026-08-01）",
        "end_date": "结束日期",
        "person_name": "人员昵称",
        "dept_name": "部门名称（如：web端开发、场景A）",
        "project_name": "项目名称或商机号",
        "nick_name": "用户昵称",
        "period_type": "统计周期类型（week/month/quarter/half/year）",
        "period_key": "统计周期（如：2026-06）",
        "keyword": "搜索关键词",
    }
    _PERIOD_HINTS = ("今天", "今日", "这周", "本周", "上周")
    _PARAM_LABEL_TO_KEY = {
        "开始日期（如：这周、2026-08-01）": "start_date",
        "结束日期": "end_date",
        "人员昵称": "person_name",
        "部门名称（如：web端开发、场景A）": "dept_name",
        "部门名称": "dept_name",
        "项目名称或商机号": "project_name",
        "用户昵称": "nick_name",
        "统计周期类型（week/month/quarter/half/year）": "period_type",
        "统计周期（如：2026-06）": "period_key",
        "搜索关键词": "keyword",
    }
    _CAPACITY_NOISE = (
        "部门产能",
        "产能分析",
        "产能面板",
        "产能",
        "部门",
        "本周",
        "这周",
        "上周",
        "今天",
        "今日",
        "分析",
        "查询",
        "查一下",
        "查",
        "看看",
        "统计",
    )

    def __init__(
        self,
        sessions: SessionStore,
        settings: Settings | None = None,
        tools: BizToolClient | None = None,
    ) -> None:
        self.sessions = sessions
        self.settings = settings or get_settings()
        self.tools = tools or BizToolClient(self.settings)
        self.catalog = load_tool_catalog()

    def _system_prompt(self) -> str:
        return (
            "你是 51PM 助手，负责帮用户查询和统计分析 51PM 业务数据。\n"
            "必须通过工具获取数据，禁止编造数字。\n"
            "用户输入名称时，把 person_name/dept_name/project_name 传给工具，不要自己猜 ID。\n"
            "若工具返回 need_slot 或 ambiguous，用简洁中文转告用户并等待补充。\n"
            "最终回复使用飞书纯文本：不要用 Markdown 的 # 或 **。\n"
            "用户问能查什么时，调用 meta.list_capabilities。\n"
            "查部门产能/产能分析时，优先调用 dept.capacity_panel。\n"
            "查项目动态/风险/会议用 moment.stat；查成本用 project_cost.stat；查 QA 递交用 qa_stat.publish。"
        )

    def _humanize_need_slot(self, tool_id: str, reply: str | None, missing_param: str | None) -> str:
        if reply and reply.strip() and reply.strip() != "还需要补充信息":
            text = reply.strip()
        elif missing_param:
            label = self._SLOT_LABELS.get(missing_param, missing_param)
            text = f"还需要补充：{label}"
        else:
            text = "还需要补充一些查询条件"
        examples = {
            "dept.capacity_panel": "例如：web端开发 部门产能",
            "work_hour.statistics": "例如：张三 这周工时",
            "qa_stat.kpi": "例如：2026-06 月 QA 指标",
        }
        hint = examples.get(tool_id)
        if hint:
            text += f"。{hint}"
        return text

    @classmethod
    def _parse_missing_param(cls, reply: str | None) -> str | None:
        if not reply:
            return None
        text = reply.strip()
        for prefix in ("还需要补充：", "还需要补充:", "请补充：", "请补充:"):
            if text.startswith(prefix):
                label = text[len(prefix):].split("、")[0].split(",")[0].strip()
                if not label:
                    return None
                if label in cls._SLOT_LABELS:
                    return label
                return cls._PARAM_LABEL_TO_KEY.get(label, label)
        return None

    @classmethod
    def _normalize_param_key(cls, missing: str | None, tool_id: str) -> str | None:
        if not missing:
            return None
        if missing in cls._SLOT_LABELS:
            return missing
        if missing in cls._PARAM_LABEL_TO_KEY.values():
            return missing
        mapped = cls._PARAM_LABEL_TO_KEY.get(missing)
        if mapped:
            return mapped
        if tool_id.startswith("project") or tool_id == "project_cost.stat":
            if "项目" in missing or "商机" in missing:
                return "project_name"
        if tool_id == "user.search" and "昵称" in missing:
            return "nick_name"
        if "部门" in missing:
            return "dept_name"
        if "日期" in missing:
            return "start_date"
        return missing

    @staticmethod
    def _extract_sj_num(text: str) -> str | None:
        match = _SJ_RE.search(text.strip())
        return match.group(1).upper() if match else None

    def _apply_pending_user_reply(
        self,
        pending: dict[str, Any],
        message: str,
    ) -> dict[str, Any]:
        params = dict(pending.get("params") or {})
        text = message.strip()
        tool_id = str(pending.get("tool_id") or "")
        key = self._normalize_param_key(pending.get("missing_param"), tool_id)
        sj = self._extract_sj_num(text)
        if sj and key in (None, "dept_name"):
            params["project_name"] = sj
            params["keyword"] = sj
        elif key:
            params[key] = text
        elif sj:
            params["project_name"] = sj
            params["keyword"] = sj
        else:
            params["dept_name"] = text
        return params

    @staticmethod
    def _is_clarification_question(message: str) -> bool:
        text = message.strip()
        keys = ("补充什么", "需要什么", "缺什么", "什么信息", "还要什么", "怎么补充")
        return any(k in text for k in keys)

    def _extract_date_range(self, text: str) -> tuple[str, str, str]:
        match = _DATE_RANGE_RE.search(text)
        if match:
            cleaned = (text[: match.start()] + " " + text[match.end() :]).strip()
            return cleaned, match.group(1), match.group(2)
        dates = _DATE_RE.findall(text)
        cleaned = _DATE_RE.sub(" ", text)
        cleaned = " ".join(cleaned.split())
        if len(dates) >= 2:
            return cleaned, dates[0], dates[1]
        if len(dates) == 1:
            return cleaned, dates[0], dates[0]
        return text, "", ""

    def _parse_month_period(self, text: str) -> tuple[str, str]:
        match = _MONTH_RE.search(text)
        if match:
            year = int(match.group(1)) if match.group(1) else date.today().year
            month = int(match.group(2))
            if 1 <= month <= 12:
                return "month", f"{year}-{month:02d}"
        ym = _YM_RE.search(text)
        if ym:
            return "month", f"{ym.group(1)}-{ym.group(2)}"
        today = date.today()
        return "month", f"{today.year}-{today.month:02d}"

    def _parse_qa_period(self, text: str) -> tuple[str, str]:
        return self._parse_month_period(text)

    def _guess_project_cost_tool(self, text: str) -> tuple[str, dict[str, Any]] | None:
        if not any(k in text for k in ("成本", "预算", "健康度")):
            return None
        period_type, period_key = self._parse_month_period(text)
        params: dict[str, Any] = {"period_type": period_type, "period_key": period_key}
        sj = self._extract_sj_num(text)
        if sj:
            params["project_name"] = sj
            params["keyword"] = sj
        return "project_cost.stat", params

    def _guess_qa_tool(self, text: str) -> tuple[str, dict[str, Any]] | None:
        lowered = text.lower()
        qa_related = (
            "qa" in lowered
            or "QA" in text
            or any(k in text for k in ("递交", "缺陷", "质检"))
        )
        if not qa_related:
            return None
        period_type, period_key = self._parse_qa_period(text)
        params: dict[str, Any] = {"period_type": period_type, "period_key": period_key}
        if any(k in text for k in ("递交", "延期", "发布", "交付")):
            return "qa_stat.publish", params
        if any(k in text for k in ("bug", "缺陷", "BUG")):
            return "qa_stat.bug", params
        if "总结" in text:
            return "qa_stat.summary", params
        if any(k in text for k in ("指标", "kpi", "KPI", "关键")):
            return "qa_stat.kpi", params
        return "qa_stat.kpi", params

    def _guess_tool_from_message(self, message: str) -> tuple[str, dict[str, Any]] | None:
        text = message.strip()
        if not text:
            return None
        qa = self._guess_qa_tool(text)
        if qa:
            return qa
        cost = self._guess_project_cost_tool(text)
        if cost:
            return cost
        if "产能" in text:
            text, start, end = self._extract_date_range(text)
            params: dict[str, Any] = {}
            if start:
                params["start_date"] = start
                params["end_date"] = end
            else:
                for word in self._PERIOD_HINTS:
                    if word in text:
                        params["start_date"] = word
                        params["end_date"] = word
                        break
            dept = text
            for token in self._CAPACITY_NOISE:
                dept = dept.replace(token, " ")
            dept = "".join(dept.split())
            if dept:
                params["dept_name"] = dept
                return "dept.capacity_panel", params
        return None

    def _format_data_fallback(self, data: Any) -> str:
        if data is None:
            return "查询成功，但没有返回数据。"
        text = json.dumps(data, ensure_ascii=False, default=str)
        if len(text) > 1800:
            return text[:1800] + "…（内容较长，请到 51PM 查看详情）"
        return "查询结果：\n" + text

    def _tool_result_response(
        self,
        session,
        tool_id: str,
        args: dict[str, Any],
        result,
    ) -> RuntimeResult | None:
        if result.status not in ("ambiguous", "need_slot"):
            return None
        missing_param = self._parse_missing_param(result.reply)
        pending_state = {
            "tool_id": tool_id,
            "params": args,
            "missing_param": missing_param,
            "last_reply": result.reply,
        }
        if result.status == "ambiguous":
            session.pending_disambiguation = {
                **pending_state,
                "candidates": result.candidates,
                "ambiguous_param": self._ambiguous_param(tool_id, args),
            }
            session.pending_tool_call = None
        else:
            session.pending_tool_call = pending_state
            session.pending_disambiguation = None
        self.sessions.save(session)
        return RuntimeResult(
            session_id=session.session_id,
            status=result.status,
            intent="data_query",
            reply=format_for_feishim(
                self._humanize_need_slot(tool_id, result.reply, missing_param)
            ),
        )

    def _complete_tools_json(self, client, message: str) -> LLMCompletion:
        lines = [f"- {item.get('id')}: {item.get('description', '')}" for item in self.catalog if item.get("id")]
        system = (
            self._system_prompt()
            + "\n可用工具：\n"
            + "\n".join(lines)
            + "\n只返回 JSON，二选一："
            '\n1) {"tool_id":"dept.capacity_panel","params":{"dept_name":"web端开发","start_date":"这周"}}'
            '\n2) {"reply":"直接给用户的中文回复"}'
            "\n不要 Markdown。"
        )
        raw = client.complete(system, message)
        plan = parse_tool_plan_json(raw)
        if plan.get("reply"):
            return LLMCompletion(content=str(plan["reply"]), tool_calls=[])
        tool_id = str(plan["tool_id"])
        return LLMCompletion(
            content=None,
            tool_calls=[
                LLMToolCall(
                    id="json-plan-1",
                    name=openai_function_name(tool_id),
                    arguments=json.dumps(plan.get("params") or {}, ensure_ascii=False),
                )
            ],
        )

    def _call_llm_tools(self, client, messages: list[dict[str, Any]], tools_spec: list[dict[str, Any]], message: str) -> LLMCompletion:
        try:
            return client.complete_with_tools(messages, tools=tools_spec)
        except AppError as exc:
            if exc.code != "llm_error":
                raise
            logger.warning("native tool calling failed, fallback to JSON plan: %s", exc.message)
            return self._complete_tools_json(client, message)

    def _ambiguous_param(self, tool_id: str, args: dict[str, Any]) -> str:
        for key in ("person_name", "dept_name", "project_name", "nick_name"):
            if args.get(key):
                return key
        if tool_id == "user.search":
            return "nick_name"
        return "id"

    def _apply_disambiguation(
        self,
        params: dict[str, Any],
        ambiguous_param: str,
        candidate: Any,
    ) -> dict[str, Any]:
        out = dict(params)
        if isinstance(candidate, dict):
            cid = candidate.get("id")
            label = candidate.get("label")
        else:
            cid = None
            label = str(candidate)
        if cid:
            if ambiguous_param == "person_name":
                out["user_id"] = cid
                out.pop("person_name", None)
            elif ambiguous_param == "project_name":
                out["project_id"] = cid
                out.pop("project_name", None)
            elif ambiguous_param == "dept_name":
                out["dept_id"] = cid
                out.pop("dept_name", None)
            elif ambiguous_param == "nick_name":
                out["user_id"] = cid
                out.pop("nick_name", None)
            else:
                out["id"] = cid
        elif label:
            out[ambiguous_param] = label
        return out

    def _assistant_tool_message(self, content: str | None, tool_calls: list[LLMToolCall]) -> dict[str, Any]:
        return {
            "role": "assistant",
            "content": content or None,
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments or "{}"},
                }
                for call in tool_calls
            ],
        }

    def run(self, message: str, session_id: str | None) -> RuntimeResult:
        user_id = get_operator_user_id()
        if not user_id:
            return RuntimeResult(
                session_id=session_id or "",
                status="llm_error",
                reply="当前会话无法调用数据工具（缺少用户身份）。请通过 51PM 或飞书机器人使用。",
            )

        session = self.sessions.get(session_id) if session_id else None
        if session is None:
            session = self.sessions.create(session_id)

        if session.pending_tool_call and self._is_clarification_question(message):
            pending = session.pending_tool_call
            reply = self._humanize_need_slot(
                pending.get("tool_id", ""),
                pending.get("last_reply"),
                pending.get("missing_param"),
            )
            self.sessions.save(session)
            return RuntimeResult(
                session_id=session.session_id,
                status="need_slot",
                intent="data_query",
                reply=format_for_feishim(reply),
            )

        if session.pending_tool_call:
            pending = session.pending_tool_call
            params = self._apply_pending_user_reply(pending, message)
            result = self.tools.invoke(pending["tool_id"], params, user_id=user_id)
            session.pending_tool_call = None
            if result.status in ("ambiguous", "need_slot"):
                missing_param = self._parse_missing_param(result.reply)
                session.pending_tool_call = {
                    "tool_id": pending["tool_id"],
                    "params": params,
                    "missing_param": missing_param,
                    "last_reply": result.reply,
                }
                self.sessions.save(session)
                return RuntimeResult(
                    session_id=session.session_id,
                    status=result.status,
                    intent="data_query",
                    reply=format_for_feishim(
                        self._humanize_need_slot(pending["tool_id"], result.reply, missing_param)
                    ),
                )
            return self._finalize(session, result, pending.get("tool_id", ""))

        # 消歧：用户回复序号
        if session.pending_disambiguation:
            pending = session.pending_disambiguation
            choice = message.strip()
            if choice.isdigit():
                idx = int(choice) - 1
                cands = pending.get("candidates") or []
                if 0 <= idx < len(cands):
                    params = self._apply_disambiguation(
                        dict(pending.get("params") or {}),
                        pending.get("ambiguous_param") or "id",
                        cands[idx],
                    )
                    result = self.tools.invoke(pending["tool_id"], params, user_id=user_id)
                    session.pending_disambiguation = None
                    return self._finalize(session, result, pending.get("tool_id", ""))
            session.pending_disambiguation = None

        guess = self._guess_tool_from_message(message)
        if guess:
            tool_id, args = guess
            if tool_id == "project_cost.stat" and not args.get("project_name") and not args.get("keyword"):
                session.pending_tool_call = {
                    "tool_id": tool_id,
                    "params": args,
                    "missing_param": "project_name",
                    "last_reply": "还需要补充：项目名称或商机号",
                }
                self.sessions.save(session)
                return RuntimeResult(
                    session_id=session.session_id,
                    status="need_slot",
                    intent="data_query",
                    reply=format_for_feishim(
                        "还需要补充：项目名称或商机号。例如：SJ202607310002"
                    ),
                )
            result = self.tools.invoke(tool_id, args, user_id=user_id)
            early = self._tool_result_response(session, tool_id, args, result)
            if early:
                return early
            return self._finalize(session, result, tool_id)

        client = get_request_llm_client()
        tools_spec = openai_tools(self.catalog)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._system_prompt()},
            {"role": "user", "content": message},
        ]

        try:
            for _ in range(max(1, self.settings.tools_max_rounds)):
                raw = self._call_llm_tools(client, messages, tools_spec, message)
                if raw.tool_calls:
                    messages.append(self._assistant_tool_message(raw.content, raw.tool_calls))
                    last_ok: tuple[str, Any] | None = None
                    for call in raw.tool_calls:
                        tool_id = tool_id_from_openai_name(call.name)
                        args = json.loads(call.arguments or "{}")
                        result = self.tools.invoke(tool_id, args, user_id=user_id)
                        early = self._tool_result_response(session, tool_id, args, result)
                        if early:
                            return early
                        if result.status == "ok":
                            last_ok = (tool_id, result)
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call.id,
                                "content": json.dumps(
                                    {"status": result.status, "data": result.data, "reply": result.reply},
                                    ensure_ascii=False,
                                    default=str,
                                ),
                            }
                        )
                    if last_ok and len(raw.tool_calls) == 1:
                        return self._finalize(session, last_ok[1], last_ok[0])
                    continue
                reply = format_for_feishim(raw.content or "")
                if not reply:
                    return RuntimeResult(
                        session_id=session.session_id,
                        status="llm_error",
                        reply="未生成回复",
                    )
                self.sessions.save(session)
                return RuntimeResult(
                    session_id=session.session_id,
                    status="ok",
                    intent="data_query",
                    reply=reply,
                )
        except AppError as exc:
            return RuntimeResult(
                session_id=session.session_id,
                status=exc.code,
                intent="data_query",
                reply=exc.message,
            )

        return RuntimeResult(session_id=session.session_id, status="llm_error", intent="data_query", reply="查询步骤过多，请缩小范围后重试，例如：8月QA递交情况")

    def _finalize(self, session, result, tool_id: str) -> RuntimeResult:
        if result.status != "ok":
            return RuntimeResult(
                session_id=session.session_id,
                status=result.status,
                intent="data_query",
                reply=format_for_feishim(result.reply or "查询失败"),
            )
        if tool_id in _FAST_FINALIZE_TOOLS:
            reply = format_for_feishim(result.reply or "") or self._format_data_fallback(result.data)
            self.sessions.save(session)
            return RuntimeResult(
                session_id=session.session_id,
                status="ok",
                intent="data_query",
                reply=reply,
            )
        client = get_request_llm_client()
        summary = ""
        try:
            summary = client.complete(
                "你是 51PM 助手。根据工具 JSON 结果，用简洁中文总结给用户。不要用 Markdown。",
                json.dumps(result.data, ensure_ascii=False, default=str),
            )
        except AppError:
            summary = ""
        reply = format_for_feishim(summary) or self._format_data_fallback(result.data)
        self.sessions.save(session)
        return RuntimeResult(
            session_id=session.session_id,
            status="ok",
            intent="data_query",
            reply=reply,
        )
