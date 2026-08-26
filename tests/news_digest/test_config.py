from pathlib import Path

from app.news_digest.config import load_settings

FIXTURE = Path(__file__).parent / "fixtures" / "minimal.yaml"

_BASE_ENV = {
    "FEISHU_APP_ID": "cli_x",
    "FEISHU_APP_SECRET": "sec",
    "FEISHU_CHAT_OUTSOURCE": "oc_abc",
    "NEWS_DIGEST_LLM_BASE_URL": "https://api.example/v1",
    "NEWS_DIGEST_LLM_API_KEY": "k",
    "NEWS_DIGEST_LLM_MODEL": "m",
}


def test_load_settings_maps_chat_env():
    s = load_settings(FIXTURE, env=_BASE_ENV)
    assert s.enabled is True
    assert s.schedule.times == ["09:00", "18:00"]
    assert s.chat_ids["outsource"] == "oc_abc"
    assert s.digest.card_style == "blue_header"


def test_env_enabled_overrides_yaml():
    s = load_settings(
        FIXTURE,
        env={**_BASE_ENV, "NEWS_DIGEST_ENABLED": "false"},
    )
    assert s.enabled is False
