from datetime import datetime, timezone
import logging
from app.core.observability import log_event
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.device.domain.models.connection import ONLINE_WINDOW, utc
from app.device.infrastructure.database.models.device_assignment_orm import DeviceAssignmentORM as Assignment
from app.device.infrastructure.database.models.alert_incident_orm import AlertIncidentORM as Incident
from app.wine_cellar.infrastructure.database.models.wine_cellar_orm import WineCellarORM as Cellar
from app.telemetry.domain.environment_policy import bounds_status, configured_thresholds
from app.telemetry.domain.environment_report import (
    EnvironmentalPoint, EnvironmentalReport, EnvironmentalSensor, EnvironmentalSummary, EnvironmentalThresholds,
    MetricStatistics,
)
from .models.device_telemetry_orm import DeviceTelemetryORM as Reading
from .models.environment_state_orm import EnvironmentStateORM as State


logger = logging.getLogger(__name__)


class EnvironmentRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def report(self, space_id: UUID, cellar_id: UUID | None, start: datetime, end: datetime,
                     *, include_points: bool = True, point_limit: int = 5000) -> EnvironmentalReport:
        now = datetime.now(timezone.utc)
        scope = [Reading.space_id == space_id, Reading.occurred_at >= start.replace(tzinfo=None),
                 Reading.occurred_at <= end.replace(tzinfo=None),
                 or_(Reading.temperature.is_not(None), Reading.humidity.is_not(None))]
        if cellar_id:
            scope.append(Reading.cellar_id == cellar_id)
        aggregates = [func.count(Reading.id)]
        for column in (Reading.temperature, Reading.humidity):
            aggregates.extend([func.min(column), func.max(column), func.avg(column)])
        values = (await self.session.execute(select(*aggregates).where(*scope))).one()
        points = []
        if include_points:
            rows = list(await self.session.scalars(select(Reading).where(*scope).order_by(
                Reading.occurred_at, Reading.id).limit(point_limit)))
            points = [EnvironmentalPoint(
                device_id=row.device_id, cellar_id=row.cellar_id, timestamp=utc(row.occurred_at),
                temperature=row.temperature, humidity=row.humidity, is_out_of_bounds=row.is_out_of_bounds,
                reason=row.history_reason,
                thresholds=EnvironmentalThresholds(**row.thresholds_snapshot) if row.thresholds_snapshot else None,
            ) for row in rows]
        # Scope current snapshots by both current assignment and current cellar link.
        query = select(Assignment, Cellar.id, State).outerjoin(Cellar, and_(
            Cellar.device_id == Assignment.device_id, Cellar.space_id == Assignment.space_id,
        )).outerjoin(State, and_(State.device_id == Assignment.device_id,
                                State.assignment_id == Assignment.id, State.space_id == Assignment.space_id,
                                State.cellar_id.is_not_distinct_from(Cellar.id))).where(Assignment.space_id == space_id)
        if cellar_id:
            query = query.where(Cellar.id == cellar_id)
        rows = (await self.session.execute(query.options(selectinload(Assignment.device)).order_by(Assignment.id).limit(101))).all()
        sensors = []
        for assignment, linked_cellar, state in rows[:100]:
            thresholds = configured_thresholds(assignment.configuration)
            seen = utc(state.last_reading_at) if state and (state.temperature is not None or state.humidity is not None) else None
            _, online, _ = assignment.to_domain().connection(seen)
            stale = not seen or now - seen > ONLINE_WINDOW or not online
            sensors.append(EnvironmentalSensor(
                device_id=assignment.device_id, cellar_id=linked_cellar,
                thresholds=EnvironmentalThresholds(**thresholds), temperature=state.temperature if state else None,
                humidity=state.humidity if state else None, last_reading_at=seen,
                last_communication_at=utc(state.last_received_at) if state else None,
                is_online=online, is_stale=stale,
                is_out_of_bounds=bounds_status(state.temperature, state.humidity, thresholds) if seen else None,
            ))
        incident_scope = [Incident.space_id == space_id]
        if cellar_id:
            incident_scope.append(Incident.cellar_id == cellar_id)
        incident_query = select(Incident).where(*incident_scope)
        total_incidents = await self.session.scalar(select(func.count()).select_from(incident_query.where(
            Incident.occurred_at >= start.replace(tzinfo=None), Incident.occurred_at <= end.replace(tzinfo=None),
        ).subquery()))
        active_query = select(Incident).where(Incident.space_id == space_id, Incident.status == "ACTIVE",
                                              Incident.assignment_id == Assignment.id, Assignment.space_id == space_id)
        if cellar_id:
            active_query = active_query.where(Assignment.device_id == Cellar.device_id,
                                               Cellar.space_id == space_id, Cellar.id == cellar_id)
        active_count = await self.session.scalar(select(func.count()).select_from(active_query.subquery()))
        active = list(await self.session.scalars(active_query.order_by(Incident.occurred_at.desc(), Incident.id).limit(20)))
        last = max((sensor.last_reading_at for sensor in sensors if sensor.last_reading_at), default=None)
        unmonitored_query = select(func.count(Cellar.id)).outerjoin(Assignment, and_(
            Assignment.device_id == Cellar.device_id, Assignment.space_id == Cellar.space_id,
        )).where(Cellar.space_id == space_id, Assignment.id.is_(None))
        if cellar_id:
            unmonitored_query = unmonitored_query.where(Cellar.id == cellar_id)
        unmonitored = await self.session.scalar(unmonitored_query)
        stale = not sensors or unmonitored > 0 or len(rows) > 100 or any(sensor.is_stale for sensor in sensors)
        if stale:
            log_event(logger, logging.INFO, "telemetry.readings.unavailable", reason="missing_or_stale")
        return EnvironmentalReport(
            space_id=space_id, cellar_id=cellar_id, start=start, end=end, points=points,
            points_truncated=include_points and values[0] > len(points), sensors=sensors, sensors_truncated=len(rows) > 100,
            thresholds=sensors[0].thresholds if len(sensors) == 1 else None,
            thresholds_scope="single_sensor" if len(sensors) == 1 else "per_sensor",
            active_incidents=[{"id": str(row.id), "device_id": str(row.device_id), "metric": row.metric,
                               "threshold_metric": row.threshold_metric, "threshold_value": str(row.threshold_value),
                               "actual_value": str(row.actual_value), "occurred_at": utc(row.occurred_at).isoformat()}
                              for row in active], incidents_truncated=active_count > len(active),
            summary=EnvironmentalSummary(
                temperature=MetricStatistics(min=values[1], max=values[2], avg=values[3]),
                humidity=MetricStatistics(min=values[4], max=values[5], avg=values[6]), total_points=values[0],
                total_incidents=total_incidents, active_incidents_count=active_count, last_reading_at=last,
                unmonitored_cellars=unmonitored,
                is_stale=stale,
            ),
        )
