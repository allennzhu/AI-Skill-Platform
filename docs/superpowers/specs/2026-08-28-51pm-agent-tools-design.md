# 51PM 查询工具化 Agent — 设计规格

> 日期：2026-08-28  
> 状态：已评审通过（对话确认）  
> 范围：51PM + AI-Skill-Platform  
> OpenAPI 源：`http://51pm.51aes.com:218/api.json`（约 479 paths，仅白名单子集暴露）

## 1. 目标与非目标

### 目标

1. 将 51PM **查询类接口**以「工具」形式暴露给 AI，用户通过自然语言查询与统计分析。
2. LLM 根据用户意图 + 工具描述选择工具，支持**多工具组合**分析。
3. 缺必要参数时**向用户追问**（与现有补槽一致）；用户输入**名称**时自动解析为 **ID**（含重名消歧）。
4. 用户可询问「你能查什么」，获得能力列表。
5. **不影响线上**：不修改现有 `manage_api` 路由；新增 internal 受控通道。

### 成功标准

- 飞书/Web 用户可用自然语言完成：查工时统计、项目动态、QA 看板、部门产能等（V1 白名单内）。
- 说「张三」而非 `user_id` 时，系统能解析或追问确认。
- 多步查询（如先解析项目再查 bug）在一次对话内完成。
- 所有调用带用户身份、权限校验、审计日志。
- 与现有 Skill（工作总结等）、通用闲聊**并存且优先级清晰**。

### 非目标（V1 不做）

- 全量 Swagger 自动注册（479 个接口）
- 写操作（create/update/delete），除非后续单独立项 + 二次确认
- Agent 直连 `manage_api` 或持有用户 OAuth 调业务 API
- 工具管理后台 UI（P2）
- 流式输出

## 2. 架构总览

```
用户（飞书 / Web）
  → 51PM Bot 或 /manage_api/ai_skill/chat
  → AI-Skill-Platform 工具编排层
       ├─ 优先级：Skill 命中 > Tools > 通用闲聊
       ├─ list_capabilities
       ├─ LLM 规划：工具链 + 实体抽取
       ├─ 缺参 / 歧义 → need_slot / need_disambiguation
       └─ POST 51PM /internal_api/agent_tools/invoke
  → 51PM Tool Proxy
       ├─ 白名单 + 限流 + 审计
       ├─ Entity Resolver（名称→ID）
       └─ 以 user_id 调现有 Service（复用权限）
  → 返回 JSON → LLM 汇总分析 → 回复用户
```

### 职责边界

| 层 | 职责 |
|----|------|
| 51PM Tool Proxy | 安全网关、解析、鉴权、调 Service |
| Agent ToolOrchestrator | LLM 多轮、选工具、组合、生成回复 |
| 现有 Skill | 结构化重任务（工作总结等），不变 |
| 现有 ChatService | 非工具闲聊，不变 |

## 3. 名称 → ID：实体解析层

### 3.1 问题

用户输入名称/简称/商机号；业务接口需要 `user_id`、`project_id`、`dept_id`、日期范围等。

### 3.2 三层机制

**层 A — Resolver（51PM 内置，invoke 前自动执行）**

| resolver | 输入 | 实现参考 |
|----------|------|----------|
| `user` | `nick_name` | `get_user_select_list` / `get_user_info_by_nick_name` |
| `project` | `name`, `sj_num`, 关键词 | `get_project_list` + SearchProjectCondition |
| `dept` | 简称（场景C、测试） | 部门别名表（复用工作总结 prompt 中的官方名映射） |
| `period` | 这周、上周、今天 | 规则 + `today` 注入（与路由一致） |

**层 B — 工具参数双轨**

业务工具 schema 同时接受 `*_id` 与 `*_name`；Proxy 在调用 Service 前统一解析。至少一个有效，否则 `need_slot`。

**层 C — Session 实体缓存**

```json
{
  "entities": {
    "person": { "name": "张三", "id": 123, "label": "张三（项目测试）" },
    "project": { "name": "某项目", "id": 456, "sj_num": "SJ20260001" }
  }
}
```

多轮追问「那他的 bug 呢」时复用 `person.id`。

### 3.3 歧义消歧

`resolve.user("张三")` 命中多人时，Proxy 返回：

```json
{
  "status": "ambiguous",
  "entity_type": "user",
  "candidates": [
    { "id": 1, "label": "张三（项目测试）" },
    { "id": 2, "label": "张三（Web端开发）" }
  ],
  "reply": "找到 2 位「张三」，请回复序号确认：\n1. 张三（项目测试）\n2. 张三（Web端开发）"
}
```

Agent 写入 session `pending_disambiguation`；用户回「2」后继续原工具调用。

### 3.4 与补槽统一

| status | 含义 |
|--------|------|
| `need_slot` | 缺日期、缺项目等 |
| `need_disambiguation` | 名称对应多个实体 |
| `ok` | 工具执行成功 |

## 4. 51PM：Tool Proxy

### 4.1 接口

```
POST /internal_api/agent_tools/invoke
Headers:
  X-Internal-Secret: {aiApiKey.internalSecret}
  X-Internal-User-Id: {userId}
Body:
{
  "tool_id": "work_hour.statistics",
  "params": {
    "start_date": "2026-08-25",
    "end_date": "2026-08-28",
    "person_name": "张三"
  }
}
```

响应：

```json
{
  "status": "ok",
  "data": { ... },
  "resolved_entities": { "person": { "id": 123, "label": "..." } }
}
```

或 `ambiguous` / `need_slot` / `forbidden` / `error`。

### 4.2 白名单配置

路径建议：`config/agent_tools.yaml`（51PM 仓库）

```yaml
tools:
  - id: work_hour.statistics
    summary: 工时数据总览（按人/部门/项目/时间）
    service: data_export
    method: GetWorkHourStatistics
    readonly: true
    params:
      start_date: { required: true, resolver: period }
      end_date: { required: true, resolver: period }
      person_name: { maps_to: user_ids, resolver: user }
      dept_name: { maps_to: dept_id, resolver: dept }
      project_name: { maps_to: project_ids, resolver: project }
```

- **禁止** HTTP 回环调 `manage_api`；在 logic 层直接调对应 `service.Xxx()`。
- 复用现有权限检查（`project_root`、`dept_id` 等）。

### 4.3 元接口

| tool_id | 作用 |
|---------|------|
| `meta.list_capabilities` | 返回白名单工具摘要（分组：项目工时 / QA / 人员部门） |
| `meta.resolve_preview` | 调试用：仅解析实体不查业务 |

### 4.4 安全

- 白名单只读优先；写操作默认关闭
- 每用户限流（如 30 次/分钟）
- `DevAdminLog` 审计：`type=agent_tool_invoke`
- `X-Internal-Secret` 与 Agent `BIZ_INTERNAL_SECRET` 一致
- 响应脱敏：不返回 api_key 等敏感字段

## 5. Agent：工具编排层

### 5.1 模块

| 模块 | 路径（建议） | 职责 |
|------|--------------|------|
| `ToolCatalog` | `app/tools/catalog.py` | 从 51PM 同步或加载工具 manifest |
| `ToolClient` | `app/tools/biz_invoke.py` | 调 `/internal_api/agent_tools/invoke` |
| `ToolOrchestrator` | `app/tools/orchestrator.py` | LLM tool-calling 循环 |
| `EntitySession` | 扩展 `SessionData` | `entities` + `pending_disambiguation` |

### 5.2 优先级（ConversationController）

```
1. _parse_message → 命中已知 Skill intent → 走 Skill（清 tools 上下文）
2. 消息像数据查询/统计 → ToolOrchestrator
3. unknown → ChatService 闲聊
```

路由 prompt 增加：「查数据、统计、列表、多少、对比」等倾向 tools 路径（或独立 `data_query` 分支）。

### 5.3 LLM 循环（Planner-Executor）

```
messages + tools schema
  → LLM 返回 tool_calls 或最终文本
  → 若有 tool_calls：invoke → 结果 append → 再调 LLM（最多 N 轮，默认 5）
  → 若 need_disambiguation / need_slot：中断，回复用户，保存 session
  → 否则汇总为自然语言（飞书纯文本格式，无 Markdown）
```

`HttpLLMClient` 扩展：支持 `tools` / `tool_choice` 参数（OpenAI 兼容）。

### 5.4 能力发现

用户问「你能查什么」「有什么功能」：

- 优先调 `meta.list_capabilities` 或读本地 catalog
- 按三类分组输出（与 51PM 助手人设一致）
- 飞书纯文本，不用 `##`、`**`

## 6. V1 工具白名单（每类 5～10 个）

### 6.1 项目 / 工时（8）

| tool_id | 说明 | 主要解析字段 |
|---------|------|--------------|
| `project.list` | 项目列表 | project_name, sj_num |
| `project.info` | 项目详情 | project_id / project_name |
| `work_hour.statistics` | 工时总览 | person, dept, project, period |
| `work_hour.detail_list` | 工时下钻明细 | 同上 + 分页 |
| `work_hour.daily_estimate` | 按日工时列表 | person, period |
| `moment.stat` | 项目动态统计看板 | project, period |
| `moment.stat_list` | 动态明细列表 | project, period |
| `project_cost.stat` | 项目成本看板 | project, period |

### 6.2 QA / 缺陷（6）

| tool_id | 说明 |
|---------|------|
| `bug.list` | Bug 列表 |
| `qa_stat.kpi` | QA 看板关键指标 |
| `qa_stat.bug` | QA BUG 维度 |
| `qa_stat.detail_list` | QA 下钻列表 |
| `project.moment_risk` | 项目风险动态（经 moment 模块） |

（具体条数以实现时 service 封装为准，保持 5～10。）

### 6.3 人员 / 部门 / 产能（6）

| tool_id | 说明 |
|---------|------|
| `user.select_list` | 按昵称搜人 |
| `user.info` | 用户详情 |
| `dept.capacity_panel` | 部门产能面板 |
| `dept.left_hour_panel` | 部门剩余工时看板 |
| `work_hour.statistics` | （与上共享，按部门维度） |

### 6.4 Resolver（内置，不对用户直接列出）

`user` / `project` / `dept` / `period`

## 7. 飞书集成（51PM）

扩展 `feishu_ai_summary/bot.go` 或新建 `feishu_agent_tools`：

- 数据查询类消息 → `ChatAsUser` 走 Agent 新端点 `/v1/agent/query`（或扩展 `/v1/chat` 内部分支）
- 处理 `need_disambiguation`、`need_slot`：保留 session，引导用户补充
- 回复格式：纯文本（复用 `format_for_feishim` 思路，可在 Agent 侧统一）

与工作总结 Skill、通用闲聊的优先级在 Agent `ConversationController` 统一裁决。

## 8. 配置

### 51PM

| 配置 | 说明 |
|------|------|
| `agentTools.enabled` | 总开关 |
| `agentTools.whitelistFile` | 工具白名单 YAML |
| `agentTools.rateLimitPerMinute` | 限流 |

### AI-Skill-Platform

| 配置 | 说明 |
|------|------|
| `TOOLS_ENABLED` | 是否启用工具编排 |
| `TOOLS_MAX_ROUNDS` | LLM 工具循环上限（默认 5） |
| `BIZ_BASE_URL` | 调 invoke 代理 |

## 9. 测试策略

- 51PM：Resolver 单测（重名、别名、无匹配）；Proxy 权限单测（mock service）
- Agent：Orchestrator 单测（FakeLLM + FakeToolClient）
- 集成：staging 环境 + 内测账号；**不对生产写接口压测**

## 10. 分期

| 阶段 | 交付 |
|------|------|
| **P0** | Tool Proxy + 4 Resolver + 三类各 5 工具 + 单工具查询 + 缺参/歧义追问 |
| **P1** | 多工具组合 + entity session + 飞书入口 + list_capabilities |
| **P2** | 扩白名单 + 管理 UI + 可选写操作（二次确认） |

## 11. 风险与缓解

| 风险 | 缓解 |
|------|------|
| 越权查数据 | 只走 Service 层 + 用户身份 |
| LLM 乱调工具 | 白名单 + 只读 + 限流 |
| 重名误判 | ambiguous 追问 |
| Token 成本 | 工具结果截断 + 最大轮次 |
| 影响线上 | 新 internal 路由，不改 manage_api |
