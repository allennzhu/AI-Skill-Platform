# General Chat Fallback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在技能未命中时提供可配置、多轮上下文的通用 AI 对话兜底，技能匹配仍优先。

**Architecture:** Route-then-Chat：每次消息先走现有 LLM 意图路由；`unknown` 时由 `ChatService` 基于 `session.messages` 调 `complete_messages()`；命中技能时清空闲聊历史。配置经 `Settings` + 可选 prompt 文件。

**Tech Stack:** Python 3.11+、FastAPI、httpx、pydantic-settings、pytest

**Spec:** `docs/superpowers/specs/2026-08-28-general-chat-fallback-design.md`

## Global Constraints

- 技能路由**必须先于**通用对话；不得合并为单次 LLM 调用
- 路由 `temperature=0`；对话 `temperature=CHAT_TEMPERATURE`（默认 `0.7`）
- `CHAT_HISTORY_LIMIT` 单位为**轮**（1 轮 = user + assistant），默认 `10`
- `CHAT_ENABLED=false` 时行为与改动前完全一致
- 用户 LLM 凭据仍经 51PM resolve；禁止全局 Key 兜底
- 测试使用 `FakeLLMClient`，不访问外网
- `/v1/execute` 不涉及闲聊（intent 由调用方传入）

## File Structure

| Path | Responsibility |
|------|----------------|
| `app/config.py` | 新增 chat 相关 Settings 字段与 prompt 文件加载 |
| `app/runtime/session.py` | `messages` 字段及 append/clear/trim |
| `app/llm/client.py` | `complete_messages()` |
| `app/conversation/chat.py` | `ChatService` |
| `app/conversation/controller.py` | 路由后分发技能/闲聊 |
| `app/runtime/service.py` | `unknown_intent` 不再带硬编码 reply |
| `config/chat_system_prompt.example.md` | 可提交示例 prompt |
| `tests/conversation/test_session.py` | session messages 单测 |
| `tests/conversation/test_chat.py` | ChatService 单测 |
| `tests/conversation/test_controller.py` | 集成分发单测 |
| `.env.example` | 新环境变量 |
| `docs/architecture.md` | 架构补充 |

---

### Task 1: 配置项与 prompt 加载

**Files:**
- Modify: `app/config.py`
- Create: `config/chat_system_prompt.example.md`
- Modify: `.env.example`
- Create: `tests/conversation/test_config.py`

**Interfaces:**
- Produces:
  - `Settings.chat_enabled: bool`（默认 `True`）
  - `Settings.chat_system_prompt: str`
  - `Settings.chat_system_prompt_file: str`
  - `Settings.chat_history_limit: int`（默认 `10`）
  - `Settings.chat_temperature: float`（默认 `0.7`）
  - `Settings.resolve_chat_system_prompt() -> str` — 若 `chat_system_prompt_file` 非空且文件存在则读文件，否则返回 `chat_system_prompt`

- [ ] **Step 1: Write failing config test**

```python
# tests/conversation/test_config.py
from pathlib import Path
from app.config import Settings

def test_resolve_chat_system_prompt_from_file(tmp_path):
    prompt_file = tmp_path / "prompt.md"
    prompt_file.write_text("来自文件的 prompt", encoding="utf-8")
    s = Settings(chat_system_prompt="env prompt", chat_system_prompt_file=str(prompt_file))
    assert s.resolve_chat_system_prompt() == "来自文件的 prompt"

def test_resolve_chat_system_prompt_fallback_to_env():
    s = Settings(chat_system_prompt="env prompt", chat_system_prompt_file="")
    assert s.resolve_chat_system_prompt() == "env prompt"

def test_chat_defaults():
    s = Settings()
    assert s.chat_enabled is True
    assert s.chat_history_limit == 10
    assert s.chat_temperature == 0.7
```

- [ ] **Step 2: Run test — expect FAIL**

Run: `pytest tests/conversation/test_config.py -v`

- [ ] **Step 3: Implement Settings fields and resolver**

```python
# app/config.py — add to Settings class
chat_enabled: bool = True
chat_system_prompt: str = (
    "你是 51PM 平台的 AI 助手。你可以回答各类通用问题。\n"
    "当用户需要工作总结、项目分析、会议纪要等业务操作时，引导他们说明具体需求，系统会自动匹配对应功能。\n"
    "请用简洁、友好的中文回答。"
)
chat_system_prompt_file: str = ""
chat_history_limit: int = 10
chat_temperature: float = 0.7

def resolve_chat_system_prompt(self) -> str:
    if self.chat_system_prompt_file:
        path = Path(self.chat_system_prompt_file)
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
    return self.chat_system_prompt.strip()
```

- [ ] **Step 4: Add example prompt and .env.example entries**

```markdown
# config/chat_system_prompt.example.md
你是 51PM 平台的 AI 助手。你可以回答各类通用问题。
当用户需要工作总结、项目分析、会议纪要等业务操作时，引导他们说明具体需求。
请用简洁、友好的中文回答。
```

```env
# .env.example additions
CHAT_ENABLED=true
CHAT_SYSTEM_PROMPT=
CHAT_SYSTEM_PROMPT_FILE=
CHAT_HISTORY_LIMIT=10
CHAT_TEMPERATURE=0.7
```

- [ ] **Step 5: Run test — expect PASS**

Run: `pytest tests/conversation/test_config.py -v`

---

### Task 2: Session messages 扩展

**Files:**
- Modify: `app/runtime/session.py`
- Create: `tests/conversation/test_session.py`

**Interfaces:**
- Produces:
  - `SessionData.messages: list[dict[str, str]]`
  - `SessionStore.append_message(data, role, content) -> SessionData`
  - `SessionStore.clear_messages(data) -> SessionData`
  - `SessionStore.trim_messages(data, max_rounds: int) -> SessionData`

- [ ] **Step 1: Write failing session tests**

```python
# tests/conversation/test_session.py
from app.runtime.session import SessionStore

def test_append_and_clear_messages():
    store = SessionStore()
    s = store.create()
    store.append_message(s, "user", "你好")
    store.append_message(s, "assistant", "你好！")
    assert len(s.messages) == 2
    store.clear_messages(s)
    assert s.messages == []

def test_trim_messages_keeps_last_n_rounds():
    store = SessionStore()
    s = store.create()
    for i in range(15):
        store.append_message(s, "user", f"u{i}")
        store.append_message(s, "assistant", f"a{i}")
    store.trim_messages(s, max_rounds=10)
    assert len(s.messages) == 20
    assert s.messages[0]["content"] == "u5"
```

- [ ] **Step 2: Run test — expect FAIL**

Run: `pytest tests/conversation/test_session.py -v`

- [ ] **Step 3: Implement session extensions**

在 `SessionData` 增加 `messages: list[dict[str, str]] = field(default_factory=list)`。

`append_message`：追加 `{"role": role, "content": content}`，更新 `updated_at`。

`clear_messages`：`data.messages = []`。

`trim_messages`：每轮 2 条；若 `len(messages) > max_rounds * 2`，保留尾部 `max_rounds * 2` 条。

- [ ] **Step 4: Run test — expect PASS**

Run: `pytest tests/conversation/test_session.py -v`

---

### Task 3: LLM complete_messages

**Files:**
- Modify: `app/llm/client.py`
- Create: `tests/conversation/test_llm_messages.py`

**Interfaces:**
- Produces:
  - `LLMClient.complete_messages(messages: list[dict[str, str]], *, temperature: float = 0.7) -> str`
  - `HttpLLMClient.complete_messages(...)` — POST body 含完整 messages + temperature
  - `FakeLLMClient.complete_messages(...)` — 可脚本化

- [ ] **Step 1: Write failing test**

```python
# tests/conversation/test_llm_messages.py
from app.llm.client import FakeLLMClient

def test_fake_complete_messages():
    client = FakeLLMClient(lambda msgs, **kw: f"got {len(msgs)} msgs, temp={kw.get('temperature')}")
    out = client.complete_messages(
        [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}],
        temperature=0.7,
    )
    assert out == "got 2 msgs, temp=0.7"
```

- [ ] **Step 2: Run test — expect FAIL**

- [ ] **Step 3: Extend Protocol and implementations**

`LLMClient` 协议增加 `complete_messages`。

`HttpLLMClient.complete_messages`：与 `complete` 类似，但 `messages` 直接传入 body，`temperature` 可配置。

`FakeLLMClient`：若 `scripted` 可调用且签名为 `(messages, **kwargs)` 则传入 messages 列表。

- [ ] **Step 4: Run test — expect PASS**

Run: `pytest tests/conversation/test_llm_messages.py -v`

---

### Task 4: ChatService

**Files:**
- Create: `app/conversation/chat.py`
- Create: `tests/conversation/test_chat.py`

**Interfaces:**
- Consumes: `SessionStore`, `Settings`, `LLMClient`（经 `get_request_llm_client()`）
- Produces:
  - `ChatService.reply(session_id: str | None, user_message: str) -> RuntimeResult`

- [ ] **Step 1: Write failing ChatService tests**

```python
# tests/conversation/test_chat.py
from app.config import Settings
from app.conversation.chat import ChatService
from app.llm.client import FakeLLMClient
from app.runtime.session import SessionStore

def test_chat_service_appends_history_and_returns_reply():
    store = SessionStore()
    settings = Settings(chat_history_limit=10, chat_temperature=0.7)
    replies = ["第一次回复", "第二次回复"]
    idx = {"i": 0}

    def scripted(msgs, **kw):
        r = replies[idx["i"]]
        idx["i"] += 1
        return r

    svc = ChatService(store, settings, llm=FakeLLMClient(scripted))
    r1 = svc.reply(None, "你好")
    assert r1.status == "chat"
    assert r1.reply == "第一次回复"
    r2 = svc.reply(r1.session_id, "继续")
    assert r2.status == "chat"
    assert r2.reply == "第二次回复"
    session = store.get(r2.session_id)
    assert len(session.messages) == 4  # 2 rounds
```

- [ ] **Step 2: Run test — expect FAIL**

- [ ] **Step 3: Implement ChatService**

```python
# app/conversation/chat.py
class ChatService:
    def __init__(self, sessions: SessionStore, settings: Settings, llm: LLMClient | None = None):
        self.sessions = sessions
        self.settings = settings
        self.llm = llm

    def reply(self, session_id: str | None, user_message: str) -> RuntimeResult:
        session = self.sessions.get(session_id) if session_id else None
        if session is None:
            session = self.sessions.create(session_id)
        self.sessions.append_message(session, "user", user_message)
        self.sessions.trim_messages(session, self.settings.chat_history_limit)
        system = self.settings.resolve_chat_system_prompt()
        messages = [{"role": "system", "content": system}, *session.messages]
        client = self.llm or get_request_llm_client()
        try:
            reply = client.complete_messages(messages, temperature=self.settings.chat_temperature)
        except AppError as exc:
            # 失败时回滚刚追加的 user 消息
            if session.messages and session.messages[-1]["role"] == "user":
                session.messages.pop()
            self.sessions.save(session)
            return RuntimeResult(session_id=session.session_id, status="llm_error", reply=exc.message)
        self.sessions.append_message(session, "assistant", reply)
        self.sessions.save(session)
        return RuntimeResult(session_id=session.session_id, status="chat", reply=reply)
```

- [ ] **Step 4: Run test — expect PASS**

Run: `pytest tests/conversation/test_chat.py -v`

---

### Task 5: ConversationController 分发

**Files:**
- Modify: `app/conversation/controller.py`
- Modify: `app/main.py`
- Create: `tests/conversation/test_controller.py`

**Interfaces:**
- Consumes: `ChatService`, existing `_parse_message`, `RuntimeService`
- Produces:
  - `handle_chat` / `handle_route`：intent != unknown → 清 messages + runtime；intent == unknown + chat_enabled → ChatService；否则 unknown_intent

- [ ] **Step 1: Write failing controller integration test**

```python
# tests/conversation/test_controller.py
from app.config import Settings
from app.conversation.chat import ChatService
from app.conversation.controller import ConversationController
from app.llm.client import FakeLLMClient
from app.runtime.registry import SkillRegistry
from app.runtime.service import RuntimeService
from app.runtime.session import SessionStore
from pathlib import Path

def test_unknown_intent_falls_back_to_chat():
    skills_root = Path(__file__).resolve().parents[2] / "app" / "skills"
    registry = SkillRegistry.load_dir(skills_root)
    sessions = SessionStore()
    runtime = RuntimeService(registry=registry, sessions=sessions)
    settings = Settings()
    chat = ChatService(sessions, settings, llm=FakeLLMClient('{"intent":"unknown","slots":{}}'))
    # 路由 LLM 返回 unknown；对话 LLM 返回文本
    route_llm = FakeLLMClient('{"intent":"unknown","slots":{}}')
    chat_llm = FakeLLMClient("这是闲聊回复")
    # 需要 controller 支持注入两个 client 或组合 client — 实现时用路由 client + chat service 分离
```

实现时 `ConversationController` 构造签名扩展为：

```python
def __init__(self, runtime, llm=None, chat_service: ChatService | None = None, settings: Settings | None = None)
```

测试用例简化：仅 `chat_service` 用 FakeLLMClient 返回固定回复；路由 `llm` 用 FakeLLMClient 返回 `{"intent":"unknown","slots":{}}`。

```python
def test_unknown_intent_falls_back_to_chat():
    skills_root = Path(__file__).resolve().parents[2] / "app" / "skills"
    registry = SkillRegistry.load_dir(skills_root)
    sessions = SessionStore()
    runtime = RuntimeService(registry=registry, sessions=sessions)
    settings = Settings(chat_enabled=True)
    route_llm = FakeLLMClient('{"intent":"unknown","slots":{}}')
    chat_svc = ChatService(sessions, settings, llm=FakeLLMClient("闲聊回复"))
    ctrl = ConversationController(runtime, llm=route_llm, chat_service=chat_svc, settings=settings)
    result = ctrl.handle_chat("今天天气怎么样", None)
    assert result.status == "chat"
    assert result.reply == "闲聊回复"

def test_skill_match_clears_chat_history():
    skills_root = Path(__file__).resolve().parents[2] / "app" / "skills"
    registry = SkillRegistry.load_dir(skills_root)
    sessions = SessionStore()
    runtime = RuntimeService(registry=registry, sessions=sessions)
    settings = Settings()
    s = sessions.create("s1")
    sessions.append_message(s, "user", "旧闲聊")
    sessions.save(s)
    route_llm = FakeLLMClient('{"intent":"echo","slots":{"text":"hi"}}')
    chat_svc = ChatService(sessions, settings, llm=FakeLLMClient("不应调用"))
    ctrl = ConversationController(runtime, llm=route_llm, chat_service=chat_svc, settings=settings)
    result = ctrl.handle_chat("echo hi", "s1")
    assert result.status == "ok"
    assert sessions.get("s1").messages == []
```

- [ ] **Step 2: Run test — expect FAIL**

- [ ] **Step 3: Implement controller dispatch**

`handle_chat` / `handle_route` 共用私有方法 `_dispatch(parsed, message, session_id, *, execute: bool)`：

```python
def _dispatch(self, parsed, message, session_id, *, execute: bool) -> RuntimeResult:
    intent = parsed["intent"]
    slots = parsed.get("slots") or {}
    if intent == "unknown":
        if self.settings and not self.settings.chat_enabled:
            return self._unknown_result(session_id, intent, slots, execute)
        chat_svc = self.chat_service or ChatService(self.runtime.sessions, self.settings)
        return chat_svc.reply(session_id, message)
    session = self.runtime.sessions.get(session_id) if session_id else None
    if session:
        self.runtime.sessions.clear_messages(session)
    if execute:
        return self.runtime.run(intent, slots, session_id)
    return self.runtime.route(intent, slots, session_id)
```

`main.py` 中创建 `ChatService` 并注入 `ConversationController`。

- [ ] **Step 4: Run test — expect PASS**

Run: `pytest tests/conversation/test_controller.py -v`

---

### Task 6: 清理 RuntimeService 硬编码 + 文档

**Files:**
- Modify: `app/runtime/service.py`
- Modify: `docs/architecture.md`

- [ ] **Step 1: Remove hardcoded unknown reply from route()**

`RuntimeService.route()` 中 `unknown_intent` 分支的 `reply="暂时无法处理..."` 删除；`reply` 设为 `None`。该分支在 `CHAT_ENABLED=false` 时由 controller `_unknown_result` 提供固定提示。

- [ ] **Step 2: Add _unknown_result in controller**

```python
def _unknown_result(self, session_id, intent, slots, execute):
    session = self.runtime.sessions.get(session_id) if session_id else None
    if session is None:
        session = self.runtime.sessions.create(session_id)
    self.runtime.sessions.save(session)
    reply = None
    if not execute:  # route 路径
        reply = "暂时无法处理这句话，请换一种说法，或说明你想做工作总结、填工时还是确认工时。"
    return RuntimeResult(
        session_id=session.session_id,
        status="unknown_intent",
        intent=intent,
        slots=slots,
        reply=reply,
    )
```

- [ ] **Step 3: Update architecture.md**

在「能力层」接口表补充：`unknown` 意图 → `status=chat` 多轮对话；配置项说明。

- [ ] **Step 4: Run full test suite**

Run: `pytest tests/conversation/ -v`

---

## Spec Self-Review

| Spec 要求 | 对应 Task |
|-----------|-----------|
| 技能优先 | Task 5 controller 先路由再分发 |
| 多轮上下文 | Task 2 session + Task 4 ChatService |
| 可配置 prompt | Task 1 |
| 可配置 history limit | Task 1 + Task 2 trim |
| CHAT_ENABLED 开关 | Task 5 `_unknown_result` |
| status=chat 响应 | Task 4 |
| complete_messages | Task 3 |
| 命中技能清历史 | Task 5 test + clear_messages |
| 51PM 集成说明 | Task 6 docs |
| 测试不访问外网 | 全部 FakeLLMClient |

无 TBD / 占位符。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-08-28-general-chat-fallback.md`.
