import json

import httpx

from app.news_digest.feishu import FeishuClient


def test_get_token_and_send():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if request.url.path.endswith("/auth/v3/tenant_access_token/internal"):
            return httpx.Response(
                200,
                json={"code": 0, "tenant_access_token": "t-123", "expire": 7200},
            )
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
