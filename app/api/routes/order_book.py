"""Order book and top-of-book quote routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_market_data_service
from app.api.schemas.market_data import OrderBookResponse, QuoteResponse, SymbolInfoResponse
from app.services.market_data_service import MarketDataService

router = APIRouter(prefix="/api/v1", tags=["market-data"])


@router.get(
    "/market/symbols",
    response_model=list[SymbolInfoResponse],
    summary="List supported simulated symbols and tick configurations",
)
def list_symbols(
    market_data_service: Annotated[MarketDataService, Depends(get_market_data_service)],
) -> list[SymbolInfoResponse]:
    configs = market_data_service.list_symbol_configs()
    return [SymbolInfoResponse.from_domain(cfg) for cfg in configs]


@router.get(
    "/orderbook/{symbol}",
    response_model=OrderBookResponse,
    summary="Get current order book depth snapshot for a symbol",
)
def get_order_book(
    symbol: str,
    market_data_service: Annotated[MarketDataService, Depends(get_market_data_service)],
    depth: Annotated[int | None, Query(ge=1, le=200)] = None,
) -> OrderBookResponse:
    symbol_cfg = market_data_service.get_symbol_config(symbol)
    snapshot = market_data_service.get_order_book(symbol, depth=depth)
    return OrderBookResponse.from_domain(snapshot, symbol_cfg)


@router.get(
    "/market/quote/{symbol}",
    response_model=QuoteResponse,
    summary="Get best bid, best ask, and spread for a symbol",
)
def get_quote(
    symbol: str,
    market_data_service: Annotated[MarketDataService, Depends(get_market_data_service)],
) -> QuoteResponse:
    symbol_cfg = market_data_service.get_symbol_config(symbol)
    quote = market_data_service.get_quote(symbol)
    return QuoteResponse.from_domain(quote, symbol_cfg)
