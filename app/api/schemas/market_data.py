"""Pydantic schemas for order book, trades, and quote endpoints."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.api.schemas.orders import TradeResponse
from app.core.config import SymbolConfig
from app.domain.models import OrderBookSnapshot, PriceLevelSnapshot
from app.services.market_data_service import QuoteSnapshot


class SymbolInfoResponse(BaseModel):
    """Configured tradable symbol metadata."""

    symbol: str
    price_scale: int
    tick_size: int

    @classmethod
    def from_domain(cls, config: SymbolConfig) -> SymbolInfoResponse:
        return cls(
            symbol=config.symbol,
            price_scale=config.price_scale,
            tick_size=config.tick_size,
        )


class PriceLevelResponse(BaseModel):
    """Aggregated depth at a single price level."""

    price_ticks: int
    price: str
    total_quantity: int
    order_count: int

    @classmethod
    def from_domain(
        cls,
        level: PriceLevelSnapshot,
        symbol_config: SymbolConfig,
    ) -> PriceLevelResponse:
        return cls(
            price_ticks=level.price_ticks,
            price=str(symbol_config.ticks_to_decimal(level.price_ticks)),
            total_quantity=level.total_quantity,
            order_count=level.order_count,
        )


class OrderBookResponse(BaseModel):
    """Current order book depth snapshot for a symbol."""

    symbol: str
    price_scale: int
    tick_size: int
    bids: list[PriceLevelResponse]
    asks: list[PriceLevelResponse]
    best_bid_ticks: int | None
    best_ask_ticks: int | None
    spread_ticks: int | None
    sequence_number: int
    timestamp: datetime

    @classmethod
    def from_domain(
        cls,
        snapshot: OrderBookSnapshot,
        symbol_config: SymbolConfig,
    ) -> OrderBookResponse:
        return cls(
            symbol=snapshot.symbol,
            price_scale=symbol_config.price_scale,
            tick_size=symbol_config.tick_size,
            bids=[PriceLevelResponse.from_domain(lvl, symbol_config) for lvl in snapshot.bids],
            asks=[PriceLevelResponse.from_domain(lvl, symbol_config) for lvl in snapshot.asks],
            best_bid_ticks=snapshot.best_bid_ticks,
            best_ask_ticks=snapshot.best_ask_ticks,
            spread_ticks=snapshot.spread_ticks,
            sequence_number=snapshot.sequence_number,
            timestamp=snapshot.timestamp,
        )


class TradeHistoryResponse(BaseModel):
    """Paginated list of recent trades for a symbol."""

    symbol: str
    items: list[TradeResponse]
    limit: int
    offset: int
    count: int


class QuoteResponse(BaseModel):
    """Top-of-book quote with best bid, best ask, and spread."""

    symbol: str
    price_scale: int
    tick_size: int
    best_bid_ticks: int | None
    best_bid: str | None
    best_ask_ticks: int | None
    best_ask: str | None
    spread_ticks: int | None
    spread: str | None
    timestamp: datetime

    @classmethod
    def from_domain(cls, quote: QuoteSnapshot, symbol_config: SymbolConfig) -> QuoteResponse:
        best_bid = (
            str(symbol_config.ticks_to_decimal(quote.best_bid_ticks))
            if quote.best_bid_ticks is not None
            else None
        )
        best_ask = (
            str(symbol_config.ticks_to_decimal(quote.best_ask_ticks))
            if quote.best_ask_ticks is not None
            else None
        )
        spread = (
            str(symbol_config.format_tick_delta(quote.spread_ticks))
            if quote.spread_ticks is not None
            else None
        )
        return cls(
            symbol=quote.symbol,
            price_scale=symbol_config.price_scale,
            tick_size=symbol_config.tick_size,
            best_bid_ticks=quote.best_bid_ticks,
            best_bid=best_bid,
            best_ask_ticks=quote.best_ask_ticks,
            best_ask=best_ask,
            spread_ticks=quote.spread_ticks,
            spread=spread,
            timestamp=quote.timestamp,
        )
