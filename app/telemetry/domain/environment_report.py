from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class EnvironmentalThresholds(BaseModel):
    min_temp: float | None = None
    max_temp: float | None = None
    min_humidity: float | None = None
    max_humidity: float | None = None


class EnvironmentalPoint(BaseModel):
    device_id: UUID
    cellar_id: UUID | None = None
    timestamp: datetime
    temperature: float | None
    humidity: float | None
    is_out_of_bounds: bool | None
    reason: str | None = None
    thresholds: EnvironmentalThresholds | None = None


class EnvironmentalSensor(BaseModel):
    device_id: UUID
    cellar_id: UUID | None = None
    thresholds: EnvironmentalThresholds
    temperature: float | None = None
    humidity: float | None = None
    last_reading_at: datetime | None = None
    last_communication_at: datetime | None = None
    is_stale: bool = True
    is_online: bool = False
    is_out_of_bounds: bool | None = None


class MetricStatistics(BaseModel):
    min: float | None = None
    max: float | None = None
    avg: float | None = None


class EnvironmentalSummary(BaseModel):
    temperature: MetricStatistics = Field(default_factory=MetricStatistics)
    humidity: MetricStatistics = Field(default_factory=MetricStatistics)
    total_points: int = 0
    total_incidents: int = 0
    active_incidents_count: int = 0
    unmonitored_cellars: int = 0
    last_reading_at: datetime | None = None
    is_stale: bool = True


class EnvironmentalReport(BaseModel):
    space_id: UUID
    cellar_id: UUID | None = None
    start: datetime
    end: datetime
    sampling_mode: str = "events_deadband_heartbeat"
    statistics_basis: str = "stored_points_not_time_weighted"
    legacy_points_have_unknown_thresholds: bool = True
    thresholds: EnvironmentalThresholds | None = None
    thresholds_scope: str = "per_sensor"
    sensors: list[EnvironmentalSensor] = Field(default_factory=list)
    points: list[EnvironmentalPoint] = Field(default_factory=list)
    points_truncated: bool = False
    sensors_truncated: bool = False
    active_incidents: list[dict] = Field(default_factory=list)
    incidents_truncated: bool = False
    summary: EnvironmentalSummary
