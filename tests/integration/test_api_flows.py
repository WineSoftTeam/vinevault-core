import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.device.infrastructure.database.models.alert_incident_orm import AlertIncidentORM
from app.wine_cellar.infrastructure.database.models.wine_inventory_item_orm import WineInventoryItemORM


pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def create_item(client, owner, **values):
    response = await client.post(f"/api/v1/wine-cellars/{owner.cellar['id']}/inventory", headers=owner.headers,
                                 json={"name": "Reserva", "quantity": 5, "purchase_price": "12.50", **values})
    assert response.status_code == 201, response.text
    return response.json()


async def test_inventory_lifecycle_stock_exit_and_tenant_isolation(client, owner, account, database):
    assert (await client.get("/health")).status_code == 200
    other = await account("outsider")
    path = f"/api/v1/wine-cellars/{owner.cellar['id']}/inventory"
    assert (await client.get(path)).status_code == 401
    assert (await client.get(path, headers=other.headers)).status_code == 403
    item = await create_item(client, owner)
    response = await client.get(path, headers=owner.headers)
    assert response.status_code == 200
    assert item["id"] in [value["id"] for value in response.json()]
    item_path = f"{path}/{item['id']}"
    response = await client.patch(item_path, headers=owner.headers, json={"name": "Reserva editada"})
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Reserva editada"
    movement = await client.post(item_path + "/movements", headers=owner.headers,
                                 json={"quantity": 2, "reason": "uncorking"})
    assert movement.status_code == 201, movement.text
    assert movement.json()["stock_after"] == 3
    rejected = await client.post(item_path + "/movements", headers=owner.headers,
                                 json={"quantity": 4, "reason": "uncorking"})
    assert rejected.status_code == 409  # Established conflict contract, not validation 422.
    invalid = await client.post(item_path + "/movements", headers=owner.headers,
                                json={"quantity": 0, "reason": "uncorking"})
    assert invalid.status_code == 422
    history = await client.get(item_path + "/movements", headers=owner.headers)
    assert len(history.json()) == 1
    async with database.sessions() as session:
        assert (await session.get(WineInventoryItemORM, UUID(item["id"]))).quantity == 3
    assert (await client.delete(item_path, headers=other.headers)).status_code == 403
    assert (await client.delete(item_path, headers=owner.headers)).status_code == 204
    assert (await client.get(path, headers=owner.headers)).json() == []


async def test_sensor_threshold_incident_history_and_recovery(client, owner, sensor, database):
    thresholds = {"temperature_min": 12, "temperature_max": 18, "humidity_min": 60, "humidity_max": 80}
    path = f"/api/v1/devices/{sensor.id}/thresholds"
    response = await client.put(path, headers=owner.headers, json={"thresholds": [
        {"metric": key, "value": value, "enabled": True} for key, value in thresholds.items()
    ]})
    assert response.status_code == 200, response.text
    response = await client.get(path, headers=owner.headers)
    assert response.status_code == 200
    assert {value["metric"]: Decimal(str(value["value"])) for value in response.json()} == thresholds
    now = datetime.now(timezone.utc)
    telemetry = "/api/v1/edges/devices/telemetry"

    async def reading(temperature, stamp):
        response = await client.post(telemetry, headers=sensor.headers, json={"device_id": str(sensor.id),
            "occurred_at": stamp.isoformat(), "payload": {"temperature": temperature, "humidity": 70}})
        assert response.status_code == 201, response.text
        return response

    assert (await client.post(telemetry, json={"device_id": str(sensor.id), "payload": {}})).status_code == 401
    await reading(14, now - timedelta(minutes=3))
    async with database.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(AlertIncidentORM)) == 0
    await reading(25, now - timedelta(minutes=2))
    stable = await reading(25, now - timedelta(minutes=1))
    assert stable.json()["history_saved"] is False
    params = {"space_id": owner.space["id"], "cellar_id": owner.cellar["id"], "period": "24h"}
    response = await client.get("/api/v1/analytics/environment/history", headers=owner.headers, params=params)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["summary"]["total_points"] == 2
    assert report["summary"]["active_incidents_count"] == 1
    assert report["sensors"][0]["temperature"] == 25
    assert datetime.fromisoformat(report["sensors"][0]["last_reading_at"].replace("Z", "+00:00")) == now - timedelta(minutes=1)
    assert report["summary"]["is_stale"] is False
    await reading(14, datetime.now(timezone.utc))
    report = (await client.get("/api/v1/analytics/environment/history", headers=owner.headers, params=params)).json()
    assert report["summary"]["active_incidents_count"] == 0
    assert report["summary"]["total_incidents"] == 1
    params.update(start=(now - timedelta(seconds=30)).isoformat(), end=datetime.now(timezone.utc).isoformat())
    filtered = await client.get("/api/v1/analytics/environment/history", headers=owner.headers, params=params)
    assert filtered.status_code == 200
    assert len(filtered.json()["points"]) == 1


async def test_analytics_rotation_valuation_and_csv(client, owner, database, account):
    item = await create_item(client, owner)
    await create_item(client, owner, name="Sin precio", quantity=7, purchase_price=None)
    async with database.sessions() as session:
        stored = await session.get(WineInventoryItemORM, UUID(item["id"]))
        stored.created_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=45)
        await session.commit()
    params = {"space_id": owner.space["id"], "cellar_id": owner.cellar["id"]}
    response = await client.get("/api/v1/analytics/inventory", headers=owner.headers, params=params)
    assert response.status_code == 200, response.text
    summary = response.json()["inventory"]
    assert summary["total_references"] == 2
    assert summary["total_bottles"] == 12
    assert Decimal(summary["estimated_total_value"]) == Decimal("62.50")
    assert summary["bottles_without_price"] == 7
    assert summary["stagnant_total"] == 1
    assert summary["stagnant"][0]["id"] == item["id"]
    response = await client.get("/api/v1/analytics/export.csv", headers=owner.headers, params=params)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.DictReader(StringIO(response.text.lstrip("\ufeff"))))
    assert sum(int(row["quantity"]) for row in rows) == 12
    assert Decimal(next(row for row in rows if row["id"] == item["id"])["estimated_value"]) == Decimal("62.50")
    other = await account("reportoutsider")
    for path in ("inventory", "export.csv", "environment/history"):
        assert (await client.get(f"/api/v1/analytics/{path}", headers=other.headers, params=params)).status_code == 403
