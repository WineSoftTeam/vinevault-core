from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app.analytics.applications.analytics_service import AnalyticsService
from app.analytics.domain.models import AnalyticsResponse
from app.dependencies import get_analytics_service
from app.subscriptions.domain.catalog import require_feature
from app.telemetry.domain.environment_report import EnvironmentalReport
from app.wine_cellar.applications.inventory_export_service import InventoryExportNotFoundError, InventoryExportTooLargeError


router = APIRouter(prefix="/api/v1/analytics", tags=["Analytics"])


async def validate_scope(service, space_id, cellar_id):
    try:
        return await service.scope(space_id, cellar_id)
    except InventoryExportNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/inventory", response_model=AnalyticsResponse)
async def inventory_summary(space_id: UUID, cellar_id: UUID | None = None,
                            service: AnalyticsService = Depends(get_analytics_service)):
    await validate_scope(service, space_id, cellar_id)
    return await service.summary(space_id, cellar_id)


@router.get("/environment/history", response_model=EnvironmentalReport)
async def environmental_history(space_id: UUID, cellar_id: UUID | None = None,
                                period: Literal["24h", "7d", "30d"] = "24h",
                                start: datetime | None = None, end: datetime | None = None,
                                service: AnalyticsService = Depends(get_analytics_service)):
    await validate_scope(service, space_id, cellar_id)
    now = datetime.now(timezone.utc)
    if (start is None) != (end is None):
        raise HTTPException(422, "Supply both start and end, or use period")
    if start is not None:
        if start.tzinfo is None or end.tzinfo is None:
            raise HTTPException(422, "Dates must include a UTC offset")
        start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
        if start >= end or end > now or end - start > timedelta(days=30):
            raise HTTPException(422, "Invalid range: at most 30 days, not in the future")
    else:
        end = now
        start = now - {"24h": timedelta(days=1), "7d": timedelta(days=7), "30d": timedelta(days=30)}[period]
    return await service.environment.report(space_id, cellar_id, start, end)


@router.get("/export.csv", response_class=Response)
async def export_csv(space_id: UUID, cellar_id: UUID | None = None,
                     service: AnalyticsService = Depends(get_analytics_service)):
    space, tier = await validate_scope(service, space_id, cellar_id)
    require_feature(space.space_type.value, tier, "excel_export")
    try:
        content = await service.export_csv(space_id, cellar_id)
    except InventoryExportTooLargeError as exc:
        raise HTTPException(413, str(exc)) from exc
    return Response(content, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": 'attachment; filename="vinevault-analytics.csv"',
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })
