"""Order submission, lookup, listing, and cancellation routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, status

from app.api.dependencies import get_order_service, require_trader_id
from app.api.schemas.orders import (
    CancelOrderResponse,
    OrderListResponse,
    OrderResponse,
    SubmitOrderRequest,
    SubmitOrderResponse,
    TradeResponse,
)
from app.domain.enums import OrderStatus
from app.domain.models import SubmitOrderCommand
from app.services.order_service import OrderService

router = APIRouter(prefix="/api/v1/orders", tags=["orders"])


@router.post(
    "",
    response_model=SubmitOrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a simulated limit or market order",
)
def submit_order(
    payload: SubmitOrderRequest,
    trader_id: Annotated[str, Depends(require_trader_id)],
    order_service: Annotated[OrderService, Depends(get_order_service)],
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            max_length=128,
            description="Optional idempotency key to safely retry order submission.",
        ),
    ] = None,
) -> SubmitOrderResponse:
    command = SubmitOrderCommand(
        trader_id=trader_id,
        symbol=payload.symbol,
        side=payload.side,
        order_type=payload.order_type,
        quantity=payload.quantity,
        limit_price_ticks=payload.limit_price_ticks,
        time_in_force=payload.time_in_force,
    )
    result = order_service.submit_order(command, idempotency_key=idempotency_key)
    symbol_cfg = order_service.engine.symbol_registry.get(result.order.symbol)
    return SubmitOrderResponse(
        order=OrderResponse.from_domain(result.order, symbol_cfg),
        trades=[TradeResponse.from_domain(trade, symbol_cfg) for trade in result.trades],
    )


@router.get(
    "",
    response_model=OrderListResponse,
    summary="List orders for the simulated trader",
)
def list_orders(
    trader_id: Annotated[str, Depends(require_trader_id)],
    order_service: Annotated[OrderService, Depends(get_order_service)],
    symbol: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
    status_filter: Annotated[OrderStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OrderListResponse:
    orders = order_service.list_orders(
        trader_id=trader_id,
        symbol=symbol,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    registry = order_service.engine.symbol_registry
    items = [OrderResponse.from_domain(order, registry.get(order.symbol)) for order in orders]
    return OrderListResponse(items=items, limit=limit, offset=offset, count=len(items))


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    summary="Get order details and remaining quantity",
)
def get_order(
    order_id: str,
    _trader_id: Annotated[str, Depends(require_trader_id)],
    order_service: Annotated[OrderService, Depends(get_order_service)],
) -> OrderResponse:
    order = order_service.get_order(order_id)
    symbol_cfg = order_service.engine.symbol_registry.get(order.symbol)
    return OrderResponse.from_domain(order, symbol_cfg)


@router.delete(
    "/{order_id}",
    response_model=CancelOrderResponse,
    summary="Cancel an eligible open or partially filled order",
)
def cancel_order(
    order_id: str,
    trader_id: Annotated[str, Depends(require_trader_id)],
    order_service: Annotated[OrderService, Depends(get_order_service)],
) -> CancelOrderResponse:
    result = order_service.cancel_order(order_id=order_id, trader_id=trader_id)
    assert result.order is not None
    assert result.symbol is not None
    symbol_cfg = order_service.engine.symbol_registry.get(result.symbol)
    return CancelOrderResponse(
        order_id=result.order_id,
        symbol=result.symbol,
        cancelled=result.cancelled,
        cancelled_quantity=result.cancelled_quantity,
        order=OrderResponse.from_domain(result.order, symbol_cfg),
    )
