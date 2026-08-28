# 飞书工作总结机器人 — Agent 侧补充

> 日期：2026-08-14（更新 2026-08-28）  
> 主规格：51PM `docs/superpowers/specs/2026-08-14-feishu-work-summary-bot-design.md`

飞书编排在 51PM。Agent 仅两处改动：

1. `POST /internal_api/ai_api_key/resolve` 增加 `user_id`（与 `oauth_token` 二选一）。
2. `POST /v1/execute` 允许 51PM 用 `X-Internal-Secret` + `X-Internal-User-Id` 代替用户 Bearer。

skill 仍是 `work_hours_ai_summary`，入参 `context` 由 51PM 装配。

---

## 自定义输出格式（2026-08-28）

Agent 侧已支持可选槽位 `output_format`。用户在飞书中说：

- `@机器人 张三这周工作总结，只要列表不要评分`
- `@机器人 帮我写周报格式：本周完成、下周计划、风险`

51PM 在 `/v1/route` 后应将格式要求写入 `slots.output_format`（或 `user_note`），再调 `/v1/execute`。Agent 会**优先按用户格式输出**，未指定时仍用默认八节模板。

路由示例（NLU 抽取）：

```json
{
  "intent": "work_hours_ai_summary",
  "slots": {
    "person_name": "张三",
    "start_date": "2026-08-25",
    "end_date": "2026-08-28",
    "output_format": "只要 bullet 列表，不要评分和改进建议"
  }
}
```

---

## 群聊支持（2026-08-28，需 51PM 改动）

Agent 层**不区分**私聊与群聊；限制在 51PM `FeishuEvent` 分发逻辑。

当前若工作总结仅在私聊（`p2p`）触发，51PM 需放开：

1. **群聊** `@机器人` 消息也进入 `feishu_ai_summary` 处理链（与架构文档示例 `@51PM 工作总结` 一致）。
2. 群聊规则与现有一致：须真正 `@` 本机器人；剥离 `@_user_N` 占位符。
3. `person_name` / `dept_name` 从消息文本抽取；未点名时总结**发送者本人**（`open_id` 映射用户）。
4. 群聊结果回复到**当前群**（`chat_id`），私聊仍回复私聊会话。

Agent 无需新增接口；51PM 装配 `context` 后照常 `POST /v1/execute`。
