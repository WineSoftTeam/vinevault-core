"""Deterministic sampling and tenant SQL analytics; also runnable with pytest."""
import asyncio
import csv
import json
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

from sqlalchemy import func, select, text

from app.dependencies import get_assistant_provider, get_current_edge_device
from app.main import app
from app.device.domain.models import EdgeDevice
from app.device.domain.models.value_objects import ApiKey
from app.device.infrastructure.database.models.device_orm import DeviceORM
from app.device.infrastructure.database.models.device_assignment_orm import DeviceAssignmentORM
from app.device.infrastructure.database.models.alert_incident_orm import AlertIncidentORM
from app.device.infrastructure.database.repositories.alert_incident_repository import AlertIncidentRepository
from app.telemetry.domain.environment_policy import bounds_status, configured_thresholds, history_reason, metric
from app.telemetry.infrastructure.database.models import DeviceTelemetryORM, EnvironmentStateORM
from app.wine_cellar.infrastructure.database.models.wine_cellar_orm import WineCellarORM
from app.wine_cellar.infrastructure.database.models.wine_inventory_item_orm import WineInventoryItemORM
from app.wine_cellar.infrastructure.database.models.stock_movement_orm import StockMovementORM
from test_personal_context import PostgresAPITestCase
from test_space_tenancy import upgrade_database


class EnvironmentalSamplingTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 28, 12)
        self.thresholds = {"min_temp": 12, "max_temp": 18, "min_humidity": 60, "max_humidity": 80}

    def reason(self, temperature=14, humidity=70, *, old_temperature=14, old_humidity=70, elapsed=None):
        previous = SimpleNamespace(occurred_at=self.now, payload={"temperature": old_temperature, "humidity": old_humidity},
                                   thresholds_snapshot=self.thresholds)
        return history_reason(temperature=metric(temperature), humidity=metric(humidity),
                              timestamp=self.now + (elapsed or timedelta(minutes=1)), thresholds=self.thresholds,
                              previous=previous)

    def test_stable_inside_and_stuck_outside_do_not_duplicate(self):
        self.assertIsNone(self.reason())
        self.assertIsNone(self.reason(40, old_temperature=40))
        self.assertIsNone(self.reason(14.49, 71.99))

    def test_exact_deadband_boundaries_are_inclusive(self):
        self.assertEqual(self.reason(14.5), "deadband")
        self.assertEqual(self.reason(13.5), "deadband")
        self.assertEqual(self.reason(humidity=72), "deadband")
        self.assertEqual(self.reason(humidity=68), "deadband")

    def test_small_threshold_crossings_are_always_stored(self):
        self.assertEqual(self.reason(18.01, old_temperature=17.99), "threshold_crossing")
        self.assertEqual(self.reason(18, old_temperature=18.01), "threshold_crossing")
        self.assertEqual(self.reason(humidity=59.99, old_humidity=60), "threshold_crossing")

    def test_heartbeat_is_strictly_after_six_hours(self):
        self.assertIsNone(self.reason(elapsed=timedelta(hours=6)))
        self.assertEqual(self.reason(elapsed=timedelta(hours=6, seconds=1)), "heartbeat")
        self.assertEqual(self.reason(40, old_temperature=40, elapsed=timedelta(hours=7)), "heartbeat")

    def test_late_replayed_missing_and_invalid_metrics(self):
        self.assertIsNone(self.reason(40, elapsed=timedelta(seconds=-1)))
        self.assertIsNone(self.reason(None, None))
        self.assertIsNone(self.reason(None, 70, old_temperature=40))
        for value in (True, "NaN", "Infinity", "invalid", 10**20):
            self.assertIsNone(metric(value))

    def test_disabled_threshold_and_configuration_change(self):
        values = configured_thresholds({"threshold.temperature_max": '{"value":"18","enabled":false}'})
        self.assertIsNone(values["max_temp"])
        previous = SimpleNamespace(occurred_at=self.now, payload={"temperature": 19, "humidity": 70},
                                   thresholds_snapshot={**self.thresholds, "max_temp": 20})
        self.assertEqual(history_reason(temperature=metric(19), humidity=metric(70),
            timestamp=self.now + timedelta(seconds=1), thresholds=self.thresholds, previous=previous), "threshold_crossing")

    def test_unknown_bounds_or_missing_metric_are_not_reported_as_safe(self):
        self.assertIsNone(bounds_status(14, 70, {}))
        self.assertIsNone(bounds_status(14, None, self.thresholds))
        self.assertTrue(bounds_status(40, None, self.thresholds))
        self.assertFalse(bounds_status(14, 70, self.thresholds))


class AnalyticsAPITests(PostgresAPITestCase):
    schema_mutation_tests = frozenset({"test_migration_preserves_legacy_points_without_inventing_thresholds"})
    async def asyncSetUp(self):
        await super().asyncSetUp()
        app.dependency_overrides[get_current_edge_device] = lambda: EdgeDevice(name="Analytics test", api_key=ApiKey.generate())
        self.space = await self.create_space()
        self.cellar = self.space["default_wine_cellar"]
        async with self.sessions() as session:
            device = DeviceORM(serial_number="SN-ANALYTICS", name="Test", factory_name="Test",
                               hardware_id="VINE-Z001", api_key="analytics-test-only", device_type="air-quality-v1")
            session.add(device)
            await session.flush()
            assignment = DeviceAssignmentORM(device_id=device.id, space_id=UUID(self.space["id"]), owner_user_id="1",
                configuration={f"threshold.{key}": json.dumps({"value": str(value), "enabled": True}) for key, value in
                               {"temperature_min":12, "temperature_max":18, "humidity_min":60, "humidity_max":80}.items()})
            session.add(assignment)
            (await session.get(WineCellarORM, UUID(self.cellar["id"]))).device_id = device.id
            await session.commit()
            self.device_id, self.assignment_id = device.id, assignment.id

    async def asyncTearDown(self):
        app.dependency_overrides.pop(get_current_edge_device, None)
        app.dependency_overrides.pop(get_assistant_provider, None)
        await super().asyncTearDown()

    async def reading(self, temperature=14, humidity=70, stamp=None):
        response = await self.client.post("/api/v1/edges/devices/telemetry", json={
            "device_id": str(self.device_id), "occurred_at": (stamp or datetime.now(timezone.utc)).isoformat(),
            "payload": {"temperature": temperature, "humidity": humidity},
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response

    async def get(self, path="inventory", user_id=1, **params):
        response = await self.client.get(f"/api/v1/analytics/{path}", headers=self.headers(user_id),
                                         params={"space_id": self.space["id"], **params})
        return response

    async def test_stable_readings_update_current_without_growing_history(self):
        now = datetime.now(timezone.utc)
        await self.reading(stamp=now - timedelta(minutes=4))
        response = await self.reading(14.1, 70.2, now - timedelta(seconds=1))
        self.assertFalse(response.json()["history_saved"])
        async with self.sessions() as session:
            self.assertEqual(await session.scalar(select(func.count()).select_from(DeviceTelemetryORM)), 1)
            state = await session.get(EnvironmentStateORM, self.device_id)
            self.assertEqual(state.temperature, Decimal("14.1"))
            self.assertEqual(state.last_reading_at, (now - timedelta(seconds=1)).replace(tzinfo=None))
        response = await self.get("environment/history", cellar_id=self.cellar["id"])
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(len(data["points"]), 1)
        self.assertEqual(data["thresholds"]["max_temp"], 18)
        self.assertFalse(data["summary"]["is_stale"])
        self.assertEqual(data["sensors"][0]["temperature"], 14.1)
        self.assertEqual(data["sampling_mode"], "events_deadband_heartbeat")

    async def test_stuck_breach_crossing_deadband_and_incident_resolution(self):
        await self.reading(40)
        await self.reading(40)
        await self.reading(40.5)
        await self.reading(18)
        await self.reading(18, 72)
        response = await self.get("environment/history")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["summary"]["total_points"], 4)
        self.assertEqual(body["summary"]["total_incidents"], 1)
        self.assertEqual(body["summary"]["active_incidents_count"], 0)
        self.assertEqual([point["is_out_of_bounds"] for point in body["points"]], [True, True, False, False])

    async def test_heartbeat_and_old_events_do_not_replace_current_snapshot(self):
        old = datetime.now(timezone.utc) - timedelta(hours=7)
        await self.reading(40, stamp=old)
        await self.reading(40)
        await self.reading(10, stamp=old + timedelta(minutes=1))
        async with self.sessions() as session:
            rows = list(await session.scalars(select(DeviceTelemetryORM).order_by(DeviceTelemetryORM.occurred_at)))
            self.assertEqual([row.history_reason for row in rows], ["first_reading", "heartbeat"])
            self.assertEqual((await session.get(EnvironmentStateORM, self.device_id)).temperature, 40)

    async def test_concurrent_same_readings_produce_one_point_and_one_incident(self):
        await asyncio.gather(*[self.reading(40) for _ in range(4)])
        async with self.sessions() as session:
            self.assertEqual(await session.scalar(select(func.count()).select_from(DeviceTelemetryORM)), 1)
            self.assertEqual(await session.scalar(select(func.count()).select_from(AlertIncidentORM)), 1)

    async def test_failed_alert_rolls_back_reading_current_state_and_activity(self):
        with patch.object(AlertIncidentRepository, "save", AsyncMock(side_effect=RuntimeError("alert failure"))):
            with self.assertRaisesRegex(RuntimeError, "alert failure"):
                await self.reading(40)
        async with self.sessions() as session:
            self.assertEqual(await session.scalar(select(func.count()).select_from(DeviceTelemetryORM)), 0)
            self.assertIsNone(await session.get(EnvironmentStateORM, self.device_id))
            self.assertIsNone((await session.get(DeviceAssignmentORM, self.assignment_id)).last_seen_at)

    async def seed_inventory(self):
        async with self.sessions() as session:
            rows = [WineInventoryItemORM(wine_cellar_id=UUID(self.cellar["id"]), wine_name=name, quantity=quantity,
                        purchase_price=price, wine_type=kind, country=country, created_at=datetime.utcnow() - timedelta(days=45))
                    for name, quantity, price, kind, country in (
                        ("=FORMULA", 5, 10, "Red", "Peru"), ("Empty", 0, 20, "Red", "Peru"),
                        ("Unpriced", 7, None, "White", "Chile"))]
            session.add_all(rows)
            await session.commit()
            return [row.id for row in rows]

    async def test_inventory_counts_values_distribution_rotation_and_replenishment(self):
        ids = await self.seed_inventory()
        async with self.sessions() as session:
            session.add(StockMovementORM(inventory_item_id=ids[2], user_id=1, reason="uncorking", quantity=9,
                        stock_before=16, stock_after=7, created_at=datetime.utcnow() - timedelta(days=1)))
            await session.commit()
        response = await self.get()
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()["inventory"]
        self.assertEqual(data["total_references"], 3)
        self.assertEqual(data["total_bottles"], 12)
        self.assertEqual(Decimal(data["estimated_total_value"]), 50)
        self.assertEqual(data["bottles_without_price"], 7)
        self.assertEqual(data["references_without_price"], 1)
        self.assertTrue(data["valuation_is_partial"])
        self.assertEqual(data["stagnant_total"], 1)
        self.assertEqual(data["stagnant"][0]["days_since_registration_or_last_exit"], 45)
        self.assertEqual(data["replenishment_total"], 2)
        self.assertEqual({d["value"]: d["total_bottles"] for d in data["by_type"]}, {"Red":5, "White":7})
        self.assertIsNone(data["currency"])

    async def test_scope_auth_range_validation_and_csv_format(self):
        await self.seed_inventory()
        await self.reading()
        for path in ("inventory", "export.csv", "environment/history"):
            self.assertEqual((await self.get(path, user_id=2)).status_code, 403)
            self.assertEqual((await self.client.get(f"/api/v1/analytics/{path}", params={"space_id": self.space["id"]})).status_code, 401)
        other = await self.create_space("Other")
        self.assertEqual((await self.get(cellar_id=other["default_wine_cellar"]["id"])).status_code, 404)
        for params in ({"period":"2d"}, {"start":"2026-01-01T00:00:00Z"},
                       {"start":"2026-01-01T00:00:00", "end":"2026-01-02T00:00:00"}):
            self.assertEqual((await self.get("environment/history", **params)).status_code, 422)
        response = await self.get("export.csv")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("attachment", response.headers["content-disposition"])
        rows = list(csv.DictReader(StringIO(response.text.lstrip("\ufeff"))))
        self.assertEqual(len(rows), 3)
        row = next(row for row in rows if row["quantity"] == "5")
        self.assertEqual(row["name"], "'=FORMULA")
        self.assertEqual(Decimal(row["estimated_value"]), 50)
        self.assertEqual(Decimal(row["temperature"]), 14)
        self.assertEqual(row["environment_is_stale"], "False")

    async def test_assistant_receives_exact_analytics_environment_and_strict_prompt(self):
        await self.seed_inventory()
        await self.reading(40)
        await self.grant_pro(self.space)
        provider = SimpleNamespace(reply=AsyncMock(return_value="Contexto simulado."))
        app.dependency_overrides[get_assistant_provider] = lambda: provider
        response = await self.client.post("/api/v1/assistant/chat", headers=self.headers(), json={
            "space_id":self.space["id"], "mode":"SOMMELIER_ANALYSIS", "message":"Analiza mi cava"})
        self.assertEqual(response.status_code, 200, response.text)
        messages = provider.reply.call_args.args[0]
        context = json.loads(messages[-1]["content"])["inventory_context"]["analytics"]
        self.assertEqual(context["inventory"]["total_bottles"], 12)
        self.assertEqual(context["inventory"]["total_references"], 3)
        self.assertEqual(context["environment"]["summary"]["active_incidents_count"], 1)
        self.assertIn("prohibido", messages[0]["content"])
        self.assertIn("precios faltantes", messages[0]["content"])

    async def test_cellar_move_keeps_historical_scope_and_requires_a_new_current_reading(self):
        await self.reading(40)
        second = await self.create_cellar(self.space)
        moved = await self.client.put(f"/api/v1/devices/{self.device_id}/cellar", headers=self.headers(),
                                      json={"cellar_id":second["id"]})
        self.assertEqual(moved.status_code, 200, moved.text)
        old = (await self.get("environment/history", cellar_id=self.cellar["id"])).json()
        new = (await self.get("environment/history", cellar_id=second["id"])).json()
        self.assertEqual(old["summary"]["total_points"], 1)
        self.assertEqual(new["summary"]["total_points"], 0)
        self.assertTrue(new["summary"]["is_stale"])
        self.assertEqual(new["summary"]["active_incidents_count"], 1)
        self.assertEqual(old["summary"]["active_incidents_count"], 0)
        await self.reading(40)
        new = (await self.get("environment/history", cellar_id=second["id"])).json()
        self.assertEqual(new["summary"]["total_points"], 1)
        self.assertFalse(new["summary"]["is_stale"])

    async def test_reassignment_does_not_leak_previous_tenant_history_or_snapshot(self):
        await self.reading()
        other = await self.create_space("Foreign", user_id=2)
        async with self.sessions() as session:
            assignment = await session.get(DeviceAssignmentORM, self.assignment_id)
            assignment.space_id = UUID(other["id"])
            assignment.owner_user_id = "2"
            (await session.get(WineCellarORM, UUID(self.cellar["id"]))).device_id = None
            (await session.get(WineCellarORM, UUID(other["default_wine_cellar"]["id"]))).device_id = self.device_id
            await session.commit()
        legacy = await self.client.get(f"/api/v1/devices/{self.device_id}/telemetry", headers=self.headers(2))
        self.assertEqual(legacy.status_code, 200, legacy.text)
        self.assertEqual(legacy.json(), [])
        response = await self.client.get("/api/v1/analytics/environment/history", headers=self.headers(2),
                                         params={"space_id":other["id"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["points"], [])
        self.assertIsNone(response.json()["sensors"][0]["temperature"])

    async def test_csv_technical_limit_and_history_range(self):
        await self.seed_inventory()
        with patch("app.analytics.applications.analytics_service.MAX_EXPORT_ITEMS", 1):
            self.assertEqual((await self.get("export.csv")).status_code, 413)
        now = datetime.now(timezone.utc)
        await self.reading(stamp=now - timedelta(hours=2))
        response = await self.get("environment/history", start=(now - timedelta(hours=1)).isoformat(), end=now.isoformat())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["points"], [])
        self.assertIsNone(response.json()["summary"]["temperature"]["avg"])
        self.assertTrue(response.json()["summary"]["is_stale"])

    async def test_migration_preserves_legacy_points_without_inventing_thresholds(self):
        await self.reading(14.125)
        async with self.engine.begin() as connection:
            await connection.execute(text("DROP TABLE device_environment_states"))
            for column in ("cellar_id", "temperature", "humidity", "is_out_of_bounds", "thresholds_snapshot", "history_reason"):
                await connection.execute(text(f"ALTER TABLE device_telemetry DROP COLUMN {column}"))
            await connection.execute(text("ALTER TABLE alert_incidents DROP COLUMN cellar_id"))
            await connection.run_sync(upgrade_database)
            await connection.run_sync(upgrade_database)
            self.assertEqual(await connection.scalar(text("SELECT version_num FROM alembic_version")), "20261128_environment_analytics")
            row = (await connection.execute(text("SELECT temperature, humidity, is_out_of_bounds FROM device_telemetry"))).one()
            self.assertEqual(row.temperature, Decimal("14.125"))
            self.assertEqual(row.humidity, 70)
            self.assertIsNone(row.is_out_of_bounds)
