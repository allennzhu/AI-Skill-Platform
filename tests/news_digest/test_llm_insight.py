import httpx

from app.news_digest.llm import generate_insight
from app.news_digest.models import Article


def test_generate_insight_parses_content():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "融资与场景签约密集，自动驾驶仍是清晰门票。"
                        }
                    }
                ]
            },
        )

    text = generate_insight(
        [Article(title="t", url="https://e.com/1", source_id="s", source_name="s")],
        base_url="https://api.example/v1",
        api_key="k",
        model="m",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert "自动驾驶" in text
