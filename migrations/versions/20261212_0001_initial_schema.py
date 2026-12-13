"""Initial schema for orders and trades tables.

Revision ID: 20261212_0001
Revises:
Create Date: 2026-12-12 00:00:00+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261212_0001"
down_revision: str | None = None
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "orders",
        sa.Column("order_id", sa.String(length=64), nullable=False),
        sa.Column("trader_id", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("order_type", sa.String(length=16), nullable=False),
        sa.Column("limit_price_ticks", sa.BigInteger(), nullable=True),
        sa.Column("original_quantity", sa.BigInteger(), nullable=False),
        sa.Column("remaining_quantity", sa.BigInteger(), nullable=False),
        sa.Column("filled_quantity", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("time_in_force", sa.String(length=8), nullable=False),
        sa.Column("sequence_number", sa.BigInteger(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("request_hash", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("original_quantity > 0", name="ck_orders_original_qty_positive"),
        sa.CheckConstraint(
            "remaining_quantity >= 0",
            name="ck_orders_remaining_qty_non_negative",
        ),
        sa.CheckConstraint("filled_quantity >= 0", name="ck_orders_filled_qty_non_negative"),
        sa.CheckConstraint(
            "remaining_quantity <= original_quantity",
            name="ck_orders_remaining_lte_original",
        ),
        sa.CheckConstraint(
            "filled_quantity + remaining_quantity <= original_quantity",
            name="ck_orders_qty_sum_lte_original",
        ),
        sa.CheckConstraint(
            "limit_price_ticks IS NULL OR limit_price_ticks > 0",
            name="ck_orders_limit_price_positive",
        ),
        sa.CheckConstraint(
            "(order_type = 'LIMIT' AND limit_price_ticks IS NOT NULL) OR "
            "(order_type = 'MARKET' AND limit_price_ticks IS NULL)",
            name="ck_orders_type_price_consistency",
        ),
        sa.CheckConstraint("sequence_number > 0", name="ck_orders_sequence_positive"),
        sa.PrimaryKeyConstraint("order_id"),
        sa.UniqueConstraint("sequence_number"),
        sa.UniqueConstraint(
            "trader_id",
            "idempotency_key",
            name="uq_orders_trader_idempotency_key",
        ),
    )
    op.create_index("ix_orders_symbol_status", "orders", ["symbol", "status"], unique=False)
    op.create_index("ix_orders_trader_created", "orders", ["trader_id", "created_at"], unique=False)

    op.create_table(
        "trades",
        sa.Column("trade_id", sa.String(length=64), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("buy_order_id", sa.String(length=64), nullable=False),
        sa.Column("sell_order_id", sa.String(length=64), nullable=False),
        sa.Column("price_ticks", sa.BigInteger(), nullable=False),
        sa.Column("quantity", sa.BigInteger(), nullable=False),
        sa.Column("sequence_number", sa.BigInteger(), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("price_ticks > 0", name="ck_trades_price_positive"),
        sa.CheckConstraint("quantity > 0", name="ck_trades_quantity_positive"),
        sa.CheckConstraint("sequence_number > 0", name="ck_trades_sequence_positive"),
        sa.CheckConstraint("buy_order_id <> sell_order_id", name="ck_trades_distinct_orders"),
        sa.ForeignKeyConstraint(["buy_order_id"], ["orders.order_id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["sell_order_id"], ["orders.order_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("trade_id"),
        sa.UniqueConstraint("sequence_number"),
    )
    op.create_index("ix_trades_buy_order_id", "trades", ["buy_order_id"], unique=False)
    op.create_index("ix_trades_sell_order_id", "trades", ["sell_order_id"], unique=False)
    op.create_index("ix_trades_symbol_executed", "trades", ["symbol", "executed_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_trades_symbol_executed", table_name="trades")
    op.drop_index("ix_trades_sell_order_id", table_name="trades")
    op.drop_index("ix_trades_buy_order_id", table_name="trades")
    op.drop_table("trades")
    op.drop_index("ix_orders_trader_created", table_name="orders")
    op.drop_index("ix_orders_symbol_status", table_name="orders")
    op.drop_table("orders")
