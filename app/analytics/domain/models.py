from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from app.telemetry.domain.environment_report import EnvironmentalReport


class Distribution(BaseModel):
    value: str | None
    total_references: int
    total_bottles: int


class RotationItem(BaseModel):
    id: UUID
    cellar_id: UUID
    name: str
    quantity: int
    last_exit_at: datetime | None = None
    days_since_registration_or_last_exit: int
    exits_last_30_days: int
    low_stock_threshold: int
    suggested_replenishment: int = 0
    reason: str | None = None


class InventoryAnalytics(BaseModel):
    space_id: UUID
    cellar_id: UUID | None = None
    as_of: datetime
    total_references: int
    total_bottles: int
    estimated_total_value: Decimal
    bottles_without_price: int
    references_without_price: int
    price_basis: str = "purchase_price"
    currency: str | None = None
    valuation_is_partial: bool
    references_without_recorded_exits: int
    movement_coverage: str = "recorded_exits_only; absolute edits/imports are not movements"
    rotation_window_days: int = 30
    default_low_stock_threshold: int = 3
    replenishment_rule: str = "stock <= configured_min_or_3, or 30d_exits >= 5 and 30d_exits > stock"
    by_type: list[Distribution]
    by_country: list[Distribution]
    distributions_truncated: bool = False
    stagnant: list[RotationItem]
    stagnant_total: int
    replenishment: list[RotationItem]
    replenishment_total: int
    lists_truncated: bool = False


class AnalyticsResponse(BaseModel):
    inventory: InventoryAnalytics
    environment: EnvironmentalReport
