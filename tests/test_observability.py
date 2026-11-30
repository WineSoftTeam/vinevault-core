"""No live providers or database: exercise ASGI failure boundaries and log output."""
import asyncio
import json
import logging
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.observability import RequestCorrelationMiddleware, SafeJSONFormatter, request_id_context
from app.shared.exceptions import setup_exception_handlers


class SecretRequest(BaseModel):
    password: int


def failure_app():
    app = FastAPI()
    app.add_middleware(RequestCorrelationMiddleware)
    setup_exception_handlers(app)

    @app.get("/failure/{kind}")
    async def fail(kind: str):
        if kind == "database":
            raise OperationalError("SELECT private", {"password": "private-password"}, Exception("private-db-url"))
        if kind == "integrity":
            raise IntegrityError("SELECT private", {}, Exception("private-password"))
        raise RuntimeError("private-password Authorization: Bearer private-token")

    @app.post("/validate")
    async def validate(payload: SecretRequest):
        return {"ok": True}

    @app.get("/ok")
    async def ok():
        await asyncio.sleep(0)
        logging.getLogger("test.operation").info("safe.event")
        return {"ok": True}

    return app


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,status", [("unexpected", 500), ("database", 503), ("integrity", 409)])
async def test_global_failures_are_safe_and_correlated(kind, status, caplog):
    correlation = str(uuid4())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=failure_app(), raise_app_exceptions=False),
                                 base_url="http://test") as client:
        response = await client.get(f"/failure/{kind}?password=private-query", headers={"X-Request-ID": correlation})
    assert response.status_code == status
    assert response.headers["x-request-id"] == correlation
    assert "private" not in response.text
    records = [record for record in caplog.records if getattr(record, "event", "").startswith(("internal.", "database."))]
    assert len(records) == 1
    data = json.loads(SafeJSONFormatter().format(records[0]))
    # Generic error handlers run outside middleware after its context is reset.
    if status != 409:
        assert data["request_id"] == correlation
    assert "private" not in json.dumps(data)
    assert request_id_context.get() is None


@pytest.mark.asyncio
async def test_validation_does_not_echo_input_or_context(caplog):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=failure_app()), base_url="http://test") as client:
        response = await client.post("/validate", json={"password": "private-password"},
                                     headers={"X-Request-ID": "Bearer private-token"})
    assert response.status_code == 422
    UUID(response.headers["x-request-id"])
    assert "private" not in response.text
    assert "input" not in response.text
    assert "ctx" not in response.text
    assert "private" not in caplog.text


@pytest.mark.asyncio
async def test_parallel_requests_keep_distinct_correlations(caplog):
    caplog.set_level(logging.INFO)
    ids = [str(uuid4()), str(uuid4())]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=failure_app()), base_url="http://test") as client:
        responses = await asyncio.gather(*[client.get("/ok", headers={"X-Request-ID": value}) for value in ids])
    assert [response.headers["x-request-id"] for response in responses] == ids
    events = [record for record in caplog.records if getattr(record, "event", None) == "http.request.completed"]
    assert len(events) == 2
    # Inspect captured records after context teardown, just like a queue-based log sink.
    assert {json.loads(SafeJSONFormatter().format(record))["request_id"] for record in events} == set(ids)


def test_formatter_redacts_legacy_secrets_and_omits_exception_trace(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "configured-secret")
    record = logging.LogRecord("test", logging.ERROR, __file__, 1,
        'password="private-password" Bearer private-token api_key=private-key configured-secret '
        'https://api.example.com/?token=private-query', (), None)
    data = json.loads(SafeJSONFormatter().format(record))
    assert "private" not in json.dumps(data)
    assert "configured-secret" not in json.dumps(data)
    assert data["timestamp"]
    try:
        raise RuntimeError("unknown-unlabelled-secret")
    except RuntimeError:
        import sys
        record.exc_info = sys.exc_info()
    serialized = SafeJSONFormatter().format(record)
    assert "unknown-unlabelled-secret" not in serialized
    assert "Traceback" not in serialized
    assert json.loads(serialized)["error_type"] == "RuntimeError"
