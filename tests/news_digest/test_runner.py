from datetime import datetime, timezone
from pathlib import Path

from app.news_digest.config import load_settings
from app.news_digest.models import Article
from app.news_digest.runner import run_digest

FIXTURE = Path(__file__).parent / "fixtures" / "minimal.yaml"

_ENV = {
    "FEISHU_APP_ID": "cli_x",
    "FEISHU_APP_SECRET": "sec",
    "FEISHU_CHAT_OUTSOURCE": "oc_abc",
    "NEWS_DIGEST_LLM_BASE_URL": "https://api.example/v1",
    "NEWS_DIGEST_LLM_API_KEY": "k",
    "NEWS_DIGEST_LLM_MODEL": "m",
}


def test_runner_dry_run_builds_payload(monkeypatch):
    settings = load_settings(FIXTURE, env=_ENV)
    sent = []

    def fake_collect(source_ids, *, http, lookback_hours):
        del source_ids, http, lookback_hours
        return [
            Article(
                title="物理AI观察",
                url="https://example.com/a",
                source_id="zhiding_physical_ai",
                source_name="至顶网·物理AI",
                snippet="摘要",
            )
        ]

    def fake_insight(items, *, base_url, api_key, model, http=None):
        del items, base_url, api_key, model, http
        return "今日看点测试。"

    def fake_send(self, chat_ids, targets, card):
        sent.append((chat_ids, targets, card))
        return list(targets)

    monkeypatch.setattr("app.news_digest.runner.build_insight", fake_insight)
    monkeypatch.setattr("app.news_digest.feishu.FeishuClient.send_to_targets", fake_send)

    payload = run_digest(
        settings=settings,
        dry_run=True,
        now=datetime(2026, 8, 26, 1, 0, tzinfo=timezone.utc),
        collect_fn=fake_collect,
    )
    assert payload is not None
    assert payload.items
    assert payload.insight == "今日看点测试。"
    assert sent == []
