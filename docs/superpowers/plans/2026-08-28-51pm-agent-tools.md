# 51PM Agent Tools Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 51PM 查询接口以白名单工具形式暴露给 AI，支持意图选工具、多工具组合、名称→ID 解析与缺参/歧义追问，且不影响线上 manage_api。

**Architecture:** 51PM 新增 `/internal_api/agent_tools/invoke`（白名单 + Resolver + Service 调用）；Agent 新增 ToolOrchestrator（LLM tool loop）与 ToolClient；飞书经现有 ai_skill 代理接入。Skill / 闲聊优先级不变。

**Tech Stack:** 51PM GoFrame v2；AI-Skill-Platform FastAPI + httpx + pydantic-settings

**Spec:** `docs/superpowers/specs/2026-08-28-51pm-agent-tools-design.md`

## Global Constraints

- Agent **禁止**直连 `manage_api` 或持有用户 Bearer 调业务 API
- V1 工具默认 **readonly**；写操作不入白名单
- Resolver 在 51PM Proxy 内执行，业务工具 params 可同时接受 `*_name` 与 `*_id`
- 飞书回复 **纯文本**，不用 Markdown 标题/加粗
- `X-Internal-Secret` 与 `BIZ_INTERNAL_SECRET` 一致
- 现有 Skill（`work_hours_ai_summary` 等）优先级 **高于** Tools
- 工具循环默认最多 `TOOLS_MAX_ROUNDS=5` 轮

## File Structure

### 51PM（`E:/51PM`）

| Path | Responsibility |
|------|----------------|
| `api/internal_api/agent_tools/agent_tools.go` | invoke API 契约 |
| `internal/controller/internal_api/agent_tools/agent_tools.go` | HTTP handler |
| `internal/logic/agent_tools/proxy.go` | 白名单校验、限流、审计 |
| `internal/logic/agent_tools/resolver.go` | user/project/dept/period 解析 |
| `internal/logic/agent_tools/registry.go` | 加载 YAML、tool_id → handler |
| `internal/logic/agent_tools/handlers/*.go` | 各工具调 service |
| `config/agent_tools.example.yaml` | 可提交示例白名单 |
| `config/agent_tools.yaml` | 本地/环境配置（gitignore 可选） |
| `internal/cmd/router.go` | 注册 internal 路由 |

### AI-Skill-Platform（`E:/AI-Skill-Platform`）

| Path | Responsibility |
|------|----------------|
| `app/tools/catalog.py` | 工具目录（与 51PM YAML 同步或内嵌子集） |
| `app/tools/biz_invoke.py` | 调 51PM invoke |
| `app/tools/orchestrator.py` | LLM tool loop |
| `app/tools/format.py` | 飞书纯文本格式化 |
| `app/runtime/session.py` | 扩展 entities / pending_disambiguation |
| `app/llm/client.py` | 支持 tools 参数 |
| `app/conversation/controller.py` | Skill > Tools > Chat 分发 |
| `app/api/v1/agent_query.py` | 可选专用端点 `/v1/agent/query` |
| `config/agent_tools_catalog.yaml` | Agent 侧工具描述（给 LLM） |

---

### Task 1: 51PM — agent_tools API 契约与路由

**Files:**
- Create: `E:/51PM/api/internal_api/agent_tools/agent_tools.go`
- Create: `E:/51PM/internal/controller/internal_api/agent_tools/agent_tools.go`
- Modify: `E:/51PM/internal/cmd/router.go`

**Interfaces:**
- Produces:
  - `InvokeReq { ToolId string, Params map[string]any }`
  - `InvokeRes { Status string, Data any, Reply string, Candidates []Candidate, ResolvedEntities map[string]any }`
  - `POST /internal_api/agent_tools/invoke`（校验 `X-Internal-Secret`）

- [ ] **Step 1: 定义 API 结构体**

```go
// api/internal_api/agent_tools/agent_tools.go
type InvokeReq struct {
    g.Meta `path:"/invoke" method:"post" tags:"Agent Tools Internal"`
    ToolId string         `json:"tool_id" v:"required#tool_id is required"`
    Params map[string]any `json:"params"`
}
type Candidate struct {
    Id    int    `json:"id"`
    Label string `json:"label"`
}
type InvokeRes struct {
    Status           string         `json:"status"`
    Data             any            `json:"data,omitempty"`
    Reply            string         `json:"reply,omitempty"`
    Candidates       []Candidate    `json:"candidates,omitempty"`
    ResolvedEntities map[string]any `json:"resolved_entities,omitempty"`
}
```

- [ ] **Step 2: Controller 转发到 logic**

- [ ] **Step 3: router.go 注册 `/internal_api/agent_tools`**

```go
group.Group("/agent_tools", func(g2 *ghttp.RouterGroup) {
    g2.Middleware(middleware.InternalSecret) // 复用 ai_api_key 同款校验
    g2.Bind(internal_api.AgentTools)
})
```

- [ ] **Step 4: 空实现返回 `status=not_implemented` 验证路由**

---

### Task 2: 51PM — Entity Resolver

**Files:**
- Create: `E:/51PM/internal/logic/agent_tools/resolver.go`
- Create: `E:/51PM/internal/logic/agent_tools/resolver_test.go`

**Interfaces:**
- Produces:
  - `ResolveUser(ctx, userId int, nickName string) (id int, label string, candidates []Candidate, err error)`
  - `ResolveProject(ctx, userId int, name string) (...)`
  - `ResolveDept(ctx, alias string) (deptId int, officialName string, candidates []Candidate, err error)`
  - `ResolvePeriod(ctx, phrase string, today time.Time) (start, end string, err error)`

- [ ] **Step 1: user resolver 单测（mock service 或集成 staging）**

- [ ] **Step 2: 实现 ResolveUser**

优先 `get_user_select_list` 按 `nick_name` 模糊查；0 条 → `need_slot`；1 条 → 返回 id；多条 → `ambiguous` + candidates。

- [ ] **Step 3: 实现 ResolveProject**

调 `get_project_list`，支持 `sj_num` 精确匹配。

- [ ] **Step 4: 实现 ResolveDept**

内置别名映射（复用工作总结部门表）。

- [ ] **Step 5: 实现 ResolvePeriod**

支持：今天、这周、上周、本月、YYYY-MM-DD 范围。

---

### Task 3: 51PM — 工具白名单与 Proxy

**Files:**
- Create: `E:/51PM/config/agent_tools.example.yaml`
- Create: `E:/51PM/internal/logic/agent_tools/registry.go`
- Create: `E:/51PM/internal/logic/agent_tools/proxy.go`
- Create: `E:/51PM/internal/logic/agent_tools/handlers/work_hour.go`（首个 handler）

**Interfaces:**
- Produces:
  - `Proxy.Invoke(ctx, operatorUserId int, toolId string, params map[string]any) (*InvokeRes, error)`
  - `meta.list_capabilities` handler

- [ ] **Step 1: example YAML（P0 首批 5+5+5 工具声明）**

- [ ] **Step 2: registry 加载 YAML，校验 tool_id 唯一**

- [ ] **Step 3: proxy.Invoke 流程**

```
校验白名单 → 限流 → 按 YAML 跑 resolver 填 id 字段
→ ambiguous/need_slot 早返回 → handler(ctx, userId, resolvedParams)
→ 审计日志 → InvokeRes
```

- [ ] **Step 4: 实现 `work_hour.statistics` handler**

直接调 `service.DataExport().GetWorkHourStatistics`，传入解析后的 `user_ids`/`dept_id`/`project_ids`。

- [ ] **Step 5: 实现 `meta.list_capabilities`**

返回分组工具摘要字符串。

---

### Task 4: 51PM — 扩充分类 handlers（QA、项目、产能）

**Files:**
- Create: `handlers/project.go`, `handlers/qa.go`, `handlers/dept.go`, `handlers/bug.go`

- [ ] **Step 1: project.list / project.info**

- [ ] **Step 2: moment.stat / moment.stat_list**

- [ ] **Step 3: qa_stat.kpi / qa_stat.bug / bug.list**

- [ ] **Step 4: dept.capacity_panel / user.select_list**

每个 handler：只读、复用 service、返回 JSON data。

---

### Task 5: Agent — ToolClient + Catalog

**Files:**
- Create: `E:/AI-Skill-Platform/app/tools/__init__.py`
- Create: `E:/AI-Skill-Platform/app/tools/biz_invoke.py`
- Create: `E:/AI-Skill-Platform/config/agent_tools_catalog.yaml`

**Interfaces:**
- Produces:
  - `ToolInvokeResult` dataclass（status, data, reply, candidates, resolved_entities）
  - `BizToolClient.invoke(tool_id, params, user_id via context) -> ToolInvokeResult`

- [ ] **Step 1: biz_invoke 调 51PM**

```python
# POST {BIZ_BASE_URL}/internal_api/agent_tools/invoke
# Headers: X-Internal-Secret, X-Internal-User-Id
```

复用 `app/biz/resolve.py` 同级的 internal 调用模式；`user_id` 从 `auth.py` internal 上下文获取。

- [ ] **Step 2: catalog.yaml**

为每个 tool_id 写 `description` + JSON schema params（给 LLM 的 tools 数组）。

- [ ] **Step 3: ToolCatalog.load()**

读取 YAML 生成 OpenAI tools 格式。

---

### Task 6: Agent — LLM tools 支持

**Files:**
- Modify: `E:/AI-Skill-Platform/app/llm/client.py`
- Modify: `E:/AI-Skill-Platform/app/config.py`

- [ ] **Step 1: Settings 增加 `tools_enabled`, `tools_max_rounds`**

- [ ] **Step 2: HttpLLMClient.complete_with_tools(messages, tools, tool_choice="auto")**

POST body 增加 `tools`；解析 `tool_calls`；若无 tool_calls 返回 assistant content。

- [ ] **Step 3: FakeLLMClient 支持测试**

---

### Task 7: Agent — ToolOrchestrator + Session 扩展

**Files:**
- Create: `E:/AI-Skill-Platform/app/tools/orchestrator.py`
- Create: `E:/AI-Skill-Platform/app/tools/format.py`
- Modify: `E:/AI-Skill-Platform/app/runtime/session.py`
- Modify: `E:/AI-Skill-Platform/app/conversation/controller.py`

**Interfaces:**
- Produces:
  - `ToolOrchestrator.run(message, session_id) -> RuntimeResult`
  - Session 字段：`entities`, `pending_disambiguation`, `pending_tool`

- [ ] **Step 1: session 扩展 entities / pending 字段**

- [ ] **Step 2: orchestrator 主循环**

```python
for round in range(max_rounds):
    resp = llm.complete_with_tools(messages, tools=catalog.openai_tools())
    if resp.tool_calls:
        for call in resp.tool_calls:
            result = biz.invoke(call.name, json.loads(call.arguments))
            if result.status in ("need_slot", "need_disambiguation", "ambiguous"):
                return RuntimeResult(status=..., reply=result.reply, ...)
            messages.append(tool_result_message(call.id, result.data))
        continue
    return RuntimeResult(status="ok", reply=format_for_feishim(resp.content))
```

- [ ] **Step 3: 处理用户回复序号消歧**

若 `pending_disambiguation`，将用户输入「2」映射为 candidate id，继续 pending_tool。

- [ ] **Step 4: controller 分发**

```python
if self._looks_like_data_query(message) or session.pending_tool:
    return tool_orchestrator.run(...)
```

`looks_like_data_query`：路由 LLM 返回 intent `data_query` 或关键词启发（实现时以路由 intent 为准）。

- [ ] **Step 5: 新增路由 intent `data_query` 或在 prompt 中让 unknown 走 tools**

推荐：catalog 增加虚拟 intent `agent_tools_query`，路由命中后走 orchestrator。

---

### Task 8: 飞书入口 + 文档

**Files:**
- Modify: `E:/51PM/internal/logic/feishu_ai_summary/bot.go`（或新建 feishu_agent_query）
- Modify: `E:/AI-Skill-Platform/docs/architecture.md`
- Modify: `E:/51PM/docs/superpowers/specs/`（可选补充）

- [ ] **Step 1: 飞书 bot 对 `data_query` / tools 结果转发 reply**

处理 `need_disambiguation`、`need_slot`，保留 session。

- [ ] **Step 2: 更新 architecture.md 工具链说明**

- [ ] **Step 3: staging 联调清单**

内测账号配置 Agent Key → 飞书问「查一下 XX 项目这周工时」→ 验证解析、歧义、组合。

---

## Spec Self-Review

| Spec 要求 | Task |
|-----------|------|
| 白名单只读 | Task 3, 4 |
| Internal Proxy | Task 1, 3 |
| 名称→ID | Task 2, 3 |
| 歧义追问 | Task 2, 7 |
| 多工具组合 | Task 7 |
| list_capabilities | Task 3, 5 |
| 不影响 manage_api | Task 3（直调 service） |
| 三类各 5～10 工具 | Task 3, 4 |
| Skill 优先 | Task 7 |
| 飞书纯文本 | Task 7 format |

无 TBD 占位符。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-08-28-51pm-agent-tools.md`.

Spec written to `docs/superpowers/specs/2026-08-28-51pm-agent-tools-design.md`. Please review and say if you want changes before implementation.

**Execution options:**

1. **Subagent-Driven** — 按 Task 派生子 agent，51PM 与 Agent 可并行
2. **Inline Execution** — 当前会话从 Task 1 逐步实现

建议先做 **Task 1～3（51PM Proxy + Resolver）**，再做 Agent 编排，最后接飞书。
