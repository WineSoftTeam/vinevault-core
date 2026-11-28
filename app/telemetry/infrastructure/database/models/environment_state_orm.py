"""One replaceable current snapshot per device; historical points stay separate."""
from datetime import datetime
from uuid import UUID as DomainUUID

from sqlalchemy import DateTime, ForeignKey, JSON, Numeric
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class EnvironmentStateORM(Base):
    __tablename__ = "device_environment_states"

    device_id: Mapped[DomainUUID] = mapped_column(UUID(as_uuid=True), ForeignKey("devices.id"), primary_key=True)
    assignment_id: Mapped[DomainUUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    space_id: Mapped[DomainUUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    cellar_id: Mapped[DomainUUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    last_reading_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_received_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    temperature: Mapped[float | None] = mapped_column(Numeric(12, 5))
    humidity: Mapped[float | None] = mapped_column(Numeric(12, 5))
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
