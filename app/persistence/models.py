"""SQLAlchemy ORM models for persisted orders and trades."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class OrderRecord(Base):
    """Persisted order state."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("original_quantity > 0", name="ck_orders_original_qty_positive"),
        CheckConstraint("remaining_quantity >= 0", name="ck_orders_remaining_qty_non_negative"),
        CheckConstraint("filled_quantity >= 0", name="ck_orders_filled_qty_non_negative"),
        CheckConstraint(
            "remaining_quantity <= original_quantity",
            name="ck_orders_remaining_lte_original",
        ),
        CheckConstraint(
            "filled_quantity + remaining_quantity <= original_quantity",
            name="ck_orders_qty_sum_lte_original",
        ),
        CheckConstraint(
            "limit_price_ticks IS NULL OR limit_price_ticks > 0",
            name="ck_orders_limit_price_positive",
        ),
        CheckConstraint(
            "(order_type = 'LIMIT' AND limit_price_ticks IS NOT NULL) OR "
            "(order_type = 'MARKET' AND limit_price_ticks IS NULL)",
            name="ck_orders_type_price_consistency",
        ),
        CheckConstraint("sequence_number > 0", name="ck_orders_sequence_positive"),
        UniqueConstraint(
            "trader_id",
            "idempotency_key",
            name="uq_orders_trader_idempotency_key",
        ),
        Index("ix_orders_trader_created", "trader_id", "created_at"),
        Index("ix_orders_symbol_status", "symbol", "status"),
    )

    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    trader_id: Mapped[str] = mapped_column(String(64), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    order_type: Mapped[str] = mapped_column(String(16), nullable=False)
    limit_price_ticks: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    original_quantity: Mapped[int] = mapped_column(BigInteger, nullable=False)
    remaining_quantity: Mapped[int] = mapped_column(BigInteger, nullable=False)
    filled_quantity: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    time_in_force: Mapped[str] = mapped_column(String(8), nullable=False)
    sequence_number: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TradeRecord(Base):
    """Persisted trade execution record."""

    __tablename__ = "trades"
    __table_args__ = (
        CheckConstraint("price_ticks > 0", name="ck_trades_price_positive"),
        CheckConstraint("quantity > 0", name="ck_trades_quantity_positive"),
        CheckConstraint("sequence_number > 0", name="ck_trades_sequence_positive"),
        CheckConstraint("buy_order_id <> sell_order_id", name="ck_trades_distinct_orders"),
        Index("ix_trades_symbol_executed", "symbol", "executed_at"),
        Index("ix_trades_buy_order_id", "buy_order_id"),
        Index("ix_trades_sell_order_id", "sell_order_id"),
    )

    trade_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    buy_order_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("orders.order_id", ondelete="RESTRICT"),
        nullable=False,
    )
    sell_order_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("orders.order_id", ondelete="RESTRICT"),
        nullable=False,
    )
    price_ticks: Mapped[int] = mapped_column(BigInteger, nullable=False)
    quantity: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sequence_number: Mapped[int] = mapped_column(BigInteger, nullable=False, unique=True)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
