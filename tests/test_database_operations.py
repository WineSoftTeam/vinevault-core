"""Reproduce the complete migration chain in disposable PostgreSQL schemas."""
import asyncio
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4
from contextlib import redirect_stdout
from io import StringIO

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from scripts.check_database import inspect_schema, main


def upgrade(connection):
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


class SchemaCheckUnitTests(unittest.TestCase):
    def test_cli_exit_status_matches_check_result(self):
        for status, expected_code in (("ok", 0), ("error", 1)):
            with self.subTest(status=status):
                with patch("scripts.check_database.asyncio.run", return_value={"status": status}):
                    with patch("scripts.check_database.check_database", new=lambda: None), redirect_stdout(StringIO()) as output:
                        self.assertEqual(main(), expected_code)
                self.assertIn(status, output.getvalue())

    def test_cli_sanitizes_failures(self):
        with patch("scripts.check_database.asyncio.run", side_effect=RuntimeError("password=private-secret")):
            # Patch the coroutine factory too, avoiding an unawaited coroutine in this failure simulation.
            with patch("scripts.check_database.check_database", new=lambda: None), redirect_stdout(StringIO()) as output:
                self.assertEqual(main(), 2)
        self.assertNotIn("private-secret", output.getvalue())
        self.assertIn("database_check_failed", output.getvalue())


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "TEST_DATABASE_URL is required")
class DatabaseMigrationOperationsTests(unittest.IsolatedAsyncioTestCase):
    def _setupAsyncioRunner(self):
        self._asyncioRunner = asyncio.Runner(debug=bool(os.getenv("PYTHONASYNCIODEBUG")))

    async def asyncSetUp(self):
        url = os.environ["TEST_DATABASE_URL"]
        self.schema = f"test_db_operations_{uuid4().hex}"
        self.admin = create_async_engine(url)
        self.engine = create_async_engine(url, connect_args={"server_settings": {"search_path": self.schema}})
        self.addAsyncCleanup(self.cleanup_database)
        self.created = False
        async with self.admin.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{self.schema}"'))
        self.created = True

    async def cleanup_database(self):
        await self.engine.dispose()
        try:
            if self.created:
                async with self.admin.begin() as connection:
                    await connection.execute(text(f'DROP SCHEMA "{self.schema}" CASCADE'))
        finally:
            await self.admin.dispose()

    async def test_empty_database_check_does_not_create_tables(self):
        async with self.engine.begin() as connection:
            await connection.execute(text("SET TRANSACTION READ ONLY"))
            result = await connection.run_sync(inspect_schema)
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["current_revisions"], [])
            self.assertIn("users", result["missing_tables"])

    async def test_full_upgrade_is_repeatable_and_check_detects_drift(self):
        async with self.engine.begin() as connection:
            await connection.run_sync(upgrade)
            self.assertEqual((await connection.run_sync(inspect_schema))["status"], "ok")
            # A second invocation is a no-op and must preserve a real row.
            await connection.execute(text("INSERT INTO users (username, email, hashed_password, is_active, is_superuser, full_name, extra_spaces_allowance, preferred_language, created_at) VALUES ('migrationuser', 'migration@example.com', 'test-hash', true, false, '', 0, 'es', now())"))
            await connection.run_sync(upgrade)
            self.assertEqual(await connection.scalar(text("SELECT count(*) FROM users WHERE username='migrationuser'")), 1)
            self.assertEqual((await connection.run_sync(inspect_schema))["status"], "ok")
            # A stamped revision alone cannot hide missing physical columns.
            await connection.execute(text("ALTER TABLE device_telemetry DROP COLUMN history_reason"))
            result = await connection.run_sync(inspect_schema)
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["missing_columns"]["device_telemetry"], ["history_reason"])
