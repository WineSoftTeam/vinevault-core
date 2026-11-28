import csv
from datetime import datetime, timedelta, timezone
from io import StringIO
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.domain.models import AnalyticsResponse
from app.analytics.infrastructure.inventory_analytics_repository import InventoryAnalyticsRepository
from app.telemetry.infrastructure.database.environment_repository import EnvironmentRepository
from app.wine_cellar.applications.inventory_export_service import InventoryExportService, InventoryExportTooLargeError, MAX_EXPORT_ITEMS


def csv_cell(value):
    if value is None:
        return ""
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


class AnalyticsService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.inventory = InventoryAnalyticsRepository(session)
        self.environment = EnvironmentRepository(session)

    async def scope(self, space_id: UUID, cellar_id: UUID | None):
        # Same space/cellar validation used by existing read-only exports.
        return await InventoryExportService(self.session).scope(space_id, cellar_id)

    async def summary(self, space_id: UUID, cellar_id: UUID | None, *, for_llm: bool = False):
        now = datetime.now(timezone.utc)
        return AnalyticsResponse(
            inventory=await self.inventory.summary(space_id, cellar_id, now,
                                                   list_limit=10 if for_llm else 20,
                                                   distribution_limit=12 if for_llm else 50),
            environment=await self.environment.report(space_id, cellar_id, now - timedelta(days=30), now, include_points=False),
        )

    async def export_csv(self, space_id: UUID, cellar_id: UUID | None) -> str:
        rows = await self.inventory.export_rows(space_id, cellar_id, MAX_EXPORT_ITEMS + 1)
        if len(rows) > MAX_EXPORT_ITEMS:
            raise InventoryExportTooLargeError("Export exceeds 10000 items; select a smaller cellar")
        now = datetime.now(timezone.utc)
        environment = await self.environment.report(space_id, cellar_id, now - timedelta(days=1), now, include_points=False)
        sensors = {sensor.cellar_id: sensor for sensor in environment.sensors if sensor.cellar_id}
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["id", "cellar_id", "cellar", "name", "vintage", "type", "country", "quantity",
                         "purchase_price", "sale_price", "estimated_value", "price_basis", "currency",
                         "temperature", "humidity", "last_reading_at", "environment_is_stale", "space_environment_is_stale"])
        for row in rows:
            sensor = sensors.get(row.wine_cellar_id)
            values = [row.id, row.wine_cellar_id, row.cellar_name, row.wine_name, row.vintage, row.wine_type,
                      row.country, row.quantity, row.purchase_price, row.sale_price, row.value, "purchase_price", None,
                      sensor.temperature if sensor else None, sensor.humidity if sensor else None,
                      sensor.last_reading_at.isoformat() if sensor and sensor.last_reading_at else None,
                      sensor.is_stale if sensor else True, environment.summary.is_stale]
            writer.writerow([csv_cell(value) for value in values])
        return "\ufeff" + output.getvalue()
