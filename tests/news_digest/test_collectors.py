from pathlib import Path

import httpx

from app.news_digest.collectors.gg_robot import GgRobotCollector
from app.news_digest.collectors.zaker import ZakerPhysicalAICollector
from app.news_digest.collectors.zhiding import ZhidingPhysicalAICollector

FIX = Path(__file__).parent / "fixtures"


def test_zhiding_parses_fixture():
    html = (FIX / "zhiding_list.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    c = ZhidingPhysicalAICollector()
    items = c.fetch(
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        lookback_hours=36,
    )
    assert len(items) >= 2
    assert all(i.source_id == "zhiding_physical_ai" for i in items)
    assert items[0].title and items[0].url.startswith("http")


def test_zaker_parses_fixture_and_filters():
    html = (FIX / "zaker_list.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    c = ZakerPhysicalAICollector()
    items = c.fetch(
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        lookback_hours=36,
    )
    assert len(items) == 2
    assert all("娱乐" not in i.title for i in items)


def test_gg_robot_parses_minimal_html():
    html = (FIX / "gg_robot_list.html").read_text(encoding="utf-8")
    items = GgRobotCollector().parse_html(html)
    assert len(items) >= 1
    assert items[0].source_id == "gg_robot"
