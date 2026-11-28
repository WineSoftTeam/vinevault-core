from typing import List, Optional
from uuid import UUID

from sqlalchemy import select, func
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.telemetry.domain.models import DeviceTelemetryRecord
from ..models.device_telemetry_orm import DeviceTelemetryORM
from ..models.environment_state_orm import EnvironmentStateORM
from app.device.infrastructure.database.models.device_orm import DeviceORM
from app.device.infrastructure.database.models.device_assignment_orm import DeviceAssignmentORM
from app.wine_cellar.infrastructure.database.models.wine_cellar_orm import WineCellarORM
from app.telemetry.domain.environment_policy import metric, history_reason, bounds_status, naive_utc


class TelemetryRepository:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def find_by_id(self, telemetry_id: UUID) -> Optional[DeviceTelemetryRecord]:
        stmt = (
            select(DeviceTelemetryORM)
            .where(DeviceTelemetryORM.id == telemetry_id)
            .options(selectinload(DeviceTelemetryORM.device))
        )
        result = await self._session.execute(stmt)
        orm = result.scalar_one_or_none()
        return orm.to_domain() if orm else None

    async def find_all_by_device_id(self, device_id: UUID) -> List[DeviceTelemetryRecord]:
        stmt = (
            select(DeviceTelemetryORM)
            .join(DeviceAssignmentORM, (DeviceAssignmentORM.id == DeviceTelemetryORM.assignment_id)
                  & (DeviceAssignmentORM.space_id == DeviceTelemetryORM.space_id))
            .where(DeviceTelemetryORM.device_id == device_id)
            .options(selectinload(DeviceTelemetryORM.device))
            .order_by(DeviceTelemetryORM.occurred_at.desc())
        )
        result = await self._session.execute(stmt)
        return [orm.to_domain() for orm in result.scalars().all()]

    async def lock_device(self, device_id: UUID) -> None:
        await self._session.execute(select(DeviceORM.id).where(DeviceORM.id == device_id).with_for_update())

    async def record_environment(self, record: DeviceTelemetryRecord, thresholds: dict) -> tuple[bool, DeviceTelemetryRecord]:
        """Update current values on every in-order reading, history only on events.

        Caller holds device/assignment locks and owns the final transaction.
        Unassigned traffic has no tenant history; claiming starts a new baseline.
        """
        state = await self._session.get(EnvironmentStateORM, record.device.id)
        cellar_id = await self._session.scalar(select(WineCellarORM.id).where(
            WineCellarORM.device_id == record.device.id, WineCellarORM.space_id == record.space_id,
        )) if record.space_id is not None else None
        record = record.model_copy(update={"cellar_id": cellar_id})
        stamp = naive_utc(record.occurred_at)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        same_scope = state is not None and (state.assignment_id, state.space_id, state.cellar_id) == (record.assignment_id, record.space_id, cellar_id)
        if same_scope and stamp <= state.last_reading_at:
            state.last_received_at = now
            return False, record.model_copy(update={"history_saved": False})
        temperature, humidity = metric(record.payload.get("temperature")), metric(record.payload.get("humidity"))
        if state is None:
            state = EnvironmentStateORM(device_id=record.device.id, last_reading_at=stamp, last_received_at=now)
            self._session.add(state)
        state.last_received_at = now
        if not same_scope or temperature is not None or humidity is not None:
            state.assignment_id, state.space_id = record.assignment_id, record.space_id
            state.cellar_id = cellar_id
            state.last_reading_at = stamp
            state.temperature, state.humidity, state.payload = temperature, humidity, record.payload
        previous = await self._session.scalar(select(DeviceTelemetryORM).where(
            DeviceTelemetryORM.device_id == record.device.id,
            DeviceTelemetryORM.assignment_id == record.assignment_id,
            DeviceTelemetryORM.space_id == record.space_id,
            DeviceTelemetryORM.cellar_id == cellar_id,
        ).order_by(DeviceTelemetryORM.occurred_at.desc()).limit(1))
        reason = history_reason(temperature=temperature, humidity=humidity, timestamp=stamp,
                                thresholds=thresholds, previous=previous)
        if reason and record.space_id is not None:
            saved = await self.save(record, auto_commit=False, environment={
                "temperature": temperature, "humidity": humidity,
                "thresholds_snapshot": {key: str(value) if value is not None else None for key, value in thresholds.items()},
                "is_out_of_bounds": bounds_status(temperature, humidity, thresholds), "history_reason": reason,
                "cellar_id": cellar_id,
            })
        else:
            await self._session.flush()
            saved = record.model_copy(update={"created_at": now, "updated_at": now, "history_saved": False})
        return True, saved

    async def latest_activity(self, assignment_ids: list[UUID]) -> dict[UUID, datetime]:
        if not assignment_ids:
            return {}
        # Batch lookup for legacy records ingested before last_seen was maintained.
        stmt = select(DeviceTelemetryORM.assignment_id, func.max(DeviceTelemetryORM.occurred_at)).where(
            DeviceTelemetryORM.assignment_id.in_(assignment_ids),
            DeviceTelemetryORM.occurred_at <= datetime.now(timezone.utc).replace(tzinfo=None),
        ).group_by(DeviceTelemetryORM.assignment_id)
        return dict((await self._session.execute(stmt)).all())

    async def commit(self) -> None:
        await self._session.commit()

    async def save(self, record: DeviceTelemetryRecord, *, auto_commit: bool = True, environment: dict | None = None) -> DeviceTelemetryRecord:
        orm = await self._session.merge(DeviceTelemetryORM.from_domain(record))
        for key, value in (environment or {}).items():
            setattr(orm, key, value)
        await self._session.flush()
        if auto_commit:
            await self._session.commit()
        stmt = (
            select(DeviceTelemetryORM)
            .where(DeviceTelemetryORM.id == orm.id)
            .options(selectinload(DeviceTelemetryORM.device))
        )
        result = await self._session.execute(stmt)
        persisted = result.scalar_one()
        return persisted.to_domain()

