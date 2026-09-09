# AI Skill Platform

FastAPI agent shell with LLM-driven chat and direct skill execution.
对外由 **51PM** 代理 `/manage_api/ai_skill/execute`、`/manage_api/ai_skill/chat`；本服务仅内网监听，浏览器不要直连。

模型凭据来自用户在 51PM 配置的个人 API Key（按请求 resolve），进程内无全局 `LLM_BASE_URL` / `LLM_API_KEY`，**不使用本地模型**。

整体架构见 [`docs/architecture.md`](docs/architecture.md)。

## Requirements

- Python 3.11+
- 已启动的 51PM（`BIZ_BASE_URL` + `BIZ_INTERNAL_SECRET` 与 51PM `aiApiKey.internalSecret` 一致）

## Install

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
# Windows
copy .env.example .env
# Linux / macOS
cp .env.example .env
```

## Start

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

`HOST` / `PORT` 仅作文档默认值；uvicorn 不会自动读 `.env` 里的这两项。`LLM_TIMEOUT_SECONDS`（默认 `900`）等从 `.env` 加载。51PM `aiSkill.baseUrl` 需指向本进程实际地址。

## API examples

内网直连本服务时必须带用户 `Authorization: Bearer <oauthToken>`。前端应打 51PM 代理，而不是下列地址。

### Health

```bash
curl -s http://127.0.0.1:8000/health
```

Expected: `{"status":"ok"}`

### Execute — echo

```bash
curl -s -X POST http://127.0.0.1:8000/v1/execute \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <oauthToken>" \
  -d "{\"intent\":\"echo\",\"slots\":{\"text\":\"hi\"}}"
```

### Execute — health skill

```bash
curl -s -X POST http://127.0.0.1:8000/v1/execute \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <oauthToken>" \
  -d "{\"intent\":\"health\",\"slots\":{}}"
```

## 物理 AI 资讯定时推送

工作日分 **两次** 推送飞书群：早间 **行业资讯**、晚间 **技术情报**。与 skill / 用户 OAuth LLM 无关。

1. 复制配置：`copy config\news_digest.example.yaml config\news_digest.yaml`
2. `.env` 填写：`FEISHU_APP_ID`、`FEISHU_APP_SECRET`、`FEISHU_CHAT_OUTSOURCE`、`NEWS_DIGEST_LLM_*`
3. 预览某一班：
   - `python -m app.news_digest --channel news --dry-run`
   - `python -m app.news_digest --channel tech --dry-run`
4. 正式推送去掉 `--dry-run`；定时需 `NEWS_DIGEST_ENABLED=true` 后启动 uvicorn
5. **同一飞书群**内已成功推送的文章默认 **7 天内不再推**（URL 或近似标题，按 `chat_id` 隔离）；记录在 `.news_digest_sent.json`，`dry-run` 不写入。窗口可改 `digest.suppress_hours`
6. **行业资讯**优先最新高分稿，不够 8 条用未推过的历史相关稿补满。`news_lookback_hours: 0` 表示不按发布时间截断。飞书**发送成功后**才写入 `.news_digest_sent.json`

### 当前可爬来源

| 频道 | 来源 |
|---|---|
| 行业资讯 | 至顶网、ZAKER、量子位、TechCrunch AI、NVIDIA Newsroom、IEEE Spectrum（Robotics/AI）、Robotics Tomorrow、New Atlas、Wired / The Verge / MIT TR / Ars / BBC 等国外 RSS（关键词筛选 + 中文摘要） |
| 技术情报 | 英伟达中文博客 + Physical AI RSS、NVIDIA Newsroom、IEEE Spectrum Robotics、arXiv、Hugging Face Blog |

已下线不可爬源：高工机器人（503）、机器之心（反爬）、36氪搜索页、The Robot Report / RBR（403）。

关键词与重要性权重可改：`config/news_digest_keywords.yaml`（Physical AI / 世界模型 / 仿真训练等）。评分低于 `digest.min_score` 的条目不会进精选。

英文条目保留原文链接，**摘要统一中文 AI 阅读/翻译**。

规格：`docs/superpowers/specs/2026-08-26-physical-ai-news-digest-design.md`
