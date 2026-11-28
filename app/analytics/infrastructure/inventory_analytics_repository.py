from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import Integer, case, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.domain.models import Distribution, InventoryAnalytics, RotationItem
from app.wine_cellar.infrastructure.database.models.wine_inventory_item_orm import WineInventoryItemORM as Item
from app.wine_cellar.infrastructure.database.models.wine_cellar_orm import WineCellarORM as Cellar
from app.wine_cellar.infrastructure.database.models.stock_movement_orm import StockMovementORM as Movement
from app.telemetry.domain.environment_policy import naive_utc
from app.device.domain.models.connection import utc


class InventoryAnalyticsRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def scope(space_id: UUID, cellar_id: UUID | None):
        return [Cellar.space_id == space_id] + ([Cellar.id == cellar_id] if cellar_id else [])

    async def summary(self, space_id: UUID, cellar_id: UUID | None, as_of: datetime,
                      *, list_limit: int = 20, distribution_limit: int = 50) -> InventoryAnalytics:
        scope = self.scope(space_id, cellar_id)
        now = naive_utc(as_of)
        since = now - timedelta(days=30)
        row = (await self.session.execute(select(
            func.count(Item.id), func.coalesce(func.sum(Item.quantity), 0),
            func.coalesce(func.sum(Item.quantity * Item.purchase_price), 0),
            func.coalesce(func.sum(case((Item.purchase_price.is_(None), Item.quantity), else_=0)), 0),
            func.count(Item.id).filter(Item.purchase_price.is_(None)),
        ).select_from(Item).join(Cellar, Item.wine_cellar_id == Cellar.id).where(*scope))).one()

        async def distribution(column):
            rows = (await self.session.execute(select(column, func.count(Item.id), func.sum(Item.quantity)).select_from(
                Item).join(Cellar, Item.wine_cellar_id == Cellar.id).where(*scope).group_by(column)
                .order_by(func.sum(Item.quantity).desc(), column).limit(distribution_limit + 1))).all()
            return [Distribution(value=value, total_references=count, total_bottles=quantity)
                    for value, count, quantity in rows[:distribution_limit]], len(rows) > distribution_limit

        by_type, type_truncated = await distribution(Item.wine_type)
        by_country, country_truncated = await distribution(Item.country)
        exits = select(
            Movement.inventory_item_id.label("item_id"), func.max(Movement.created_at).label("last_exit"),
            func.coalesce(func.sum(Movement.quantity).filter(Movement.created_at >= since), 0).label("recent"),
        ).join(Item, Item.id == Movement.inventory_item_id).join(Cellar, Cellar.id == Item.wine_cellar_id).where(
            *scope, Movement.created_at <= now,
        ).group_by(Movement.inventory_item_id).subquery()
        last = func.coalesce(exits.c.last_exit, Item.created_at)
        recent = func.coalesce(exits.c.recent, 0)
        minimum = func.coalesce(Item.min_stock_alert, 3)
        columns = [Item.id, Item.wine_cellar_id.label("cellar_id"), func.left(Item.wine_name, 100).label("name"),
                   Item.quantity, exits.c.last_exit, recent.label("recent"), minimum.label("minimum"),
                   cast(func.greatest(0, func.floor(func.extract("epoch", now - last) / 86400)), Integer).label("days")]
        base = select(*columns).select_from(Item).join(Cellar, Item.wine_cellar_id == Cellar.id).outerjoin(
            exits, exits.c.item_id == Item.id).where(*scope)
        missing = await self.session.scalar(select(func.count()).select_from(base.where(exits.c.last_exit.is_(None)).subquery()))
        stagnant_query = base.where(Item.quantity > 0, last <= since)
        replenish_query = base.where(or_(Item.quantity <= minimum, (recent >= 5) & (recent > Item.quantity)))

        async def rotation(query, *, replenishment=False):
            count = await self.session.scalar(select(func.count()).select_from(query.subquery()))
            rows = (await self.session.execute(query.order_by(last, Item.id).limit(list_limit))).all()
            result = []
            for value in rows:
                low = value.quantity <= value.minimum
                result.append(RotationItem(
                    id=value.id, cellar_id=value.cellar_id, name=value.name, quantity=value.quantity,
                    last_exit_at=utc(value.last_exit), days_since_registration_or_last_exit=value.days,
                    exits_last_30_days=value.recent, low_stock_threshold=value.minimum,
                    suggested_replenishment=max(0, max(value.minimum + 1, value.recent) - value.quantity) if replenishment else 0,
                    reason=("low_stock" if low else "high_recorded_exits") if replenishment else "no_exit_for_30_days",
                ))
            return result, count

        stagnant, stagnant_total = await rotation(stagnant_query)
        replenishment, replenishment_total = await rotation(replenish_query, replenishment=True)
        return InventoryAnalytics(
            space_id=space_id, cellar_id=cellar_id, as_of=as_of, total_references=row[0], total_bottles=row[1],
            estimated_total_value=row[2], bottles_without_price=row[3], references_without_price=row[4],
            valuation_is_partial=row[4] > 0, references_without_recorded_exits=missing,
            by_type=by_type, by_country=by_country, distributions_truncated=type_truncated or country_truncated,
            stagnant=stagnant, stagnant_total=stagnant_total, replenishment=replenishment,
            replenishment_total=replenishment_total,
            lists_truncated=stagnant_total > len(stagnant) or replenishment_total > len(replenishment),
        )

    async def export_rows(self, space_id: UUID, cellar_id: UUID | None, limit: int):
        return (await self.session.execute(select(
            Item.id, Item.wine_cellar_id, Item.wine_name, Item.vintage, Item.wine_type, Item.country,
            Item.quantity, Item.purchase_price, Item.sale_price, (Item.quantity * Item.purchase_price).label("value"),
            Cellar.name.label("cellar_name"),
        ).join(Cellar, Cellar.id == Item.wine_cellar_id).where(*self.scope(space_id, cellar_id))
            .order_by(Cellar.id, Item.id).limit(limit))).all()
