# 通用对话兜底 — 设计规格

> 日期：2026-08-28  
> 状态：已评审通过（对话确认）  
> 仓库：AI-Skill-Platform

## 1. 目标与非目标

### 目标

在现有「技能优先」架构上，增加**通用 AI 对话**能力：当用户消息未命中任何已注册技能时，调用 LLM 进行多轮自由对话，而非返回固定的「无法处理」提示。

### 成功标准

1. 用户通过飞书机器人或 `/v1/chat`、`/v1/route` 发消息时，未命中技能能得到有意义的 AI 回复。
2. 已注册技能仍**优先**匹配；命中技能后走现有补槽 → 执行流程。
3. 通用对话支持**多轮上下文**，会话内可连续追问。
4. System prompt 与历史轮数**可配置**（环境变量 / 可选文件）。
5. 可通过 `CHAT_ENABLED=false` 关闭兜底，恢复现有 `unknown_intent` 行为。

### 非目标（本期不做）

- 51PM 后台配置 UI
- RAG / 知识库检索
- 流式输出（SSE）
- 会话持久化到 Redis/DB（仍用内存 SessionStore）
- 将通用对话注册为 Skill

## 2. 用户与场景

| 角色 | 场景 |
|------|------|
| 飞书群用户 | `@机器人` 问「什么是敏捷开发」，得到 AI 解释；追问「和瀑布有什么区别」能记住上文 |
| 飞书群用户 | `@机器人 帮我写工作总结` → 命中 `work_hours_ai_summary` 技能，不走闲聊 |
| API 调用方 | `POST /v1/chat` 一体化对话；`POST /v1/route` 路由后若未命中技能直接返回对话回复 |
| 运维 | 通过 `.env` 或 `config/chat_system_prompt.md` 调整助手人设 |

## 3. 架构

采用**先路由、再对话**（Route-then-Chat）方案：

```
用户消息
  │
  ├─ 有 pending intent（补槽中）→ LLM 路由，继续填槽
  │
  ├─ 路由命中技能 → 执行技能，清空 messages 闲聊历史
  │
  └─ 路由返回 unknown → ChatService 通用对话
        ├─ 读取 session.messages 历史
        ├─ 追加当前用户消息
        ├─ 调 LLM（可配置 system prompt + 截断历史）
        ├─ 写入 assistant 回复到 session
        └─ 返回 status="chat", reply=...
```

### 模块边界

| 单元 | 职责 | 依赖 |
|------|------|------|
| `ConversationController` | 意图路由后分发：技能 or 闲聊 | RuntimeService, ChatService |
| `ChatService` | 管理多轮历史、调 LLM、截断 | SessionStore, LLMClient, Settings |
| `SessionStore` | 扩展 `messages` 字段 | 无 |
| `HttpLLMClient` | 新增 `complete_messages()` 多轮调用 | Settings |
| `RuntimeService` | 技能执行不变；`unknown_intent` 不再在此处理闲聊 | 现有 |

`/v1/route` 与 `/v1/chat` 共用 `ConversationController`，行为一致。

## 4. 数据流

### 4.1 通用对话（未命中技能）

1. `_parse_message()` 调 LLM 路由，返回 `intent: "unknown"`。
2. `ChatService.reply(session_id, user_message)`：
   - 取或创建 session，读取 `messages`。
   - 追加 `{"role":"user","content": message}`。
   - 按 `CHAT_HISTORY_LIMIT` 截断（保留最近 N **轮**，每轮 = user + assistant，默认 10 轮 = 20 条）。
   - 组装 `[system, ...messages]`，调 `complete_messages()`，`temperature=CHAT_TEMPERATURE`。
   - 追加 `{"role":"assistant","content": reply}`，保存 session。
3. 返回 `RuntimeResult(status="chat", reply=..., session_id=...)`。

### 4.2 命中技能

1. 路由返回具体 `intent`。
2. 清空 `session.messages`（避免闲聊上下文干扰技能）。
3. 走现有 `RuntimeService.run()` / `route()` 逻辑。

### 4.3 补槽中

1. `pending_intent` 注入路由 system prompt（现有逻辑）。
2. 路由应继续识别为当前 intent 的槽位填充，**不走闲聊**。
3. 若路由意外返回 `unknown`（用户明确换话题），走闲聊并清空 pending intent（现有 `merge_slots` 在 intent 变化时会清 slots；需在 controller 层同时清 messages）。

## 5. Session 扩展

```python
@dataclass
class SessionData:
    session_id: str
    intent: Optional[str] = None
    slots: dict[str, Any] = field(default_factory=dict)
    messages: list[dict[str, str]] = field(default_factory=list)  # 新增
    updated_at: float = field(default_factory=time.time)
```

新增方法：

- `append_message(data, role, content) -> SessionData`
- `clear_messages(data) -> SessionData`
- `trim_messages(data, max_rounds: int) -> SessionData` — 保留最近 `max_rounds` 轮

## 6. 配置项

| 配置项 | 环境变量 | 默认值 | 说明 |
|--------|----------|--------|------|
| `chat_enabled` | `CHAT_ENABLED` | `true` | 是否开启通用对话兜底 |
| `chat_system_prompt` | `CHAT_SYSTEM_PROMPT` | 见下 | system prompt 文本 |
| `chat_system_prompt_file` | `CHAT_SYSTEM_PROMPT_FILE` | `""` | 可选；非空时从文件加载，**覆盖** env 文本 |
| `chat_history_limit` | `CHAT_HISTORY_LIMIT` | `10` | 保留最近 N **轮**对话 |
| `chat_temperature` | `CHAT_TEMPERATURE` | `0.7` | 对话温度；路由仍为 `0` |

默认 `CHAT_SYSTEM_PROMPT`：

```
你是 51PM 平台的 AI 助手。你可以回答各类通用问题。
当用户需要工作总结、项目分析、会议纪要等业务操作时，引导他们说明具体需求，系统会自动匹配对应功能。
请用简洁、友好的中文回答。
```

示例文件：`config/chat_system_prompt.example.md`（可提交）；实际 `config/chat_system_prompt.md` 加入 `.gitignore` 可选。

## 7. API 响应

### 通用对话成功

```json
{
  "session_id": "abc-123",
  "status": "chat",
  "reply": "敏捷开发是一种迭代式的软件开发方法...",
  "intent": null,
  "slots": {},
  "missing_slots": [],
  "result": null
}
```

### 关闭兜底（`CHAT_ENABLED=false`）

与现有一致：`status="unknown_intent"`，`reply` 为固定提示（`/v1/route`）或空（`/v1/chat`）。

### 错误

| status | 条件 |
|--------|------|
| `llm_error` | LLM 调用失败；不写入 messages |
| `no_api_key` | 用户未配置 Key（现有 auth 逻辑） |

## 8. LLM 客户端扩展

`LLMClient` 协议新增：

```python
def complete_messages(
    self,
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.7,
) -> str: ...
```

`HttpLLMClient` 实现：POST `/chat/completions`，body 为完整 `messages` 数组，支持自定义 `temperature`。

`FakeLLMClient` 同步实现，供测试注入。

路由调用仍用现有 `complete(system, user)`，`temperature=0`。

## 9. 边界情况

| 场景 | 行为 |
|------|------|
| 闲聊中用户说「帮我写工作总结」 | 路由命中技能 → 清空 messages → 走技能 |
| 补槽中说「张三」 | 保持 pending intent，填槽 |
| 补槽中说无关话题且路由为 unknown | 走闲聊；intent/slots 按现有 merge 逻辑处理 |
| `CHAT_ENABLED=false` | 返回 `unknown_intent`，不调对话 LLM |
| 历史超过 limit | 截断最旧轮次，保留最近 N 轮 |
| 空消息 | 现有 `bad_request` 校验 |

## 10. 51PM 集成说明

飞书机器人当前走 `POST /v1/route`。改动后未命中技能时返回 `status="chat"` 且 `reply` 有内容。

51PM `internal/logic/feishu_ai_summary/bot.go` 须处理 `status=chat`：将 `reply` 发回飞书并**保留 session**（多轮对话）。`unknown_intent` 时若 Agent 已带 `reply` 亦应优先转发。

建议 51PM 侧统一规则：**有 `reply` 就发给用户**。

## 11. 测试策略

- 单元测试：`ChatService` 历史截断、session messages 读写。
- 集成测试：`FakeLLMClient` 注入，验证 route unknown → chat、skill 命中 → 不走 chat、多轮历史传递。
- 不依赖外网与真实 LLM。

## 12. 文件清单

| 操作 | 路径 |
|------|------|
| 新建 | `app/conversation/chat.py` |
| 新建 | `config/chat_system_prompt.example.md` |
| 新建 | `tests/conversation/test_chat.py` |
| 新建 | `tests/conversation/test_controller.py` |
| 修改 | `app/config.py` |
| 修改 | `app/conversation/controller.py` |
| 修改 | `app/runtime/session.py` |
| 修改 | `app/llm/client.py` |
| 修改 | `app/runtime/service.py`（移除 route 中硬编码 unknown 提示，改由 controller 处理） |
| 修改 | `.env.example` |
| 修改 | `docs/architecture.md`（补充通用对话说明） |
