"""Configure safety before test modules import the application (and its .env)."""
import os
import asyncio
import unittest

import pytest


# Never let an imported application fall back to a developer/production database.
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:1/test_disabled"
)
os.environ["DATABASE_SSL"] = "false"
os.environ["ENVIRONMENT"] = "test"
os.environ["SECRET_KEY"] = "pytest-only-not-a-production-secret"
os.environ["KAFKA_BOOTSTRAP_SERVERS"] = ""
os.environ["DEEPSEEK_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["GEMINI_ENABLED"] = "true"


def pytest_addoption(parser):
    parser.addoption("--require-database", action="store_true", help="Fail rather than skip DB integration coverage")
    parser.addoption("--fresh-api-schema", action="store_true", help="Diagnostic: recreate API schemas per test instead of truncating a session-owned schema")


def pytest_configure(config):
    url = os.environ.get("TEST_DATABASE_URL", "")
    if config.getoption("--require-database") and not url:
        raise pytest.UsageError("--require-database requires an explicit TEST_DATABASE_URL")
    if url and not url.startswith("postgresql+asyncpg://"):
        raise pytest.UsageError("TEST_DATABASE_URL must use postgresql+asyncpg://")


@pytest.fixture(autouse=True)
def fast_test_password_hashing(monkeypatch):
    """Exercise real bcrypt/hash/verify, but not production's deliberate CPU cost."""
    from passlib.context import CryptContext
    from app.core import security

    monkeypatch.setattr(security, "pwd_context", CryptContext(schemes=["bcrypt"], bcrypt__rounds=4))


@pytest.fixture(autouse=True)
def opt_in_unittest_asyncio_debug(monkeypatch):
    def setup_runner(case):
        case._asyncioRunner = asyncio.Runner(debug=bool(os.getenv("PYTHONASYNCIODEBUG")))

    monkeypatch.setattr(unittest.IsolatedAsyncioTestCase, "_setupAsyncioRunner", setup_runner)


@pytest.fixture(scope="session")
def _api_schema_template():
    """Owned by this pytest process only; never truncate public or another run's schema."""
    from types import SimpleNamespace
    from uuid import uuid4
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import create_async_engine
    from scripts.check_database import registered_metadata

    async_url = make_url(os.environ["TEST_DATABASE_URL"])
    url = async_url.set(drivername="postgresql+psycopg2")
    schema = "test_api_session_" + uuid4().hex
    admin = create_engine(url, pool_size=1, max_overflow=0)
    isolated = create_engine(url, connect_args={"options": f"-csearch_path={schema}"}, pool_size=1, max_overflow=0)
    # Share dialect/SQL compilation caches only. Every API test disposes its
    # pool in its own event loop before another loop can use this engine.
    api_engine = create_async_engine(async_url,
        connect_args={"server_settings": {"search_path": schema}})
    created = False
    try:
        with admin.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        created = True
        metadata = registered_metadata()
        with isolated.begin() as connection:
            metadata.create_all(connection)
        # Schema-qualified, one statement for all FKs. Keep true independent
        # connections/commits/locks in each test (no outer transaction/savepoint).
        tables = ", ".join(f'"{schema}"."{table.name}"' for table in metadata.sorted_tables)

        def reset():
            with isolated.begin() as connection:
                connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))

        yield SimpleNamespace(schema=schema, reset=reset, engine=api_engine)
    finally:
        api_engine.sync_engine.dispose()  # Tests have already disposed their pools.
        isolated.dispose()
        try:
            if created:
                with admin.begin() as connection:
                    connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        finally:
            admin.dispose()


@pytest.fixture
def api_schema(request):
    if request.config.getoption("--fresh-api-schema") or not os.environ.get("TEST_DATABASE_URL"):
        return None
    template = request.getfixturevalue("_api_schema_template")
    template.reset()
    return template


@pytest.fixture(autouse=True)
def reuse_unittest_api_schema(request):
    instance = request.instance
    if not getattr(instance, "supports_shared_schema", False):
        return
    # DDL tests must opt out explicitly; they retain the original fresh schema.
    if request.node.name in instance.schema_mutation_tests:
        return
    database = request.getfixturevalue("api_schema")
    if database is not None:
        instance._pytest_api_schema = database.schema
        instance._pytest_api_engine = database.engine
