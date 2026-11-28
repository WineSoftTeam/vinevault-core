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
