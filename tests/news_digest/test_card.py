from datetime import datetime, timezone

from app.news_digest.card import build_blue_header_card
from app.news_digest.models import Article, DigestPayload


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
