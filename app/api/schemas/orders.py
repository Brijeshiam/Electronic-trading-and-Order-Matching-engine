"""Pydantic schemas for order submission, lookup, listing, and cancellation."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from app.core.config import SymbolConfig
from app.domain.enums import OrderStatus, OrderType, Side, TimeInForce
from app.domain.models import OrderSnapshot, Trade


class ErrorDetail(BaseModel):
    """Structured error body returned on failed requests."""

    code: str
    message: str


class ErrorResponse(BaseModel):
    """Consistent top-level error envelope."""

    error: ErrorDetail


class SubmitOrderRequest(BaseModel):
    """Request payload for submitting a new simulated order."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(..., min_length=1, max_length=32)
    side: Side
    order_type: OrderType
    quantity: StrictInt = Field(..., gt=0)
    limit_price_ticks: StrictInt | None = Field(default=None, gt=0)
    time_in_force: TimeInForce | None = None

    @model_validator(mode="after")
    def validate_order_rules(self) -> SubmitOrderRequest:
        if not self.symbol.strip():
            raise ValueError("symbol cannot be blank.")
        if self.order_type == OrderType.LIMIT:
            if self.limit_price_ticks is None:
                raise ValueError("limit_price_ticks is required for LIMIT orders.")
            if self.time_in_force is not None and self.time_in_force != TimeInForce.GTC:
                raise ValueError("LIMIT orders currently support only GTC time_in_force.")
        else:
            if self.limit_price_ticks is not None:
                raise ValueError("limit_price_ticks must be omitted for MARKET orders.")
            if self.time_in_force is not None and self.time_in_force != TimeInForce.IOC:
                raise ValueError("MARKET orders must use IOC time_in_force.")
        return self


class TradeResponse(BaseModel):
    """API representation of an executed trade."""

    trade_id: str
    symbol: str
    buy_order_id: str
    sell_order_id: str
    price_ticks: int
    price: str
    quantity: int
    sequence_number: int
    executed_at: datetime

    @classmethod
    def from_domain(cls, trade: Trade, symbol_config: SymbolConfig) -> TradeResponse:
        return cls(
            trade_id=trade.trade_id,
            symbol=trade.symbol,
            buy_order_id=trade.buy_order_id,
            sell_order_id=trade.sell_order_id,
            price_ticks=trade.price_ticks,
            price=str(symbol_config.ticks_to_decimal(trade.price_ticks)),
            quantity=trade.quantity,
            sequence_number=trade.sequence_number,
            executed_at=trade.executed_at,
        )


class OrderResponse(BaseModel):
    """API representation of an order."""

    order_id: str
    trader_id: str
    symbol: str
    side: Side
    order_type: OrderType
    quantity: int
    remaining_quantity: int
    executed_quantity: int
    limit_price_ticks: int | None
    limit_price: str | None
    status: OrderStatus
    time_in_force: TimeInForce
    sequence_number: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, order: OrderSnapshot, symbol_config: SymbolConfig) -> OrderResponse:
        limit_price = (
            str(symbol_config.ticks_to_decimal(order.limit_price_ticks))
            if order.limit_price_ticks is not None
            else None
        )
        return cls(
            order_id=order.order_id,
            trader_id=order.trader_id,
            symbol=order.symbol,
            side=order.side,
            order_type=order.order_type,
            quantity=order.quantity,
            remaining_quantity=order.remaining_quantity,
            executed_quantity=order.executed_quantity,
            limit_price_ticks=order.limit_price_ticks,
            limit_price=limit_price,
            status=order.status,
            time_in_force=order.time_in_force,
            sequence_number=order.sequence_number,
            created_at=order.created_at,
            updated_at=order.updated_at,
        )


class SubmitOrderResponse(BaseModel):
    """Response returned after submitting an order."""

    order: OrderResponse
    trades: list[TradeResponse]


class CancelOrderResponse(BaseModel):
    """Response returned after cancelling an eligible order."""

    order_id: str
    symbol: str
    cancelled: bool
    cancelled_quantity: int
    order: OrderResponse


class OrderListResponse(BaseModel):
    """Paginated list of orders for a simulated trader."""

    items: list[OrderResponse]
    limit: int
    offset: int
    count: int
