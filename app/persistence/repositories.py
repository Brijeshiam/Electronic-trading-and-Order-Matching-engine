"""Repositories for mapping between domain entities and ORM records."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.domain.enums import ACTIVE_ORDER_STATUSES, OrderStatus, OrderType, Side, TimeInForce
from app.domain.models import Order, OrderSnapshot, Trade
from app.persistence.models import OrderRecord, TradeRecord


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def record_to_order(record: OrderRecord) -> Order:
    """Convert an ORM OrderRecord to a mutable domain Order."""
    return Order(
        order_id=record.order_id,
        trader_id=record.trader_id,
        symbol=record.symbol,
        side=Side(record.side),
        order_type=OrderType(record.order_type),
        quantity=record.original_quantity,
        remaining_quantity=record.remaining_quantity,
        limit_price_ticks=record.limit_price_ticks,
        status=OrderStatus(record.status),
        time_in_force=TimeInForce(record.time_in_force),
        sequence_number=record.sequence_number,
        created_at=_ensure_utc(record.created_at),
        updated_at=_ensure_utc(record.updated_at),
        filled_quantity=record.filled_quantity,
    )


def record_to_order_snapshot(record: OrderRecord) -> OrderSnapshot:
    """Convert an ORM OrderRecord to an immutable OrderSnapshot."""
    return record_to_order(record).to_snapshot()


def record_to_trade(record: TradeRecord) -> Trade:
    """Convert an ORM TradeRecord to a domain Trade."""
    return Trade(
        trade_id=record.trade_id,
        symbol=record.symbol,
        buy_order_id=record.buy_order_id,
        sell_order_id=record.sell_order_id,
        price_ticks=record.price_ticks,
        quantity=record.quantity,
        sequence_number=record.sequence_number,
        executed_at=_ensure_utc(record.executed_at),
    )


class OrderRepository:
    """Persistence operations for orders."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add_order(
        self,
        order: OrderSnapshot,
        *,
        idempotency_key: str | None = None,
        request_hash: str | None = None,
    ) -> OrderRecord:
        record = OrderRecord(
            order_id=order.order_id,
            trader_id=order.trader_id,
            symbol=order.symbol,
            side=order.side.value,
            order_type=order.order_type.value,
            limit_price_ticks=order.limit_price_ticks,
            original_quantity=order.quantity,
            remaining_quantity=order.remaining_quantity,
            filled_quantity=order.executed_quantity,
            status=order.status.value,
            time_in_force=order.time_in_force.value,
            sequence_number=order.sequence_number,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            created_at=order.created_at,
            updated_at=order.updated_at,
        )
        self._session.add(record)
        return record

    def update_order(self, order: OrderSnapshot) -> None:
        stmt = (
            update(OrderRecord)
            .where(OrderRecord.order_id == order.order_id)
            .values(
                remaining_quantity=order.remaining_quantity,
                filled_quantity=order.executed_quantity,
                status=order.status.value,
                updated_at=order.updated_at,
            )
        )
        self._session.execute(stmt)

    def get_by_id(self, order_id: str) -> OrderRecord | None:
        return self._session.get(OrderRecord, order_id)

    def get_by_idempotency_key(self, trader_id: str, idempotency_key: str) -> OrderRecord | None:
        stmt = select(OrderRecord).where(
            OrderRecord.trader_id == trader_id,
            OrderRecord.idempotency_key == idempotency_key,
        )
        return self._session.scalar(stmt)

    def list_orders(
        self,
        *,
        trader_id: str | None = None,
        symbol: str | None = None,
        status: OrderStatus | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[OrderRecord]:
        stmt = select(OrderRecord)
        if trader_id is not None:
            stmt = stmt.where(OrderRecord.trader_id == trader_id)
        if symbol is not None:
            stmt = stmt.where(OrderRecord.symbol == symbol)
        if status is not None:
            stmt = stmt.where(OrderRecord.status == status.value)
        stmt = stmt.order_by(OrderRecord.sequence_number.desc()).offset(offset).limit(limit)
        return list(self._session.scalars(stmt).all())

    def list_active_orders_ordered(self) -> list[OrderRecord]:
        active_values = [status.value for status in ACTIVE_ORDER_STATUSES]
        stmt = (
            select(OrderRecord)
            .where(OrderRecord.status.in_(active_values))
            .order_by(OrderRecord.sequence_number.asc())
        )
        return list(self._session.scalars(stmt).all())

    def max_sequence_number(self) -> int:
        stmt = select(func.coalesce(func.max(OrderRecord.sequence_number), 0))
        result = self._session.scalar(stmt)
        return int(result or 0)


class TradeRepository:
    """Persistence operations for trades."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add_trades(self, trades: tuple[Trade, ...] | list[Trade]) -> None:
        records = [
            TradeRecord(
                trade_id=trade.trade_id,
                symbol=trade.symbol,
                buy_order_id=trade.buy_order_id,
                sell_order_id=trade.sell_order_id,
                price_ticks=trade.price_ticks,
                quantity=trade.quantity,
                sequence_number=trade.sequence_number,
                executed_at=trade.executed_at,
            )
            for trade in trades
        ]
        self._session.add_all(records)

    def list_by_symbol(
        self,
        symbol: str,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> list[TradeRecord]:
        stmt = (
            select(TradeRecord)
            .where(TradeRecord.symbol == symbol)
            .order_by(TradeRecord.sequence_number.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(self._session.scalars(stmt).all())

    def list_by_order_id(self, order_id: str) -> list[TradeRecord]:
        stmt = (
            select(TradeRecord)
            .where(
                or_(
                    TradeRecord.buy_order_id == order_id,
                    TradeRecord.sell_order_id == order_id,
                )
            )
            .order_by(TradeRecord.sequence_number.asc())
        )
        return list(self._session.scalars(stmt).all())

    def max_sequence_number(self) -> int:
        stmt = select(func.coalesce(func.max(TradeRecord.sequence_number), 0))
        result = self._session.scalar(stmt)
        return int(result or 0)
