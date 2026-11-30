"""Real SQL/JWT/tenant checks; no lifespan, seeds, broker or internet."""
import os
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import Base, get_db
from app.main import app
import app.main as main_module
from app.wine_cellar.interfaces.rest.controllers import wine_cellar_controller


@pytest.fixture(autouse=True)
def block_live_http(monkeypatch):
    async def denied(*args, **kwargs):
        raise AssertionError("Live HTTP is forbidden: use ASGITransport or MockTransport")

    def denied_sync(*args, **kwargs):
        raise AssertionError("Live HTTP is forbidden: use MockTransport")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", denied)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", denied_sync)


@pytest_asyncio.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as value:
        yield value


@pytest_asyncio.fixture
async def database(monkeypatch, api_schema):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL for PostgreSQL integration flows")
    schema = api_schema.schema if api_schema else f"test_api_flow_{uuid4().hex}"
    admin = create_async_engine(url) if api_schema is None else None
    engine = api_schema.engine if api_schema else create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    previous = app.dependency_overrides.copy()
    created = False
    try:
        if admin is not None:
            async with admin.begin() as connection:
                await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            created = True
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

        async def isolated_db():
            async with sessions() as session:
                yield session

        app.dependency_overrides[get_db] = isolated_db
        monkeypatch.setattr(main_module, "AsyncSessionLocal", sessions)
        monkeypatch.setattr(wine_cellar_controller, "AsyncSessionLocal", sessions)
        yield SimpleNamespace(sessions=sessions, schema=schema)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
        await engine.dispose()
        if created and admin is not None:
            async with admin.begin() as connection:
                await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        if admin is not None:
            await admin.dispose()


@pytest_asyncio.fixture
async def account(database, client):
    async def create(label):
        email = f"{label}@example.com"
        response = await client.post("/api/v1/iam/register", json={
            "username": label, "email": email, "password": "TestPassword123", "full_name": label,
        })
        assert response.status_code == 201, response.text
        user = response.json()
        response = await client.post("/api/v1/iam/login", data={"username": email, "password": "TestPassword123"})
        assert response.status_code == 200, response.text
        headers = {"Authorization": "Bearer " + response.json()["access_token"]}
        response = await client.post("/api/v1/spaces", headers=headers, json={"name": label})
        assert response.status_code == 201, response.text
        space = response.json()
        return SimpleNamespace(user=user, headers=headers, space=space, cellar=space["default_wine_cellar"])

    return create


@pytest_asyncio.fixture
async def owner(account):
    return await account("flowowner")


@pytest_asyncio.fixture
async def sensor(database, owner):
    from app.device.infrastructure.database.models.device_orm import DeviceORM
    from app.device.infrastructure.database.models.device_assignment_orm import DeviceAssignmentORM
    from app.device.infrastructure.database.models.edge_device_orm import EdgeDeviceORM
    from app.wine_cellar.infrastructure.database.models.wine_cellar_orm import WineCellarORM

    async with database.sessions() as session:
        device = DeviceORM(serial_number="SN-FLOW", name="Flow sensor", factory_name="Flow sensor",
                           hardware_id="VINE-Z001", api_key="sensor-test-only", device_type="air-quality-v1")
        session.add(device)
        session.add(EdgeDeviceORM(name="Flow edge", api_key="edge-flow-test-only", active=True))
        await session.flush()
        session.add(DeviceAssignmentORM(device_id=device.id, space_id=UUID(owner.space["id"]),
                    owner_user_id=str(owner.user["id"]), configuration={}))
        (await session.get(WineCellarORM, UUID(owner.cellar["id"]))).device_id = device.id
        await session.commit()
        return SimpleNamespace(id=device.id, headers={"Authorization": "Bearer edge-flow-test-only"})


@pytest_asyncio.fixture
async def pro_owner(database, owner):
    # A real started/unexpired cycle, not a raw PRO column or bypassed permission.
    from datetime import datetime, timedelta, timezone
    from app.subscriptions.infrastructure.database.models import ActiveSubscriptionORM

    now = datetime.now(timezone.utc)
    async with database.sessions() as session:
        session.add(ActiveSubscriptionORM(requester_user_id=owner.user["id"], space_id=UUID(owner.space["id"]),
                    kind="UPGRADE_PRO", status="ACTIVE", quantity=1, currency="PEN", unit_amount=1,
                    total_amount=1, started_at=now, current_period_end=now + timedelta(days=30),
                    catalog_version="test", cancel_at_period_end=False))
        await session.commit()
    return owner
