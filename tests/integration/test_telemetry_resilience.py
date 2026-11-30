from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import func, select

from app.device.infrastructure.database.models.alert_incident_orm import AlertIncidentORM
from app.telemetry.infrastructure.database.models import DeviceTelemetryORM, EnvironmentStateORM


pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@pytest.mark.parametrize("metric,value", [("temperature", "private-secret"), ("temperature", "NaN"),
    ("temperature", 151), ("temperature", -101), ("humidity", 101), ("humidity", -1), ("humidity", True)])
async def test_invalid_metrics_do_not_write_state_or_incidents(client, owner, sensor, database, caplog, metric, value):
    response = await client.post("/api/v1/edges/devices/telemetry", headers=sensor.headers,
        json={"device_id": str(sensor.id), "payload": {metric: value, "api_key": "private-secret"}})
    assert response.status_code == 422, response.text
    assert "private-secret" not in response.text
    assert "private-secret" not in caplog.text
    assert any(getattr(record, "reason", None) == "invalid_telemetry" for record in caplog.records)
    async with database.sessions() as session:
        assert await session.get(EnvironmentStateORM, sensor.id) is None
        for model in (DeviceTelemetryORM, AlertIncidentORM):
            assert await session.scalar(select(func.count()).select_from(model)) == 0


async def test_missing_and_stale_readings_return_explicit_unknown_state(client, owner, sensor, database):
    path = "/api/v1/analytics/environment/history"
    params = {"space_id": owner.space["id"], "cellar_id": owner.cellar["id"]}
    response = await client.get(path, headers=owner.headers, params=params)
    assert response.status_code == 200, response.text
    assert response.json()["summary"]["is_stale"] is True
    assert response.json()["summary"]["last_reading_at"] is None
    assert response.json()["sensors"][0]["temperature"] is None
    response = await client.post("/api/v1/edges/devices/telemetry", headers=sensor.headers, json={
        "device_id": str(sensor.id), "payload": {"temperature": 40, "humidity": 70},
        "occurred_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()})
    assert response.status_code == 201, response.text  # Valid physical reading, even if hot for wine.
    response = await client.get(path, headers=owner.headers, params=params)
    assert response.status_code == 200
    assert response.json()["summary"]["is_stale"] is True
    assert response.json()["sensors"][0]["temperature"] == 40


async def test_telemetry_database_failure_is_controlled(client, owner, sensor, database, monkeypatch, caplog):
    from sqlalchemy.exc import OperationalError
    from app.telemetry.infrastructure.database.repositories import TelemetryRepository

    async def fail(*args, **kwargs):
        raise OperationalError("SELECT sensitive", {"api_key": "private-secret"}, Exception("private-secret"))

    monkeypatch.setattr(TelemetryRepository, "record_environment", fail)
    response = await client.post("/api/v1/edges/devices/telemetry", headers=sensor.headers,
        json={"device_id": str(sensor.id), "payload": {"temperature": 14, "humidity": 70}})
    assert response.status_code == 503, response.text
    assert response.json()["detail"]["code"] == "database.unavailable"
    assert response.json()["detail"]["request_id"] == response.headers["x-request-id"]
    assert "private-secret" not in response.text
    assert "private-secret" not in caplog.text
    from app.device.infrastructure.database.models.device_assignment_orm import DeviceAssignmentORM

    async with database.sessions() as session:
        assignment = await session.scalar(select(DeviceAssignmentORM).where(DeviceAssignmentORM.device_id == sensor.id))
        assert assignment.last_seen_at is None
        assert await session.get(EnvironmentStateORM, sensor.id) is None


async def test_reading_query_database_failure_is_controlled(client, owner, monkeypatch, caplog):
    from sqlalchemy.exc import OperationalError
    from app.telemetry.infrastructure.database.environment_repository import EnvironmentRepository

    async def fail(*args, **kwargs):
        raise OperationalError("SELECT sensitive", {}, Exception("private-secret"))

    monkeypatch.setattr(EnvironmentRepository, "report", fail)
    response = await client.get("/api/v1/analytics/environment/history", headers=owner.headers,
                                 params={"space_id": owner.space["id"]})
    assert response.status_code == 503, response.text
    assert response.json()["detail"]["code"] == "database.unavailable"
    assert "private-secret" not in response.text
    assert "private-secret" not in caplog.text
