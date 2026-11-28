"""Current environmental snapshots and typed event-sampled historical points."""
from alembic import op
from sqlalchemy import Column, inspect, text

from app.telemetry.infrastructure.database.models import DeviceTelemetryORM, EnvironmentStateORM
from app.device.infrastructure.database.models.alert_incident_orm import AlertIncidentORM


revision = "20261128_environment_analytics"
down_revision = "20261120_active_subscriptions"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    EnvironmentStateORM.__table__.create(bind, checkfirst=True)
    if "cellar_id" not in {column["name"] for column in inspect(bind).get_columns("alert_incidents")}:
        op.add_column("alert_incidents", Column("cellar_id", AlertIncidentORM.__table__.c.cellar_id.type, nullable=True))
    present = {column["name"] for column in inspect(bind).get_columns("device_telemetry")}
    for name in ("cellar_id", "temperature", "humidity", "is_out_of_bounds", "thresholds_snapshot", "history_reason"):
        if name not in present:
            column = DeviceTelemetryORM.__table__.c[name]
            op.add_column("device_telemetry", Column(name, column.type, nullable=True))
    for index in DeviceTelemetryORM.__table__.indexes:
        index.create(bind, checkfirst=True)
    for index in AlertIncidentORM.__table__.indexes:
        if index.name == "ix_alert_incidents_cellar_id":
            index.create(bind, checkfirst=True)
    # Historical threshold configurations are unknown: never invent a bounds flag.
    for field in ("temperature", "humidity"):
        bind.execute(text(f"""
            UPDATE device_telemetry SET {field} = (payload->>'{field}')::numeric
            WHERE {field} IS NULL AND length(payload->>'{field}') <= 20
              AND (payload->>'{field}') ~ '^-?[0-9]{{1,6}}(\\.[0-9]+)?$'
        """))


def downgrade():
    raise RuntimeError("Destructive downgrade disabled: restore a verified backup")
