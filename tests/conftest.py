"""Configure safety before test modules import the application (and its .env)."""
import os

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


def pytest_addoption(parser):
    parser.addoption("--require-database", action="store_true", help="Fail rather than skip DB integration coverage")


def pytest_configure(config):
    url = os.environ.get("TEST_DATABASE_URL", "")
    if config.getoption("--require-database") and not url:
        raise pytest.UsageError("--require-database requires an explicit TEST_DATABASE_URL")
    if url and not url.startswith("postgresql+asyncpg://"):
        raise pytest.UsageError("TEST_DATABASE_URL must use postgresql+asyncpg://")
