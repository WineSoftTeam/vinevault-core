import json

import httpx
import pytest
import pytest_asyncio

from app.assistant.infrastructure.deepseek_client import DeepSeekAssistantClient
from app.core.config import settings
from app.dependencies import get_assistant_provider
from app.main import app


pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@pytest_asyncio.fixture
async def assistant_inventory(client, pro_owner):
    response = await client.post(f"/api/v1/wine-cellars/{pro_owner.cellar['id']}/inventory",
                                 headers=pro_owner.headers,
                                 json={"name": "Reserva", "quantity": 5, "purchase_price": "12.50"})
    assert response.status_code == 201, response.text


@pytest.fixture
def deepseek(monkeypatch):
    requests = []

    def install(handler):
        def tracked(request):
            requests.append(request)
            return handler(request)

        adapter = DeepSeekAssistantClient(transport=httpx.MockTransport(tracked))
        monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "fake-provider-secret")
        monkeypatch.setitem(app.dependency_overrides, get_assistant_provider, lambda: adapter)

    return install, requests


@pytest.mark.parametrize("mode", ["CHAT", "SOMMELIER_ANALYSIS"])
async def test_real_adapter_receives_structured_context(client, pro_owner, assistant_inventory, deepseek, mode):
    install, requests = deepseek
    install(lambda request: httpx.Response(200, json={"choices": [
        {"finish_reason": "stop", "message": {"content": "Hay 5 botellas; faltan lecturas recientes."}}
    ]}))
    response = await client.post("/api/v1/assistant/chat", headers=pro_owner.headers, json={
        "space_id": pro_owner.space["id"], "mode": mode, "message": "Resume mi inventario"})
    assert response.status_code == 200, response.text
    assert response.json()["reply"] == "Hay 5 botellas; faltan lecturas recientes."
    assert len(requests) == 1
    payload = json.loads(requests[0].content)
    context = json.loads(payload["messages"][-1]["content"])["inventory_context"]["analytics"]
    assert context["inventory"]["total_bottles"] == 5
    assert context["inventory"]["total_references"] == 1
    assert context["inventory"]["estimated_total_value"] == "62.50"
    assert context["environment"]["summary"]["is_stale"] is True
    assert "prohibido" in payload["messages"][0]["content"]
    assert "tools" not in payload


@pytest.mark.parametrize("failure,status,code", [
    ("timeout", 504, "timeout"), ("network", 503, "unavailable"),
    ("malformed", 502, "invalid_response"), ("incomplete", 502, "invalid_response"),
    ("quota", 429, "quota_exceeded"), ("upstream", 503, "unavailable"),
])
async def test_provider_failures_are_controlled_without_retries(client, pro_owner, assistant_inventory, deepseek, failure, status, code, caplog):
    install, requests = deepseek

    def handler(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("fake-provider-secret", request=request)
        if failure == "network":
            raise httpx.ConnectError("fake-provider-secret", request=request)
        if failure == "malformed":
            return httpx.Response(200, text="not JSON fake-provider-secret")
        if failure == "incomplete":
            return httpx.Response(200, json={"choices": []})
        return httpx.Response(429 if failure == "quota" else 500, text="fake-provider-secret")

    install(handler)
    response = await client.post("/api/v1/assistant/chat", headers=pro_owner.headers, json={
        "space_id": pro_owner.space["id"], "mode": "CHAT", "message": "Resume mi inventario"})
    assert response.status_code == status, response.text
    assert response.json()["detail"]["code"] == code
    assert "fake-provider-secret" not in response.text
    assert "fake-provider-secret" not in caplog.text
    events = [record for record in caplog.records if getattr(record, "event", "") == "deepseek.assistant.failed"]
    assert len(events) == 1
    assert events[0].request_id == response.headers["x-request-id"]
    assert len(requests) == 1
    if status == 429:
        assert response.headers["retry-after"] == "30"


async def test_free_and_unauthenticated_requests_never_call_provider(client, owner, deepseek):
    install, requests = deepseek
    install(lambda request: pytest.fail("Provider must not be called"))
    body = {"space_id": owner.space["id"], "mode": "CHAT", "message": "Analiza"}
    assert (await client.post("/api/v1/assistant/chat", json=body)).status_code == 401
    assert (await client.post("/api/v1/assistant/chat", headers=owner.headers, json=body)).status_code == 403
    assert requests == []


async def test_empty_inventory_uses_local_answer_without_provider(client, pro_owner, deepseek):
    install, requests = deepseek
    install(lambda request: pytest.fail("Empty inventory must not call provider"))
    response = await client.post("/api/v1/assistant/chat", headers=pro_owner.headers, json={
        "space_id": pro_owner.space["id"], "mode": "CHAT", "message": "Analiza"})
    assert response.status_code == 200, response.text
    assert response.json()["context_summary"]["scope_totals"]["items"] == 0
    assert requests == []
