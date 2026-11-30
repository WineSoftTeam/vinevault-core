"""Health exercises its real controller, with a deterministic DB dependency."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import app.main as main_module


@pytest.mark.asyncio
@pytest.mark.parametrize("failure,status", [(None, 200), (ConnectionError("secret-db-host/password"), 503),
                                            (TimeoutError("secret-db-host/password"), 503)])
async def test_health_dependency_results_are_controlled(client, monkeypatch, failure, status):
    execute = AsyncMock(side_effect=failure)
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=SimpleNamespace(execute=execute))
    context.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(main_module, "AsyncSessionLocal", lambda: context)
    response = await client.get("/health")
    assert response.status_code == status
    assert response.json()["status"] == ("ok" if status == 200 else "degraded")
    assert response.json()["checks"]["database"] == ("ok" if status == 200 else "error")
    execute.assert_awaited_once()
    assert str(execute.call_args.args[0]) == "SELECT 1"
    assert "secret-db-host" not in response.text


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,key,status,mode", [
    (True, "", "not_configured", "contingency"),
    (True, "  ", "not_configured", "contingency"),
    (True, "synthetic-provider-key", "configured", "enabled"),
    (False, "synthetic-provider-key", "disabled", "contingency"),
])
async def test_health_reports_production_revision_and_optional_gemini(client, monkeypatch, enabled, key, status, mode):
    from app.core.config import settings
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=SimpleNamespace(execute=AsyncMock()))
    context.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(main_module, "AsyncSessionLocal", lambda: context)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RENDER_GIT_COMMIT", "a" * 40)
    monkeypatch.setattr(settings, "GEMINI_ENABLED", enabled)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", key)
    response = await client.get("/health")
    assert response.status_code == 200  # AI is optional and never queried by health.
    body = response.json()
    assert body["environment"] == "production"
    assert body["revision"] == "a" * 40
    assert body["checks"]["ai"]["gemini"] == {
        "enabled": enabled, "status": status, "mode": mode, "provider_checked": False,
    }
    assert "synthetic-provider-key" not in response.text
