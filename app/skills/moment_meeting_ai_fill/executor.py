from __future__ import annotations

import json
import re
from typing import Any

from app.api.errors import AppError
from app.llm.credentials import get_request_llm_client

_THINK_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)
_THINK_UNCLOSED_RE = re.compile(r"<think>[\s\S]*$", re.IGNORECASE)

# 会议内容表单校验上限为 2000 字符，留出余量截断到 1800，避免回填后前端校验不通过。
_MAX_CONTENT = 1800
_MAX_TODO_TEXT = 800
_MAX_REMARK = 1500
_MAX_TODOS = 30
_MAX_ATTENDEES = 60
_MAX_NAME_LEN = 40

SYSTEM_PROMPT = """你是「项目动态-会议动态」的信息抽取助手。用户会粘贴一段会议纪要原文
（可能来自飞书/企微智能纪要，含水印、AI 免责声明、图片 markdown、待办清单、相关链接等）。
你的任务是从原文中抽取「会议动态」表单所需的结构化字段，供前端直接回填。

你会收到一段 JSON 输入：
- raw_text：会议纪要原文（唯一事实来源，所有输出必须来自它，禁止编造）
- meet_types（可选）：会议类型候选 {key: 名称}，你只能从 key 中选一个最贴切的返回，或返回空串
- known_users（可选）：系统内已知的人员昵称列表，仅用于把原文里提到的人「规范化」为列表中
  完全一致的昵称（例如原文写「@华中豪」而列表里正是「华中豪」）；不得据此臆造原文没提到的人

输出一个 JSON 对象，结构严格如下：

{
  "type": "<从 meet_types 的 key 中选最贴切的一个；无把握则空串>",
  "content": "<仅删除无关噪声后的会议内容原文（逐字保留，不改写）>",
  "attendees": ["参会人姓名", "..."],
  "todos": [
    { "text": "待办事项内容（含背景/要求，一句到数句）", "assignees": ["责任人姓名", "..."] }
  ]
}

硬性规则（违反任一条即为不合格）：
1. 只输出上述 JSON 对象本身，禁止 Markdown、代码块围栏、解释文字或 <think> 内容。
2. type（会议类型，如「二开启动会」「项目融通会」；不是风险/问题类型）：
   - 【优先】若原文明确写出某个 meet_types 的名称或 key（例如标题/正文出现「二开启动会」
     「会议类型：项目融通会」「本次为项目内审会」等），必须返回该 key，以文档原文为准；
   - 原文未写明时，再按会议主题语义从 meet_types 里选最贴切的一个；
   - 仍无把握则返回空串 ""。禁止返回不在 meet_types 里的值，禁止返回名称（label），只能返回 key。
   - 未提供 meet_types 时一律返回 ""。
3. content：【原文逐字搬运，严禁篡改】——content 必须是「把原文中与会议完全无关的噪声删掉后剩下的部分」，其余一字不改：
   - 【绝对禁止】改写、润色、概括、归纳、拆分合并句子、调整语序、替换措辞、同义改写、增删标点——
     保留原文的每一句话、每一个用词、标点与分段，一字不改（哪怕你觉得有错别字/不通顺也不准改）；
   - 仅允许「整段删除」以下与会议内容完全无关的噪声（只能删，删完不动其余文字）：
     水印句（如「暂时无法在五一视界文档外展示此内容」）、AI 免责声明（如「智能会议纪要由 AI 生成，可能不准确…」）、
     图片 markdown（![](...)）、「相关链接 / 文字记录」等纯占位标题及其下链接；
   - 「会议主题 / 会议时间 / 参会人」等头部信息可按原文保留在 content 中，也可省略，但不得改写；
   - 「待办 / 待办事项」区块可整段从 content 中删除（已单独放到 todos 字段），删除后不改其余；
   - 不做任何压缩/精简；仅当总长度超过 1800 字符时，从【尾部】截断多余部分，绝不改写或概括中间内容。
   一句话：content = 原文减去无关噪声，除此之外原样不动。
4. attendees：从「参会人 / 参会人员」等字样后的 @人名 中提取姓名，去掉 @ 符号；
   必须排除混入的说明性文字（如「智能会议纪要由 AI 生成，可能不准确，请谨慎甄别后使用」
   不是人名）。只保留真实人名，去重。原文没有参会人时返回空数组 []。
5. todos：从「待办 / 待办事项 / 后续动作」等区块逐条提取：
   - text 为该待办的完整描述（可含背景与要求），去掉其中的 @人名 标记与「（来自X）」等来源批注，
     但来源批注里的信息若属于待办内容可保留语义；
   - assignees 为该条待办明确的责任人：取该条中出现的 @人名（去 @）；一条可有多个；
     无明确责任人时返回空数组 []；
   - 「（来自杨晶）」表示提出人而非责任人，不要据此把「杨晶」当责任人（除非同一条另有 @杨晶）。
   原文没有待办区块时返回空数组 []。
6. 所有人名只能来自原文；若某人名与 known_users 中的某个昵称明显指向同一人，
   返回 known_users 中的那个昵称（规范化）；否则原样返回原文中的写法。禁止编造 known_users 里
   有、但 raw_text 未提及的人。
7. 语言使用简体中文，保持客观。整个 JSON 内容务必是合法 JSON（字符串内的换行用 \\n 转义）。
"""

_REPAIR_PROMPT = (
    "你上一次的输出不是合法 JSON 或不符合要求的结构。"
    "请重新只输出符合规定结构的 JSON 对象本身，不要任何其他文字：\n\n上次输出：\n{bad}"
)


def _clean_reply(text: str) -> str:
    cleaned = _THINK_RE.sub("", text or "")
    cleaned = _THINK_UNCLOSED_RE.sub("", cleaned)
    cleaned = cleaned.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:\w+)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _extract_json(text: str) -> dict[str, Any] | None:
    """从回复中提取首个平衡的 JSON 对象。"""
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except (json.JSONDecodeError, ValueError):
        pass
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(text[start:i + 1])
                    return obj if isinstance(obj, dict) else None
                except (json.JSONDecodeError, ValueError):
                    return None
    return None


_NOISE_LINE_RE = re.compile(
    r"暂时无法在五一视界文档外展示此内容|智能会议纪要由 AI 生成|请谨慎甄别后使用"
)
_IMG_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_AT_NAME_RE = re.compile(r"@([^\s@,，、;；/|]+)")
# 兼容飞书纪要常见写法：单独一行、带 markdown 标题、同行冒号后接内容
_TODO_HEAD_RE = re.compile(
    r"(?im)^\s*(?:#{1,6}\s*|[*_～\-=]*\s*)?"
    r"(待办事项|待办|后续动作|后续安排|行动项|Action\s*Items?)"
    r"\s*[*_～\-=]*\s*[:：]?\s*(.*)$"
)
_LINK_HEAD_RE = re.compile(r"(?m)^\s*(相关链接|文字记录)\s*[:：]?\s*$")
_ATTENDEE_HEAD_RE = re.compile(r"(?m)^\s*参会人[员]?\s*[:：]?\s*(.*)$")


def _as_text(value: Any, max_len: int) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        value = "\n".join(str(item).strip() for item in value if str(item).strip())
    elif isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False)
    return str(value).strip()[:max_len]


def _strip_meeting_noise(text: str, *, drop_todos: bool = True) -> str:
    text = _IMG_RE.sub("", text or "")
    kept: list[str] = []
    for line in text.splitlines():
        if _LINK_HEAD_RE.match(line):
            break
        if _NOISE_LINE_RE.search(line):
            continue
        kept.append(line)
    body = "\n".join(kept).strip()
    if drop_todos:
        body, _ = _split_todo_section(body)
    if len(body) > _MAX_CONTENT:
        return body[:_MAX_CONTENT]
    return body


def _split_todo_section(text: str) -> tuple[str, str]:
    match = _TODO_HEAD_RE.search(text or "")
    if not match:
        return (text or "").strip(), ""
    inline = (match.group(2) or "").strip()
    rest = text[match.end() :].strip()
    section = "\n".join(part for part in (inline, rest) if part).strip()
    return text[: match.start()].rstrip(), section


def _extract_attendees_from_text(text: str) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()

    def add(name: str) -> None:
        name = _clean_name(name)
        if not name or len(name) > 20 or name in seen:
            return
        seen.add(name)
        names.append(name)

    head = _ATTENDEE_HEAD_RE.search(text or "")
    chunk = ""
    if head:
        chunk = head.group(1) or ""
        start = head.end()
        rest = (text or "")[start:]
        for line in rest.splitlines():
            if re.match(r"^\s*(会议|待办|相关|文字记录|议题|结论|Action)", line, re.I):
                break
            chunk += " " + line
    source = chunk or (text or "")
    for name in _AT_NAME_RE.findall(source):
        add(name)
    return names[:_MAX_ATTENDEES]


def _extract_todos_from_text(text: str) -> list[dict[str, Any]]:
    _, section = _split_todo_section(text or "")
    if not section:
        return []
    cut = _LINK_HEAD_RE.search(section)
    if cut:
        section = section[: cut.start()]
    todos: list[dict[str, Any]] = []
    for raw in re.split(r"\n+", section):
        line = raw.strip()
        line = re.sub(r"^[\d]+[\.、\)]\s*", "", line)
        line = re.sub(r"^[-•●▪]\s*", "", line)
        line = re.sub(r"^\[\s*[xX ]?\s*\]\s*", "", line)
        if not line:
            continue
        head_match = _TODO_HEAD_RE.match(line)
        if head_match and not (head_match.group(2) or "").strip():
            continue
        assignees = [_clean_name(n) for n in _AT_NAME_RE.findall(line)]
        assignees = [n for n in assignees if n and len(n) <= 20]
        text_line = _AT_NAME_RE.sub("", line)
        text_line = re.sub(r"（来自[^）]*）|\(来自[^)]*\)", "", text_line)
        text_line = re.sub(r"\s+", " ", text_line).strip(" ：:.-")
        if not text_line or text_line in {"待办", "待办事项", "后续动作", "后续安排", "行动项"}:
            continue
        # 同行「待办：xxx」剥掉标题前缀
        text_line = re.sub(
            r"^(?:待办事项|待办|后续动作|后续安排|行动项|Action\s*Items?)\s*[:：]?\s*",
            "",
            text_line,
            flags=re.I,
        ).strip()
        if not text_line:
            continue
        todos.append({"text": text_line[:_MAX_TODO_TEXT], "assignees": assignees[:_MAX_ATTENDEES]})
        if len(todos) >= _MAX_TODOS:
            break
    return todos


def _todos_to_remark(todos: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for t in todos or []:
        text = str((t or {}).get("text") or "").strip()
        if not text:
            continue
        assignees = [str(a).strip() for a in ((t or {}).get("assignees") or []) if str(a).strip()]
        if assignees:
            lines.append("、".join(assignees) + "：" + text)
        else:
            lines.append(text)
    return "\n".join(lines)[:_MAX_REMARK]


def _fallback_meeting(raw_text: str, meet_types: dict[str, Any], parsed: dict[str, Any] | None) -> dict[str, Any]:
    data = parsed or {}
    moment = _sanitize(data, meet_types)
    if not moment.get("attendees"):
        moment["attendees"] = _extract_attendees_from_text(raw_text)
    if not moment.get("todos"):
        moment["todos"] = _extract_todos_from_text(raw_text)
    # 已抽出待办才从正文去掉待办区；抽不到则保留在 content，避免待办整段丢失
    drop_todos = bool(moment.get("todos"))
    original = _strip_meeting_noise(raw_text, drop_todos=drop_todos)
    if original:
        moment["content"] = original
    explicit = _explicit_meet_type(raw_text, meet_types)
    if explicit:
        moment["type"] = explicit
    elif not moment.get("type"):
        moment["type"] = _infer_meet_type(raw_text, meet_types)
    if moment.get("todos"):
        # 会议动态的「待办」落在 remark，始终用 todos 回填，避免 AI 漏写 remark
        moment["remark"] = _todos_to_remark(moment["todos"])
    elif not moment.get("remark"):
        moment["remark"] = ""
    return moment


def _explicit_meet_type(raw_text: str, meet_types: dict[str, Any]) -> str:
    text = raw_text or ""
    head = text[:800] if len(text) > 800 else text
    names: list[str] = []
    for key, label in (meet_types or {}).items():
        key_s = str(key).strip()
        label_s = str(label).strip()
        if key_s:
            names.append(key_s)
        if label_s and label_s != key_s:
            names.append(label_s)
    for name in sorted(set(names), key=len, reverse=True):
        if name and name in head:
            return _pick_option(name, meet_types) or name
    return ""


def _infer_meet_type(raw_text: str, meet_types: dict[str, Any]) -> str:
    """优先按文档原文命中会议类型名称，再关键词猜测，最后默认项目融通会。"""
    if explicit := _explicit_meet_type(raw_text, meet_types):
        return explicit
    text = raw_text or ""
    head = text[:800] if len(text) > 800 else text
    if "二开" in head:
        return _pick_option("二开启动会", meet_types) or "二开启动会"
    if "客户" in head and ("融通" in head or "沟通" in head):
        return _pick_option("客户融通会", meet_types) or "客户融通会"
    if "内审" in head:
        return _pick_option("项目内审会", meet_types) or "项目内审会"
    if "开工" in head:
        return _pick_option("项目开工会", meet_types) or "项目开工会"
    if "启动" in head:
        return _pick_option("项目启动会", meet_types) or "项目启动会"
    return _pick_option("项目融通会", meet_types) or (next(iter(meet_types), "") if meet_types else "")


def _clean_name(value: Any) -> str:
    return str(value or "").strip().lstrip("@").strip()[:_MAX_NAME_LEN]


def _clean_names(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        name = _clean_name(item)
        # 过滤明显的非人名噪声（免责声明整句混入等）
        if not name or len(name) > 20 or name in seen:
            continue
        seen.add(name)
        out.append(name)
    return out


def _sanitize(data: dict[str, Any], meet_types: dict[str, Any]) -> dict[str, Any]:
    """字段级清洗：结构强对齐前端会议表单契约，越界内容截断/丢弃。"""
    content = _as_text(data.get("content"), _MAX_CONTENT)

    attendees = _clean_names(data.get("attendees"))[:_MAX_ATTENDEES]

    todos: list[dict[str, Any]] = []
    for row in (data.get("todos") or [])[:_MAX_TODOS]:
        if isinstance(row, str):
            text = _as_text(row, _MAX_TODO_TEXT)
            if text:
                todos.append({"text": text, "assignees": []})
            continue
        if not isinstance(row, dict):
            continue
        text = _as_text(row.get("text"), _MAX_TODO_TEXT)
        if not text:
            continue
        todos.append({
            "text": text,
            "assignees": _clean_names(row.get("assignees"))[:_MAX_ATTENDEES],
        })

    remark = _as_text(data.get("remark"), _MAX_REMARK)
    if not remark and todos:
        remark = "\n".join(
            (("、".join(t["assignees"]) + "：" if t.get("assignees") else "") + t["text"])
            for t in todos
        )[:_MAX_REMARK]
    return {
        "type": _pick_option(data.get("type"), meet_types),
        "content": content,
        "attendees": attendees,
        "todos": todos,
        "remark": remark,
    }


def _has_content(moment: dict[str, Any]) -> bool:
    return bool(moment.get("content") or moment.get("attendees") or moment.get("todos"))


def _pick_option(value: Any, options: dict[str, Any]) -> str:
    raw = _as_text(value, _MAX_NAME_LEN)
    if not options:
        return raw
    if raw in options:
        return raw
    for key, label in options.items():
        key = str(key)
        if raw == str(label) or (raw and (raw in key or key in raw)):
            return key
    return ""


def _sanitize_typed(data: dict[str, Any], type_options: dict[str, Any], level_options: dict[str, Any], status_options: dict[str, Any]) -> dict[str, Any]:
    people = _clean_names(data.get("people") or data.get("attendees"))[:_MAX_ATTENDEES]
    return {
        "type": _pick_option(data.get("type"), type_options),
        "content": _as_text(data.get("content"), _MAX_CONTENT),
        "risk_level": _pick_option(data.get("risk_level"), level_options),
        "status": _pick_option(data.get("status"), status_options),
        "remark": _as_text(data.get("remark"), _MAX_REMARK),
        "attendees": people,
        "people": people,
        "todos": [],
    }


TYPED_PROMPT = """你是 51PM 项目动态填写助手。用户已选定动态类型（风险或问题），请根据会议纪要原文，从给定选项里选出最贴切的值，并精炼填写描述。

输入 JSON 含：
- module：risk 或 problem
- raw_text：纪要原文，禁止编造原文没有依据的事实
- type_options：类型下拉选项，type 必须是其中的 key
- level_options：风险等级或影响程度选项，risk_level 必须是其中的 key
- status_options：解决状态下拉，status 必须是其中的 key
- known_users：规范化人名用

只输出 JSON 对象：
{
  "type": "<type_options 的某个 key>",
  "content": "<精炼后的风险描述或问题描述，不要照抄整篇纪要，不要省略号堆砌>",
  "risk_level": "<level_options 的某个 key>",
  "status": "<status_options 的某个 key，无依据时用未解决>",
  "remark": "<必须填写：从纪要里提取解决方案、整改措施、后续动作或待办；没有明确方案也要写待跟进事项，禁止空串>"
  "people": ["相关人员姓名"]
}

规则：
1. 只输出 JSON，不要 Markdown。
2. type / risk_level / status 只能从对应 options 的 key 里选，禁止自造。拿不准时：type 选「其他」，status 选「未解决」；risk 的等级拿不准选「中风险」，problem 的影响拿不准选「中」。
3. content 用自己的话总结当前这条动态，不要写会议类型套话，不要时长。
4. remark 必须写：优先提取「解决方案 / 整改 / 处理措施 / 下一步 / 待办」。可以分点。禁止空着。
5. people 只用来自原文且能对应 known_users 的人；没有则 []。
"""


def execute(slots: dict[str, Any]) -> dict[str, Any]:
    raw_text = str(slots.get("raw_text") or "").strip()
    module = str(slots.get("module") or "meet").strip() or "meet"
    meet_types = slots.get("meet_types") if isinstance(slots.get("meet_types"), dict) else {}
    type_options = slots.get("type_options") if isinstance(slots.get("type_options"), dict) else {}
    level_options = slots.get("level_options") if isinstance(slots.get("level_options"), dict) else {}
    status_options = slots.get("status_options") if isinstance(slots.get("status_options"), dict) else {}
    known_users = slots.get("known_users") if isinstance(slots.get("known_users"), list) else []

    if module in ("risk", "problem"):
        payload = json.dumps(
            {
                "module": module,
                "raw_text": raw_text,
                "type_options": type_options,
                "level_options": level_options,
                "status_options": status_options,
                "known_users": known_users,
            },
            ensure_ascii=False,
            default=str,
        )
        user_prompt = (
            "请根据纪要填写该类型动态表单（只输出 JSON 对象）：\n\n"
            f"{payload}"
        )
        system = TYPED_PROMPT
    else:
        payload = json.dumps(
            {"raw_text": raw_text, "meet_types": meet_types, "known_users": known_users},
            ensure_ascii=False,
            default=str,
        )
        user_prompt = (
            "请根据以下会议纪要原文，抽取「会议动态」表单回填数据（只输出 JSON 对象）：\n\n"
            f"{payload}"
        )
        system = SYSTEM_PROMPT

    client = get_request_llm_client(timeout=90)
    parsed: dict[str, Any] | None = None
    try:
        raw = client.complete(system, user_prompt)
        reply = _clean_reply(raw)
        parsed = _extract_json(reply) or _extract_json(raw)
        if parsed is None:
            raw = client.complete(system, _REPAIR_PROMPT.format(bad=reply[:2000]))
            parsed = _extract_json(_clean_reply(raw)) or _extract_json(raw)
    except AppError:
        parsed = None

    if module in ("risk", "problem"):
        if parsed is None:
            raise AppError(code="llm_error", message="LLM did not return valid JSON", status_code=502)
        moment = _sanitize_typed(parsed, type_options, level_options, status_options)
        if not moment.get("content"):
            raise AppError(code="llm_error", message="LLM returned empty moment after sanitize", status_code=502)
        return {"moment": moment}

    moment = _fallback_meeting(raw_text, meet_types, parsed)
    if not _has_content(moment):
        raise AppError(code="llm_error", message="LLM returned empty moment after sanitize", status_code=502)

    return {"moment": moment}
