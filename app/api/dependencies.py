"""FastAPI dependencies including simulated trader identity extraction."""

from __future__ import annotations

from fastapi import Header, HTTPException, Request, status

from app.services.market_data_service import MarketDataService
from app.services.order_service import OrderService


def require_trader_id(
    x_trader_id: str | None = Header(
        default=None,
        alias="X-Trader-ID",
        description=("Simulated development trader identifier. Not production authentication."),
    ),
) -> str:
    """Require a non-empty simulated X-Trader-ID header for order actions."""
    if x_trader_id is None or not x_trader_id.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or blank X-Trader-ID header (simulated trader identity required).",
        )
    if x_trader_id != x_trader_id.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="X-Trader-ID header must not have leading or trailing whitespace.",
        )
    if len(x_trader_id) > 64:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="X-Trader-ID header must be at most 64 characters.",
        )
    return x_trader_id


def get_order_service(request: Request) -> OrderService:
    """Retrieve OrderService stored on application state."""
    return request.app.state.order_service


def get_market_data_service(request: Request) -> MarketDataService:
    """Retrieve MarketDataService stored on application state."""
    return request.app.state.market_data_service
