from datetime import datetime, timedelta, timezone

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
        Article(
            title="unk",
            url="https://ex.com/u",
            source_id="s",
            source_name="s",
            published_at=None,
        ),
    ]
    out = filter_by_lookback(items, now=now, lookback_hours=36)
    assert any(x.title == "new" for x in out)
    assert any(x.title == "unk" for x in out)
    assert not any(x.title == "old" for x in out)


def test_select_max_items():
    items = [_a(f"t{i}", f"https://ex.com/{i}", hours_ago=i) for i in range(10)]
    out = select_articles(items, max_items=3)
    assert len(out) == 3
