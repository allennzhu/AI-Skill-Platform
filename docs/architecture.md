# 51PM × AI-Skill-Platform 架构说明

> 更新日期：2026-08-26  
> 范围：业务主系统（51PM）与 AI 能力层（AI-Skill-Platform）的协作关系  
> 前提：**不再使用本地模型**；大模型一律走用户在 51PM 配置的云端 API（OpenRouter 等）

---

## 1. 一句话

**51PM 管业务和编排，AI-Skill-Platform 管「怎么调大模型」，模型本身在外部云端，钥匙是每个用户自己的。**

---

## 2. 总体结构

```mermaid
flowchart TB
  subgraph entry [① 入口层]
    Web[51PM 网页]
    FS[飞书 IM]
  end

  subgraph biz [② 业务层 · 51PM]
    API[业务 API]
    DB[(MySQL / Redis)]
    Bot[飞书机器人编排]
    Key[个人 Agent Key 存储]
    Proxy[AI Skill 代理]
  end

  subgraph agent [③ 能力层 · AI-Skill-Platform]
    Route[意图路由 /v1/route]
    Exec[Skill 执行 /v1/execute]
    Skills[各类 Skill]
  end

  subgraph cloud [④ 外部大模型]
    LLM[用户配置的 Base URL + API Key + 模型]
  end

  Web --> API
  FS -->|事件回调| Bot
  API --> DB
  Bot --> DB
  API --> Proxy
  Bot --> Proxy
  Key --> Proxy
  Proxy -->|内网 + 用户身份| Route
  Proxy --> Exec
  Route --> Skills
  Exec --> Skills
  Skills -->|HttpLLMClient| LLM
  Proxy -.->|resolve 取 Key| Key
```

---

## 3. 各层职责

### ① 入口层

| 入口 | 说明 |
|------|------|
| 51PM 网页 | 人在系统里操作业务、配置个人 Agent Key |
| 飞书 IM | `@机器人` 发指令；事件只打到 51PM，**不直连** Agent |

### ② 业务层 · 51PM（GoFrame）

负责「真实世界」的事：

- 查 / 写项目、工时、会议动态等业务数据
- 读飞书文档、创建云文档、回飞书消息
- 群绑定项目、飞书 `open_id` ↔ 51PM 用户映射
- **代理**调用 Agent（浏览器与飞书均不直连 Agent）
- 存储每人的 LLM 配置：`Base URL` / `API Key` / 默认模型

**不负责**：提示词细节、JSON 抽取规则（这些在 Skill 里）

主要相关路径：

- 飞书事件：`POST /ace_api/feishu/event`
- Agent 代理：`/manage_api/ai_skill/*`，内部 `ExecuteAsUser` / `RouteAsUser`
- Key 解析：`POST /internal_api/ai_api_key/resolve`（仅内网 + `X-Internal-Secret`）

### ③ 能力层 · AI-Skill-Platform（FastAPI）

负责「怎么用模型」：

| 接口 | 作用 |
|------|------|
| `POST /v1/route` | 自然语言 → 意图（intent）+ 槽位（slots），可多轮补槽；未命中技能时返回 `status=chat` 通用对话 |
| `POST /v1/chat` | 路由 + 执行一体；未命中技能时同样走通用对话 |
| `POST /v1/execute` | 按 intent 执行对应 Skill |
| `GET /health` | 健康检查 |

未命中任何已注册技能时，若 `CHAT_ENABLED=true`（默认），系统基于 `session.messages` 进行多轮通用对话；`CHAT_SYSTEM_PROMPT` / `CHAT_SYSTEM_PROMPT_FILE` 可配置助手人设，`CHAT_HISTORY_LIMIT` 控制保留轮数（默认 10）。

Skill 约定：

- **只吃 JSON 上下文，吐结构化结果**
- **不查 51PM 库、不调飞书、不写业务表**

每个 Skill 目录大致包含：`manifest.yaml`、`normalizer`、`validator`、`executor`、`response`。

### ④ 外部大模型

- 每次 AI 请求前，Agent 向 51PM 调用 `resolve`，取出**当前操作者**的云端凭据
- 用该凭据调用用户配置的 Base URL（如 OpenRouter）
- 用户未配置 Key → 提示前往「我的工作台 → 51PM Agent 配置」

**进程内无全局本地模型，无共享 `LLM_API_KEY`。**

---

## 4. 一次完整调用（示例）

群里发送：`@51PM 工作总结`

```text
飞书
  → 51PM /ace_api/feishu/event（须尽快回 200）
  → 确认是 @本机器人；剥掉 @_user_N 占位符
  → open_id 映射为 51PM 用户
  → 代理调用 Agent /v1/route（带上该用户身份）
       Agent ← resolve 拿到该用户云端 Key
       Agent → 云端 LLM 判定 intent = work_hours_ai_summary
  → 51PM 查询工时、装配 context
  → 代理调用 Agent /v1/execute
       Skill → 同一把用户 Key → 云端 LLM 生成总结
  → 51PM 将结果发回飞书
```

会议动态、项目进展等同理：

| 步骤 | 谁做 |
|------|------|
| 读数据 / 写库 / 回飞书 / 建文档 | **51PM** |
| 理解意图 / 抽取字段 / 写总结 | **Agent + 云端模型** |

---

## 5. 飞书机器人分发顺序

事件进入 `FeishuEvent` 后，群消息大致按序尝试：

1. 引用建需求（若启用）
2. 会议动态 / 项目进展（`feishu_meet_moment`）
3. 工作总结 NLU（`feishu_ai_summary`）

群聊规则：

- **必须真正 @ 本机器人**（`mentioned_type=bot` 或名称含 51PM 等），`@别人` 不会触发
- 文本中的 `@_user_N` 必须先剥离，避免被误当成人员姓名
- **工作总结**（`feishu_ai_summary`）：私聊与群聊均支持；群聊须 @ 机器人，未点名人员时总结发送者本人

---

## 6. 常用 Skill

| intent | 用途 |
|--------|------|
| `moment_meeting_ai_fill` | 会议纪要 → 会议 / 风险 / 问题动态字段 |
| `project_progress_ai_summary` | 一段工时备注 → 整体工作总结 |
| `work_hours_ai_summary` | 绩效辅导风格的工作总结 |
| `quote_sheet_demand_ai_fill` | 报价相关需求填写（若启用） |

51PM 决定「何时、用谁的身份、带什么数据」去调；Skill 决定「提示词和输出格式」。

---

## 7. 与「本地模型」时代的差别

| 以前（本地） | 现在 |
|--------------|------|
| 服务可能挂本地推理地址 | **无本地推理** |
| 易出现全局 `LLM_*` | **按用户、按请求 resolve** |
| 多人共用一台机器 | 每人用自己的云端 Key / 模型 |
| Agent 可能「自带脑」 | Agent 只做路由 + Skill，脑在云端 |

---

## 8. 三条边界（必记）

1. **副作用在 51PM**：写库、发消息、建文档  
2. **智力在云端 LLM**：理解、抽取、总结  
3. **钥匙在用户**：未配置 Agent Key，任何 AI 能力都不可用  

---

## 9. 配置要点

### 51PM

- `aiSkill.baseUrl`：指向 AI-Skill-Platform 实际地址  
- `aiSkill.timeout`：代理超时（秒）  
- `aiApiKey.internalSecret`：与 Agent 的 `BIZ_INTERNAL_SECRET` 一致  
- `feishu.appId` / `feishu.appSecret`：飞书应用凭据  

### AI-Skill-Platform

- `BIZ_BASE_URL`：正式环境 51PM 地址（供 resolve）  
- `BIZ_INTERNAL_SECRET`：与 51PM `aiApiKey.internalSecret` 一致  
- `CHAT_ENABLED`：是否开启未命中技能时的通用对话兜底（默认 `true`）  
- `CHAT_SYSTEM_PROMPT` / `CHAT_SYSTEM_PROMPT_FILE`：通用对话 system prompt  
- `CHAT_HISTORY_LIMIT`：多轮对话保留轮数（默认 `10`）  
- `CHAT_TEMPERATURE`：通用对话温度（默认 `0.7`）  
- 仅内网监听；浏览器不要直连  

用户侧：在 51PM「我的工作台 → 51PM Agent 配置」中新增 API Key，并设默认模型。

---

## 10. 相关文档

| 文档 | 说明 |
|------|------|
| [飞书工作总结 Bot](./superpowers/specs/2026-08-14-feishu-work-summary-bot-design.md) | 总结意图与装配 |
| [飞书会议动态](./superpowers/specs/2026-08-18-feishu-meeting-moment-design.md) | 绑定项目、引用纪要写动态 |
| [用户 AI API Key](./superpowers/specs/2026-08-10-user-ai-api-key-design.md) | 个人 Key 存储与 resolve |
| 仓库根目录 [README.md](../README.md) | Agent 启动与内网调用示例 |
