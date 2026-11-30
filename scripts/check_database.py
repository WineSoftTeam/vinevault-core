"""Read-only deployment check; no lifespan, seeds, DDL or production data reads.

Run from the repository root: python -m scripts.check_database
"""
import asyncio
import json
from pathlib import Path
import sys

# Direct execution puts scripts/, not the checkout root, on sys.path.
if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine

def registered_metadata():
    # Defer configuration imports so CLI also sanitizes invalid environment errors.
    from app.core.database import Base
    from app.iam import models as _iam
    from app.device.infrastructure.database import models as _device
    from app.wine_cellar.infrastructure.database import models as _wine
    from app.telemetry.infrastructure.database import models as _telemetry
    from app.shared.infrastructure.database import models as _shared
    from app.subscriptions.infrastructure.database import models as _subscriptions

    return Base.metadata


def inspect_schema(connection) -> dict:
    """Revision + required tables/columns, not a complete schema/data audit."""
    metadata = registered_metadata()
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    expected = sorted(ScriptDirectory.from_config(config).get_heads())
    current = sorted(MigrationContext.configure(connection).get_current_heads())
    inspector = inspect(connection)
    present = set(inspector.get_table_names())
    missing_tables = sorted(set(metadata.tables) - present)
    missing_columns = {}
    for table in metadata.sorted_tables:
        if table.name not in present:
            continue
        actual = {column["name"] for column in inspector.get_columns(table.name)}
        missing = sorted(set(table.columns.keys()) - actual)
        if missing:
            missing_columns[table.name] = missing
    return {
        "status": "ok" if len(expected) == 1 and current == expected and not missing_tables and not missing_columns else "error",
        "expected_revisions": expected,
        "current_revisions": current,
        "missing_tables": missing_tables,
        "missing_columns": missing_columns,
    }


async def check_database() -> dict:
    from app.core.database import _build_connect_args, _build_engine_url

    engine = create_async_engine(
        _build_engine_url(),
        connect_args={**_build_connect_args(), "timeout": 10, "command_timeout": 30},
        echo=False, hide_parameters=True,
    )
    try:
        async with engine.begin() as connection:
            await connection.execute(text("SET TRANSACTION READ ONLY"))
            return await connection.run_sync(inspect_schema)
    finally:
        await engine.dispose()


def main() -> int:
    try:
        result = asyncio.run(check_database())
    except Exception:
        # Do not print DSNs, driver exception messages, SQL parameters or tracebacks.
        print(json.dumps({"status": "error", "code": "database_check_failed"}))
        return 2
    print(json.dumps(result))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
