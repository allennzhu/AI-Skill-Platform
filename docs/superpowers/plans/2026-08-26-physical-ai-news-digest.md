# Physical AI News Digest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在本仓库实现工作日定时「物理 AI 洞察简报」：多中文源采集 → 精选 → LLM 今日看点 → 飞书蓝头互动卡片推多群，并支持 YAML 配置与 CLI 试推。

**Architecture:** 独立子系统 `app/news_digest/`，与 skill/`/v1/execute` 零耦合。FastAPI lifespan 挂 APScheduler；密钥与 chat_id 仅 `.env`；业务参数在 `config/news_digest.yaml`。飞书用自建应用 `tenant_access_token` + `POST /open-apis/im/v1/messages?receive_id_type=chat_id`，`msg_type=interactive`，卡片 `schema: "2.0"`。

**Tech Stack:** Python 3.11+、FastAPI、httpx、PyYAML、pydantic、APScheduler、BeautifulSoup4、pytest；LLM 为 OpenAI 兼容 Chat Completions（`NEWS_DIGEST_LLM_*`）。

**Spec:** `docs/superpowers/specs/2026-08-26-physical-ai-news-digest-design.md`

## Global Constraints

- 与现有 skill / 用户 Bearer / 51PM resolve **不得耦合**；LLM 只用 `NEWS_DIGEST_LLM_*`
- 禁止把 `FEISHU_APP_SECRET`、真实 `oc_` chat_id、LLM Key 提交进 git
- `NEWS_DIGEST_ENABLED` 若设置则覆盖 YAML `enabled`
- `targets` 中的 `outsource` 对应环境变量 `FEISHU_CHAT_OUTSOURCE`
- 卡片样式固定 `blue_header`（蓝头洞察卡）；时区默认 `Asia/Shanghai`
- 单源失败不阻断整次任务；LLM 失败则省略「今日看点」仍推列表；`skip_if_empty: true` 时无条目跳过推送
- 测试默认不访问外网：collector 单测使用 HTML fixture；feishu/LLM 用 httpx mock

## File Structure

| Path | Responsibility |
|------|----------------|
| `app/news_digest/models.py` | `Article`、`DigestPayload`、配置 pydantic 模型 |
| `app/news_digest/config.py` | 加载 YAML + env，解析 chat_id |
| `app/news_digest/collectors/base.py` | Collector 协议与注册表 |
| `app/news_digest/collectors/zhiding.py` | 至顶网物理 AI 列表页 |
| `app/news_digest/collectors/zaker.py` | ZAKER 物理 AI 相关列表/搜索页 |
| `app/news_digest/collectors/jiqizhixin.py` | 机器之心相关列表 |
| `app/news_digest/collectors/qbitai.py` | 量子位相关列表 |
| `app/news_digest/collectors/gg_robot.py` | 高工机器人列表 |
| `app/news_digest/pipeline.py` | 去重、时效过滤、截断、`build_insight` |
| `app/news_digest/card.py` | 蓝头卡片 schema 2.0 JSON |
| `app/news_digest/feishu.py` | token + 发消息 |
| `app/news_digest/llm.py` | 系统级 LLM 调用 |
| `app/news_digest/runner.py` | 编排一次完整 run |
| `app/news_digest/scheduler.py` | APScheduler 注册/启停 |
| `app/news_digest/__init__.py` | 包标记 |
| `app/news_digest/__main__.py` | CLI |
| `config/news_digest.example.yaml` | 可提交示例 |
| `config/news_digest.yaml` | 本地配置（gitignore） |
| `tests/news_digest/...` | 单测与 fixtures |
| `app/main.py` | lifespan 挂 scheduler |
| `requirements.txt` | 新增依赖 |
| `.env.example` | 新环境变量说明 |
| `.gitignore` | `config/news_digest.yaml` |

---

### Task 1: 模型与配置加载

**Files:**
- Create: `app/news_digest/__init__.py`
- Create: `app/news_digest/models.py`
- Create: `app/news_digest/config.py`
- Create: `config/news_digest.example.yaml`
- Modify: `.gitignore`
- Create: `tests/news_digest/test_config.py`
- Create: `tests/news_digest/fixtures/minimal.yaml`

**Interfaces:**
- Produces:
  - `Article(title: str, url: str, source_id: str, source_name: str, published_at: datetime | None = None, snippet: str | None = None)`
  - `DigestPayload(slot_label: str, insight: str | None, items: list[Article], generated_at: datetime)`
  - `NewsDigestSettings`（含 `enabled`, `timezone`, `schedule.weekdays`, `schedule.times`, `targets`, `sources`, `digest.*`, `feishu_app_id`, `feishu_app_secret`, `chat_ids: dict[str, str]`, `llm_base_url`, `llm_api_key`, `llm_model`）
  - `load_settings(yaml_path: Path | None = None, env: Mapping[str, str] | None = None) -> NewsDigestSettings`

- [ ] **Step 1: Write failing config tests**

```python
# tests/news_digest/test_config.py
from pathlib import Path
from app.news_digest.config import load_settings

FIXTURE = Path(__file__).parent / "fixtures" / "minimal.yaml"

def test_load_settings_maps_chat_env():
    s = load_settings(
        FIXTURE,
        env={
            "FEISHU_APP_ID": "cli_x",
            "FEISHU_APP_SECRET": "sec",
            "FEISHU_CHAT_OUTSOURCE": "oc_abc",
            "NEWS_DIGEST_LLM_BASE_URL": "https://api.example/v1",
            "NEWS_DIGEST_LLM_API_KEY": "k",
            "NEWS_DIGEST_LLM_MODEL": "m",
        },
    )
    assert s.enabled is True
    assert s.schedule.times == ["09:00", "18:00"]
    assert s.chat_ids["outsource"] == "oc_abc"
    assert s.digest.card_style == "blue_header"

def test_env_enabled_overrides_yaml():
    s = load_settings(
        FIXTURE,
        env={
            "NEWS_DIGEST_ENABLED": "false",
            "FEISHU_APP_ID": "cli_x",
            "FEISHU_APP_SECRET": "sec",
            "FEISHU_CHAT_OUTSOURCE": "oc_abc",
            "NEWS_DIGEST_LLM_BASE_URL": "https://api.example/v1",
            "NEWS_DIGEST_LLM_API_KEY": "k",
            "NEWS_DIGEST_LLM_MODEL": "m",
        },
    )
    assert s.enabled is False
```

- [ ] **Step 2: Add fixture YAML**

```yaml
# tests/news_digest/fixtures/minimal.yaml
enabled: true
timezone: Asia/Shanghai
schedule:
  weekdays: [1, 2, 3, 4, 5]
  times: ["09:00", "18:00"]
targets:
  - outsource
sources:
  - id: zhiding_physical_ai
    name: 至顶网·物理AI
    enabled: true
digest:
  max_items: 8
  lookback_hours: 36
  skip_if_empty: true
  card_style: blue_header
```

- [ ] **Step 3: Run tests — expect fail**

Run: `pytest tests/news_digest/test_config.py -v`  
Expected: FAIL（模块不存在）

- [ ] **Step 4: Implement models + config**

`models.py`：用 pydantic `BaseModel` 定义 `Article`、`DigestPayload`、嵌套的 schedule/source/digest 配置块。

`config.py` 要点：
- 用 `yaml.safe_load` 读文件
- `chat_ids`：对每个 `targets` 项 `key`，读 `env[f"FEISHU_CHAT_{key.upper().replace('-', '_')}"]`，缺失则 `ValueError`
- `NEWS_DIGEST_ENABLED`：若存在，解析为 bool 并覆盖 `enabled`
- 默认 yaml 路径：`Path("config/news_digest.yaml")`（相对仓库根；也可用 `Path(__file__).resolve().parents[2] / "config" / "news_digest.yaml"`）

- [ ] **Step 5: Write example yaml + gitignore**

复制 fixture 结构到 `config/news_digest.example.yaml`（补全 5 个 sources，与 spec 一致）。  
`.gitignore` 增加一行：`config/news_digest.yaml`

- [ ] **Step 6: Run tests — expect pass**

Run: `pytest tests/news_digest/test_config.py -v`  
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add app/news_digest/__init__.py app/news_digest/models.py app/news_digest/config.py \
  config/news_digest.example.yaml tests/news_digest/ .gitignore
git commit -m "feat(news_digest): add models and config loader"
```

---

### Task 2: 去重、时效过滤与精选

**Files:**
- Create: `app/news_digest/pipeline.py`
- Create: `tests/news_digest/test_pipeline.py`

**Interfaces:**
- Consumes: `Article`, `lookback_hours`, `max_items`
- Produces:
  - `normalize_url(url: str) -> str`（去 fragment、统一 scheme/host 小写、去掉尾部 `/` 除根路径）
  - `filter_by_lookback(items: list[Article], *, now: datetime, lookback_hours: int) -> list[Article]`（`published_at is None` 的条目保留）
  - `dedupe_articles(items: list[Article]) -> list[Article]`（先 URL，再规范化标题：去空白、小写）
  - `select_articles(items: list[Article], *, max_items: int) -> list[Article]`（按 `published_at` 降序，None 靠后，再截断）

- [ ] **Step 1: Write failing tests**

```python
from datetime import datetime, timezone, timedelta
from app.news_digest.models import Article
from app.news_digest.pipeline import dedupe_articles, filter_by_lookback, select_articles

def _a(title, url, hours_ago=1, source="s"):
    return Article(
        title=title,
        url=url,
        source_id=source,
        source_name=source,
        published_at=datetime.now(timezone.utc) - timedelta(hours=hours_ago),
    )

def test_dedupe_by_url_and_title():
    items = [
        _a("Hello", "https://Ex.com/a/"),
        _a("Hello", "https://ex.com/a"),
        _a("Other", "https://ex.com/b"),
    ]
    out = dedupe_articles(items)
    assert len(out) == 2

def test_lookback_keeps_none_and_recent():
    now = datetime.now(timezone.utc)
    items = [
        _a("old", "https://ex.com/old", hours_ago=100),
        _a("new", "https://ex.com/new", hours_ago=1),
        Article(title="unk", url="https://ex.com/u", source_id="s", source_name="s", published_at=None),
    ]
    out = filter_by_lookback(items, now=now, lookback_hours=36)
    urls = {x.url for x in out}
    assert "https://ex.com/new" in urls or any("new" in x.url for x in out)
    assert any(x.title == "unk" for x in out)
    assert not any(x.title == "old" for x in out)

def test_select_max_items():
    items = [_a(f"t{i}", f"https://ex.com/{i}", hours_ago=i) for i in range(10)]
    out = select_articles(items, max_items=3)
    assert len(out) == 3
```

- [ ] **Step 2: Run — expect fail**

Run: `pytest tests/news_digest/test_pipeline.py -v`  
Expected: FAIL

- [ ] **Step 3: Implement `pipeline.py` 过滤函数（本任务不含 LLM）**

实现上述四个函数。`dedupe_articles` 保序：保留先出现的。

- [ ] **Step 4: Run — expect pass**

Run: `pytest tests/news_digest/test_pipeline.py -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/news_digest/pipeline.py tests/news_digest/test_pipeline.py
git commit -m "feat(news_digest): add dedupe and selection pipeline"
```

---

### Task 3: 蓝头洞察卡渲染

**Files:**
- Create: `app/news_digest/card.py`
- Create: `tests/news_digest/test_card.py`

**Interfaces:**
- Consumes: `DigestPayload`
- Produces: `build_blue_header_card(payload: DigestPayload) -> dict`  
  返回飞书卡片 JSON 对象（尚未 `json.dumps`），必须含 `"schema": "2.0"`、`header.template == "blue"`、body 中含「今日看点」（若 `insight` 非空）与各条目 markdown 链接。

- [ ] **Step 1: Write failing test**

```python
from datetime import datetime, timezone
from app.news_digest.models import Article, DigestPayload
from app.news_digest.card import build_blue_header_card

def test_blue_header_card_structure():
    payload = DigestPayload(
        slot_label="早间看点",
        insight="世界模型与落地并行加速。",
        items=[
            Article(
                title="标题A",
                url="https://example.com/a",
                source_id="zaker_physical_ai",
                source_name="ZAKER·物理AI",
                snippet="摘要A",
            )
        ],
        generated_at=datetime(2026, 8, 26, 9, 0, tzinfo=timezone.utc),
    )
    card = build_blue_header_card(payload)
    assert card["schema"] == "2.0"
    assert card["header"]["template"] == "blue"
    assert "早间看点" in card["header"]["title"]["content"]
    body = str(card["body"])
    assert "今日看点" in body
    assert "标题A" in body
    assert "https://example.com/a" in body
```

- [ ] **Step 2: Run — expect fail**

Run: `pytest tests/news_digest/test_card.py -v`

- [ ] **Step 3: Implement card**

使用 schema 2.0：

```python
{
  "schema": "2.0",
  "config": {"update_multi": True, "width_mode": "fill"},
  "header": {
    "template": "blue",
    "title": {"tag": "plain_text", "content": f"{month}月{day}日 {slot_label}"},
    "subtitle": {"tag": "plain_text", "content": "物理 AI 行业简报 · 工作日"},
  },
  "body": {
    "direction": "vertical",
    "elements": [
      # markdown: **今日看点** + insight（若有）
      # 每条: **N. [title](url)**\n来源 · snippet
      # 页脚 markdown
    ],
  },
}
```

日期取自 `payload.generated_at`，转 `Asia/Shanghai` 再格式化（可用 `zoneinfo.ZoneInfo`）。

- [ ] **Step 4: Run — expect pass**

- [ ] **Step 5: Commit**

```bash
git add app/news_digest/card.py tests/news_digest/test_card.py
git commit -m "feat(news_digest): render Feishu blue-header card"
```

---

### Task 4: 飞书客户端

**Files:**
- Create: `app/news_digest/feishu.py`
- Create: `tests/news_digest/test_feishu.py`

**Interfaces:**
- Produces:
  - `class FeishuClient:`
    - `__init__(self, app_id: str, app_secret: str, *, http: httpx.Client | None = None)`
    - `get_tenant_access_token(self) -> str`
    - `send_interactive(self, chat_id: str, card: dict) -> None`  
      `POST https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id`  
      body: `{"receive_id": chat_id, "msg_type": "interactive", "content": json.dumps(card, ensure_ascii=False)}`  
      若 `code != 0` 抛 `FeishuAPIError`
  - `send_to_targets(self, chat_ids: dict[str, str], targets: list[str], card: dict) -> list[str]`  
    返回成功的 target key 列表；单群失败记 warning 日志后继续，全部失败则抛错

- [ ] **Step 1: Write failing tests with httpx mock transport**

```python
import json
import httpx
from app.news_digest.feishu import FeishuClient

def test_get_token_and_send(monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if request.url.path.endswith("/auth/v3/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "t-123", "expire": 7200})
        if "/im/v1/messages" in str(request.url):
            body = json.loads(request.content.decode())
            assert body["msg_type"] == "interactive"
            assert body["receive_id"] == "oc_1"
            content = json.loads(body["content"])
            assert content["schema"] == "2.0"
            return httpx.Response(200, json={"code": 0, "data": {"message_id": "om_x"}})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = FeishuClient("cli", "sec", http=httpx.Client(transport=transport))
    token = client.get_tenant_access_token()
    assert token == "t-123"
    client.send_interactive("oc_1", {"schema": "2.0", "header": {}, "body": {}})
    assert any("messages" in u for _, u in calls)
```

- [ ] **Step 2: Run — expect fail**

- [ ] **Step 3: Implement `feishu.py`**

Token URL: `POST https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal`  
JSON: `{"app_id", "app_secret"}`。可简单缓存 token 至内存（过期前 60s 刷新即可，本期可每次取新 token 以简化）。

- [ ] **Step 4: Run — expect pass**

- [ ] **Step 5: Commit**

```bash
git add app/news_digest/feishu.py tests/news_digest/test_feishu.py
git commit -m "feat(news_digest): add Feishu interactive message client"
```

---

### Task 5: 采集器（fixture 驱动 + 真实解析）

**Files:**
- Create: `app/news_digest/collectors/__init__.py`
- Create: `app/news_digest/collectors/base.py`
- Create: `app/news_digest/collectors/zhiding.py`
- Create: `app/news_digest/collectors/zaker.py`
- Create: `app/news_digest/collectors/jiqizhixin.py`
- Create: `app/news_digest/collectors/qbitai.py`
- Create: `app/news_digest/collectors/gg_robot.py`
- Create: `tests/news_digest/test_collectors.py`
- Create: `tests/news_digest/fixtures/zhiding_list.html`（精简 HTML，含 2～3 个文章链接）
- Create: `tests/news_digest/fixtures/zaker_list.html`

**Interfaces:**
- Produces:
  - `class Collector(Protocol):`
    - `source_id: str`
    - `fetch(self, *, http: httpx.Client, lookback_hours: int) -> list[Article]`
  - `get_collector(source_id: str) -> Collector`
  - `collect_all(source_ids: list[str], *, http: httpx.Client, lookback_hours: int) -> list[Article]`  
    单源异常：`logging.exception` 后返回该源空列表，不抛到外层

**锁定入口 URL（实现时若 404，在同文件改常量并在 commit message 注明）：**
- 至顶网：`https://www.zhiding.cn/files/klist-0-357853-1.htm`（物理 AI 列表）
- ZAKER：优先抓取含「物理AI」聚合的列表/频道页；若结构不稳定，用站点内搜索结果页并解析文章链（实现时用一次真实 GET 确认选择器，单测仍用 fixture）
- 机器之心：具身/机器人标签或栏目列表页（实现时锁定一个稳定 list URL）
- 量子位：机器人/具身相关列表页
- 高工机器人：`https://www.gg-robot.com/` 新闻列表或频道页

解析策略：BeautifulSoup；提取 `a[href]` 中指向文章的链接 + 标题文本；`published_at` 能解析则填，否则 `None`。

- [ ] **Step 1: Write fixture HTML + failing parse tests**

```python
from pathlib import Path
import httpx
from app.news_digest.collectors.zhiding import ZhidingPhysicalAICollector

FIX = Path(__file__).parent / "fixtures" / "zhiding_list.html"

def test_zhiding_parses_fixture():
    html = FIX.read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    c = ZhidingPhysicalAICollector()
    items = c.fetch(http=httpx.Client(transport=httpx.MockTransport(handler)), lookback_hours=36)
    assert len(items) >= 2
    assert all(i.source_id == "zhiding_physical_ai" for i in items)
    assert items[0].title and items[0].url.startswith("http")
```

对 zaker 写同类测试。其余三个 collector 至少各有一个「空/最小 HTML 不崩」测试或共享基类解析测试。

- [ ] **Step 2: Add deps**

`requirements.txt` 增加：
```
apscheduler>=3.10.4
beautifulsoup4>=4.12.3
lxml>=5.3.0
```
（apscheduler 本任务可先加，Task 8 使用）

另加 `requirements-dev.txt`（若不存在则创建）含 `pytest>=8.0`，或在 README 说明 `pip install pytest`。

- [ ] **Step 3: Implement collectors + registry**

- [ ] **Step 4: Run — expect pass**

Run: `pytest tests/news_digest/test_collectors.py -v`

- [ ] **Step 5: Commit**

```bash
git add app/news_digest/collectors/ tests/news_digest/test_collectors.py \
  tests/news_digest/fixtures/ requirements.txt
git commit -m "feat(news_digest): add Chinese source collectors"
```

---

### Task 6: LLM「今日看点」

**Files:**
- Create: `app/news_digest/llm.py`
- Modify: `app/news_digest/pipeline.py`（增加 `build_insight`）
- Create: `tests/news_digest/test_llm_insight.py`

**Interfaces:**
- Produces:
  - `generate_insight(items: list[Article], *, base_url: str, api_key: str, model: str, http: httpx.Client | None = None, timeout: float = 60.0) -> str`
  - `build_insight(...)`：调用上面函数；任意异常 → 返回 `None`（降级）

Prompt 约束：中文，60～120 字，概括精选条目的市场/技术看点，不编造条目中未出现的公司与数字。

请求：`POST {base_url}/chat/completions`，headers `Authorization: Bearer {api_key}`，body OpenAI 兼容。

- [ ] **Step 1: Write failing test**

```python
import json
import httpx
from app.news_digest.models import Article
from app.news_digest.llm import generate_insight

def test_generate_insight_parses_content():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "融资与场景签约密集，自动驾驶仍是清晰门票。"}}]
        })
    text = generate_insight(
        [Article(title="t", url="https://e.com/1", source_id="s", source_name="s")],
        base_url="https://api.example/v1",
        api_key="k",
        model="m",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert "自动驾驶" in text
```

- [ ] **Step 2: Implement + wire `build_insight` 降级**

```python
def build_insight(items, *, base_url, api_key, model, http=None) -> str | None:
    try:
        return generate_insight(items, base_url=base_url, api_key=api_key, model=model, http=http)
    except Exception:
        logging.exception("insight generation failed")
        return None
```

- [ ] **Step 3: Run — expect pass**

- [ ] **Step 4: Commit**

```bash
git add app/news_digest/llm.py app/news_digest/pipeline.py tests/news_digest/test_llm_insight.py
git commit -m "feat(news_digest): generate今日看点 via system LLM"
```

---

### Task 7: Runner + CLI

**Files:**
- Create: `app/news_digest/runner.py`
- Create: `app/news_digest/__main__.py`
- Create: `tests/news_digest/test_runner.py`
- Modify: `.env.example`

**Interfaces:**
- Produces:
  - `run_digest(*, settings: NewsDigestSettings, dry_run: bool = False, force: bool = False, now: datetime | None = None, http: httpx.Client | None = None) -> DigestPayload | None`
  - 流程：collect_all → filter → dedupe → select → build_insight → DigestPayload → build_blue_header_card → 若非 dry_run 则 send_to_targets
  - `slot_label`：若 `now` 本地小时 `< 15` 则为「早间看点」，否则「晚间看点」
  - 空 items：若 `skip_if_empty and not force` → 返回 `None` 且不发送；若 force 仍无 items → 抛 `RuntimeError` 或返回 None 并以退出码 2（CLI）

CLI：
```bash
python -m app.news_digest [--dry-run] [--force] [--config PATH]
```

- [ ] **Step 1: Write failing runner test（全 mock）**

用假 collector 注入：可让 `runner` 接受可选 `collect_fn` 参数以便测试（仅测试用默认 `collect_all`）。

```python
def test_runner_dry_run_builds_payload(monkeypatch):
    # monkeypatch collect_all / build_insight / FeishuClient.send_to_targets
    ...
    payload = run_digest(settings=..., dry_run=True)
    assert payload is not None
    assert payload.items
```

断言 dry_run 时 **不** 调用 send。

- [ ] **Step 2: Implement runner + `__main__`**

`__main__.py`：`argparse`；`sys.exit(0/1/2)`。

- [ ] **Step 3: Update `.env.example`**

```
# Physical AI news digest（定时简报，与用户 OAuth LLM 无关）
NEWS_DIGEST_ENABLED=false
FEISHU_APP_ID=
FEISHU_APP_SECRET=
FEISHU_CHAT_OUTSOURCE=
NEWS_DIGEST_LLM_BASE_URL=
NEWS_DIGEST_LLM_API_KEY=
NEWS_DIGEST_LLM_MODEL=
```

- [ ] **Step 4: Run tests**

Run: `pytest tests/news_digest/test_runner.py tests/news_digest/ -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/news_digest/runner.py app/news_digest/__main__.py \
  tests/news_digest/test_runner.py .env.example
git commit -m "feat(news_digest): add run orchestration and CLI"
```

---

### Task 8: 调度器 + FastAPI lifespan

**Files:**
- Create: `app/news_digest/scheduler.py`
- Modify: `app/main.py`
- Create: `tests/news_digest/test_scheduler.py`

**Interfaces:**
- Produces:
  - `start_scheduler(settings: NewsDigestSettings) -> BackgroundScheduler | None`  
    `enabled` 为 false → 返回 `None`  
    否则按 `weekdays` + `times` 注册 cron（APScheduler `CronTrigger`，`timezone=settings.timezone`）  
    job 调用 `run_digest(settings=settings)`
  - `stop_scheduler(scheduler) -> None`
  - 进程内 `threading.Lock`：job 重入直接跳过并打日志
  - 可选：在 `Path(".news_digest_state")` 或 `app/news_digest/.send_state.json` 写入 `{ "2026-08-26T09:00": true }` 防短时重复（实现最小文件锁即可）

`app/main.py`：

```python
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    sched = None
    try:
        from app.news_digest.config import load_settings
        from app.news_digest.scheduler import start_scheduler, stop_scheduler
        try:
            settings = load_settings()
        except FileNotFoundError:
            settings = None
        if settings and settings.enabled:
            sched = start_scheduler(settings)
        yield
    finally:
        if sched is not None:
            stop_scheduler(sched)

def create_app(...):
    app = FastAPI(title="AI Skill Platform", lifespan=lifespan)
    ...
```

若本地无 `config/news_digest.yaml`，**不**启动调度、不崩溃。

- [ ] **Step 1: Write test that disabled settings yield no jobs**

```python
def test_start_scheduler_disabled_returns_none():
    settings = ...  # enabled=False
    assert start_scheduler(settings) is None
```

可用真实 `BackgroundScheduler` 启动后立刻 shutdown，断言 job 数量（enabled=True 时 jobs == len(times) 或 weekdays×times 的实现一致——推荐：**每个 time 一个 cron job**，`day_of_week` 设为配置的 weekdays）。

APScheduler 的 `day_of_week`：`mon-fri` 或 `0-4`（注意 APScheduler 默认周一=0 或与 cron 变体；**在实现里写清并与 YAML Monday=1 做映射**）。

映射建议：YAML `1=Mon…7=Sun` → APScheduler cron `day_of_week` 使用 `mon,tue,wed,thu,fri` 字符串列表。

- [ ] **Step 2: Implement scheduler + lifespan**

- [ ] **Step 3: Run full news_digest tests**

Run: `pytest tests/news_digest/ -v`  
Expected: all PASS

- [ ] **Step 4: Commit**

```bash
git add app/news_digest/scheduler.py app/main.py tests/news_digest/test_scheduler.py
git commit -m "feat(news_digest): schedule weekday digests on app lifespan"
```

---

### Task 9: 本地联调文档与端到端 dry-run 说明

**Files:**
- Modify: `README.md`（增加简短「物理 AI 资讯推送」小节）
- Create: `config/news_digest.yaml` **不要提交**（仅本地；从 example 复制的操作写在 README）

**Steps:**

- [ ] **Step 1: README 增加操作说明**

内容要点：
1. `cp config/news_digest.example.yaml config/news_digest.yaml`
2. 填 `.env` 中飞书与 `NEWS_DIGEST_LLM_*`
3. `python -m app.news_digest --dry-run`
4. 去掉 `--dry-run` 试推；`NEWS_DIGEST_ENABLED=true` 后启动 uvicorn 等待时段

- [ ] **Step 2: 本地执行 dry-run（人工）**

Run: `python -m app.news_digest --dry-run`  
Expected: 打印卡片 JSON 或「skipped empty」；不发群。

- [ ] **Step 3: Commit 仅文档**

```bash
git add README.md
git commit -m "docs: explain Physical AI news digest setup"
```

---

## Spec coverage checklist

| Spec 项 | Task |
|---------|------|
| 独立模块 + 进程内调度 | 8 |
| YAML + `.env` 配置 / enabled 覆盖 | 1 |
| 多 target chat_id | 1, 4, 7 |
| 中文多源采集 | 5 |
| 去重/lookback/精选 5～8 | 2, 7 |
| LLM 今日看点 + 失败降级 | 6, 7 |
| 蓝头卡片 | 3 |
| skip_if_empty / CLI dry-run/force | 7 |
| 与 skill 零耦合 | 全局 + 8 |
| 密钥不入库 | 1, 7, 9 |
| 工作日 09:00/18:00 | 1 example + 8 |

## Placeholder / consistency self-check

- 无 TBD；入口 URL 已给出默认并允许实现时因 404 调整常量。
- `Article` / `DigestPayload` / `load_settings` / `run_digest` / `build_blue_header_card` / `FeishuClient` 命名在各 Task 一致。
- YAML weekday `1=Mon` 与 APScheduler 映射在 Task 8 明确要求。
