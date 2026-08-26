# 物理 AI 资讯定时推送 — 设计规格

> 日期：2026-08-26  
> 状态：已评审通过（对话确认）  
> 仓库：AI-Skill-Platform（方案 1：本仓库独立模块 + 进程内定时）

## 1. 目标与非目标

### 目标

面向公司员工，在工作日固定时段将**中文物理 AI / 具身智能行业资讯**整合为「洞察简报」，通过**飞书企业自建应用**推送到可配置的多个群，帮助大家及时了解行业动态、洞察市场。

### 成功标准

1. 工作日可按配置的多个时段（默认 `09:00`、`18:00`）自动推送。
2. 推送目标群可多选、可改配置；飞书卡片为「蓝头洞察卡」样式。
3. 内容形态：一段「今日看点」+ 5～8 条精选（标题、来源、一句话摘要、原文链接）。
4. 支持 CLI 手动试推与 `--dry-run` 预览。
5. 密钥不入库；示例配置可提交。

### 非目标（本期不做）

- 51PM 后台配置 UI / Web 管理页
- 英文源抓取与翻译
- 群自定义 Webhook（本期用自建应用 `chat_id`）
- 做成现有 `/v1/execute` Skill（与请求-响应模型不匹配）
- 用户级 OAuth 调 LLM（定时任务无登录态）

## 2. 用户与场景

| 角色 | 场景 |
|------|------|
| 员工（群成员） | 工作日早晚在飞书群收到可读的行业简报，点标题读原文 |
| 运维/负责人 | 改 YAML / `.env` 调整时段、群、来源开关；用 CLI 试推 |

## 3. 架构

独立子系统 `app/news_digest/`，与现有 skill、`/v1/execute` **零耦合**。FastAPI 应用 lifespan 中按配置挂载调度器。

```
配置 (YAML + .env)
        │
        ▼
┌───────────────────┐
│  Scheduler        │  工作日多时段；可禁用
│  + 手动 CLI       │  python -m app.news_digest [--dry-run] [--force]
└─────────┬─────────┘
          ▼
┌───────────────────┐
│  Collectors       │  中文源并行抓取 → 统一 Article 结构
└─────────┬─────────┘
          ▼
┌───────────────────┐
│  Pipeline         │  去重 → 时效过滤 → 精选 → LLM「今日看点」
└─────────┬─────────┘
          ▼
┌───────────────────┐
│  Card + Feishu    │  蓝头洞察卡 → 多 chat_id 发送
└───────────────────┘
```

### 模块边界

| 单元 | 职责 | 依赖 |
|------|------|------|
| `config` | 加载/校验 YAML + 环境变量 | 无业务依赖 |
| `collectors/*` | 各源抓取，输出统一 `Article` | HTTP 客户端 |
| `pipeline` | 去重、过滤、精选、调 LLM | collectors 输出、LLM 客户端 |
| `card` | 渲染飞书互动卡片 JSON | pipeline 输出 |
| `feishu` | `tenant_access_token`、发消息 | 飞书开放平台 |
| `scheduler` | 注册工作日多时段任务 | pipeline + feishu |
| `__main__` | CLI 入口 | 同上 |

## 4. 数据流（单次推送）

1. **采集**：对 `sources` 中 `enabled: true` 的源并行抓取；时间窗默认 `lookback_hours: 36`。
2. **规范化**：每条统一为  
   `{ title, url, source_id, source_name, published_at?, snippet? }`。
3. **去重**：优先 URL 规范化后去重，其次标题近似去重。
4. **精选**：按时效与相关性排序后取前 `max_items` 条（默认 8）。有稿时尽量凑满 5～8 条；不足 5 条仍推已有条目。
5. **洞察**：LLM 基于精选列表生成「今日看点」约 60～120 字中文。
6. **渲染**：蓝头洞察卡（见第 6 节）。
7. **推送**：对配置的每个 target 解析 `chat_id` 并发送。
8. **空结果**：`skip_if_empty: true`（默认）时整次跳过，不发「暂无」；可用 `--force` 覆盖（CLI）。

## 5. 配置

### 5.1 示例文件（可提交）

路径：`config/news_digest.example.yaml`（可提交）。  
本地复制为 `config/news_digest.yaml`（加入 `.gitignore`；文件本身不含密钥，密钥只在 `.env`）。

```yaml
enabled: true
timezone: Asia/Shanghai

schedule:
  weekdays: [1, 2, 3, 4, 5]   # Monday=1 … Sunday=7
  times: ["09:00", "18:00"]

targets:
  - outsource
  # - physical-ai-team

sources:
  - id: zhiding_physical_ai
    name: 至顶网·物理AI
    enabled: true
  - id: zaker_physical_ai
    name: ZAKER·物理AI
    enabled: true
  - id: jiqizhixin_embodied
    name: 机器之心·具身/机器人
    enabled: true
  - id: qbitai_robotics
    name: 量子位·机器人/具身
    enabled: true
  - id: gg_robot
    name: 高工机器人
    enabled: true

digest:
  max_items: 8
  lookback_hours: 36
  skip_if_empty: true
  card_style: blue_header
```

### 5.2 环境变量（仅 `.env`，勿提交）

| 变量 | 说明 |
|------|------|
| `NEWS_DIGEST_ENABLED` | 可选总开关。若设置，**覆盖** YAML `enabled`（`true`/`false`/`1`/`0`） |
| `FEISHU_APP_ID` | 自建应用 app_id |
| `FEISHU_APP_SECRET` | 自建应用 app_secret |
| `FEISHU_CHAT_<KEY>` | 例如 `FEISHU_CHAT_OUTSOURCE=oc_xxx`，与 YAML `targets` 中的 key 对应（大写） |
| `NEWS_DIGEST_LLM_BASE_URL` | 定时任务用 LLM |
| `NEWS_DIGEST_LLM_API_KEY` | 定时任务用 LLM |
| `NEWS_DIGEST_LLM_MODEL` | 模型名 |

约定：`targets` 里的 `outsource` 对应 `FEISHU_CHAT_OUTSOURCE`。

### 5.3 飞书侧前置条件

- 自建应用已开通发消息等所需权限。
- 应用机器人已拉入目标群；已取得各群 `chat_id`（`oc_…`）。

## 6. 飞书卡片样式（已选：蓝头洞察卡）

`card_style: blue_header`

结构：

1. **顶栏**：渐变蓝底；副标题「物理 AI 行业简报 · 工作日」；主标题「M月D日 早间/晚间看点」（按推送时刻映射）。
2. **今日看点**：浅蓝背景 + 左侧色条引用块，60～120 字。
3. **精选列表**：编号 1…N；每条含标题（可点击跳转原文）、来源名、一句话摘要。
4. **页脚**：例如「点击标题可跳转原文 · 共 N 条」。

实现使用飞书互动卡片（schema 以开放平台当前版本为准，实现计划中锁定具体 JSON 模板）。

## 7. 资讯源（中文，本期）

| id | 名称 | 备注 |
|----|------|------|
| `zhiding_physical_ai` | 至顶网·物理AI | 用户指定 |
| `zaker_physical_ai` | ZAKER·物理AI | 用户指定 |
| `jiqizhixin_embodied` | 机器之心·具身/机器人相关栏目或标签 | 实现时锁定可抓取 URL |
| `qbitai_robotics` | 量子位·机器人/具身相关 | 同上 |
| `gg_robot` | 高工机器人 | 同上 |

采集策略：优先 RSS / 稳定列表页；必要时 HTML 解析。单源失败不阻断整次任务。

不在本期：英文源（The Robot Report、Deploy Report 等）— 可后续扩展 `sources`。

## 8. 调度

- 库：进程内调度（如 APScheduler），时区 `Asia/Shanghai`。
- 触发：`weekdays` ∩ `times`；仅当 `enabled` 为真时注册。
- 防重入：同一 tick 进程内锁；可选本地「槽位已发送」标记，避免重叠或重启后短时重复（实现计划细化存储位置，如本地文件）。
- 部署窗口漏推：可接受；用 CLI 补推。

## 9. 异常与降级

| 情况 | 行为 |
|------|------|
| 单源抓取失败 | 日志 + 跳过该源，继续 |
| 全部源失败或精选为空 | `skip_if_empty` 则跳过推送 |
| LLM 失败 | 降级：仍推精选列表，省略「今日看点」块（本期不做「必须有洞察才推送」开关） |
| 单个群发送失败 | 该群有限次重试后记错误日志；其他群继续 |
| 调度异常 | 不拖垮 FastAPI 主进程；错误进日志 |

## 10. CLI

```bash
python -m app.news_digest                 # 立即跑一轮并推送
python -m app.news_digest --dry-run       # 采集+生成，打印/写出卡片 JSON，不发送
python -m app.news_digest --force         # 空结果也尝试推送（若仍无条目则明确退出码）
```

## 11. 与现有系统关系

- **不**走 51PM 飞书编排；本期全在本仓库。
- **不**修改现有 skill 的鉴权与 execute 路径。
- LLM 使用 `NEWS_DIGEST_LLM_*`，**不**使用用户 Bearer / 51PM resolve 个人 Key。
- FastAPI `main` 仅增加可选 lifespan 钩子启动/停止 scheduler。

## 12. 验收清单

- [ ] 配置工作日 `09:00`、`18:00` 与至少一个 `chat_id`，服务常驻时可收到蓝头卡片。
- [ ] 卡片含「今日看点」与 5～8 条（有足够稿源时）；标题可跳转。
- [ ] `--dry-run` 可预览且不发群。
- [ ] 关闭某 `source` / 修改 `times` / 增减 `targets` 后行为符合配置。
- [ ] `.env` 与含密钥文件未进入 git；`news_digest.example.yaml` 可提交。
- [ ] 单源故障时其余源仍可出简报。

## 13. 决策记录

| 决策 | 选择 |
|------|------|
| 部署位置 | 本仓库独立模块（非 51PM、非 Skill） |
| 飞书通道 | 企业自建应用 + `chat_id` |
| 节奏 | 工作日固定多时段，默认 09:00 + 18:00 |
| 内容形态 | 洞察简报（今日看点 + 精选） |
| 配置方式 | YAML + `.env` |
| 语言 | 仅中文源 |
| 卡片样式 | 蓝头洞察卡（`blue_header`） |
| 调度方式 | 进程内 scheduler + CLI |
