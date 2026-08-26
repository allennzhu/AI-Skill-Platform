# AI Skill Platform

FastAPI agent shell with LLM-driven chat and direct skill execution.
对外由 **51PM** 代理 `/manage_api/ai_skill/execute`、`/manage_api/ai_skill/chat`；本服务仅内网监听，浏览器不要直连。

模型凭据来自用户在 51PM 配置的个人 API Key（按请求 resolve），进程内无全局 `LLM_BASE_URL` / `LLM_API_KEY`。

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

工作日按配置时段采集中文物理 AI 资讯，生成「今日看点」蓝头飞书卡片，推送到指定群。与 skill / 用户 OAuth LLM 无关。

1. 复制配置：`copy config\news_digest.example.yaml config\news_digest.yaml`（Linux/macOS 用 `cp`）
2. 在 `.env` 填写：`FEISHU_APP_ID`、`FEISHU_APP_SECRET`、`FEISHU_CHAT_OUTSOURCE`，以及 `NEWS_DIGEST_LLM_*`
3. 预览（不发群）：`python -m app.news_digest --dry-run`
4. 试推：去掉 `--dry-run`；定时推送将 `NEWS_DIGEST_ENABLED=true`（或 YAML `enabled: true`）后启动 uvicorn

规格与计划见 `docs/superpowers/specs/2026-08-26-physical-ai-news-digest-design.md`。
