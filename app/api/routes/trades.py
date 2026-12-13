"""Trade history routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_market_data_service
from app.api.schemas.market_data import TradeHistoryResponse
from app.api.schemas.orders import TradeResponse
from app.services.market_data_service import MarketDataService

router = APIRouter(prefix="/api/v1/trades", tags=["trades"])


@router.get(
    "/{symbol}",
    response_model=TradeHistoryResponse,
    summary="Get recent executed trades for a symbol",
)
def get_recent_trades(
    symbol: str,
    market_data_service: Annotated[MarketDataService, Depends(get_market_data_service)],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TradeHistoryResponse:
    symbol_cfg = market_data_service.get_symbol_config(symbol)
    trades = market_data_service.get_recent_trades(symbol, limit=limit, offset=offset)
    items = [TradeResponse.from_domain(trade, symbol_cfg) for trade in trades]
    return TradeHistoryResponse(
        symbol=symbol,
        items=items,
        limit=limit,
        offset=offset,
        count=len(items),
    )
