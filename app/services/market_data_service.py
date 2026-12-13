"""Market data query service combining live book depth and persisted trades."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.exc import SQLAlchemyError

from app.core.config import SymbolConfig
from app.core.exceptions import PersistenceError, ValidationError
from app.domain.models import OrderBookSnapshot, Trade
from app.engine.matching_engine import MatchingEngine
from app.persistence.repositories import record_to_trade
from app.persistence.unit_of_work import SqlAlchemyUnitOfWork


@dataclass(frozen=True, slots=True)
class QuoteSnapshot:
    """Top-of-book quote for a symbol."""

    symbol: str
    best_bid_ticks: int | None
    best_ask_ticks: int | None
    spread_ticks: int | None
    timestamp: datetime


class MarketDataService:
    """Reads live order book depth from engine and historical trades from PostgreSQL."""

    def __init__(
        self,
        engine: MatchingEngine,
        uow_factory: Callable[[], SqlAlchemyUnitOfWork],
    ) -> None:
        self._engine = engine
        self._uow_factory = uow_factory

    def get_symbol_config(self, symbol: str) -> SymbolConfig:
        """Return SymbolConfig or raise InvalidSymbolError."""
        return self._engine.symbol_registry.get(symbol)

    def list_symbol_configs(self) -> list[SymbolConfig]:
        """Return all configured symbols sorted by symbol name."""
        registry = self._engine.symbol_registry
        return [registry.get(sym) for sym in registry.symbols()]

    def get_order_book(self, symbol: str, depth: int | None = None) -> OrderBookSnapshot:
        """Return live order book snapshot for symbol."""
        return self._engine.get_order_book(symbol, depth=depth)

    def get_quote(self, symbol: str) -> QuoteSnapshot:
        """Return current best bid, best ask, and spread for symbol."""
        book = self._engine.get_order_book(symbol, depth=1)
        return QuoteSnapshot(
            symbol=book.symbol,
            best_bid_ticks=book.best_bid_ticks,
            best_ask_ticks=book.best_ask_ticks,
            spread_ticks=book.spread_ticks,
            timestamp=book.timestamp,
        )

    def get_recent_trades(
        self,
        symbol: str,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Trade]:
        """Load persisted trades for symbol from PostgreSQL (newest first)."""
        self._engine.symbol_registry.get(symbol)
        if limit <= 0:
            raise ValidationError("limit must be positive.")
        if offset < 0:
            raise ValidationError("offset cannot be negative.")

        try:
            with self._uow_factory() as uow:
                records = uow.trades.list_by_symbol(symbol, limit=limit, offset=offset)
        except SQLAlchemyError as exc:
            raise PersistenceError("Failed to query trades from database.") from exc

        return [record_to_trade(record) for record in records]

    def check_database_health(self) -> bool:
        """Verify database connectivity via a lightweight query."""
        try:
            with self._uow_factory() as uow:
                uow.ping()
            return True
        except SQLAlchemyError:
            return False
