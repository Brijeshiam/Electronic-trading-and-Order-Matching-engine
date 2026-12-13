"""Framework-independent price-time priority matching engine."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from datetime import datetime
from threading import RLock
from uuid import uuid4

from app.core.config import DEFAULT_SYMBOLS, SymbolRegistry
from app.core.exceptions import (
    InvalidOrderError,
    OrderNotFoundError,
    ValidationError,
)
from app.domain.enums import ACTIVE_ORDER_STATUSES, OrderStatus, OrderType, Side, TimeInForce
from app.domain.events import CancellationResult, OrderResult
from app.domain.models import (
    Order,
    OrderBookSnapshot,
    OrderSnapshot,
    SubmitOrderCommand,
    Trade,
    utc_now,
    validate_order_command,
)
from app.engine.order_book import OrderBook


class MatchingEngine:
    """Single-process, thread-safe price-time priority order matching engine.

    Maintains separate order books per symbol, processes commands atomically
    under an internal re-entrant lock, and emits trades executed at the
    resting order's limit price.
    """

    def __init__(
        self,
        symbol_registry: SymbolRegistry = DEFAULT_SYMBOLS,
        clock: Callable[[], datetime] = utc_now,
        max_trades_per_symbol: int | None = None,
    ) -> None:
        if max_trades_per_symbol is not None and (
            isinstance(max_trades_per_symbol, bool)
            or not isinstance(max_trades_per_symbol, int)
            or max_trades_per_symbol <= 0
        ):
            raise ValidationError("max_trades_per_symbol must be a positive integer or None.")

        self._symbol_registry = symbol_registry
        self._clock = clock
        self._max_trades_per_symbol = max_trades_per_symbol
        self._lock = RLock()

        self._books: dict[str, OrderBook] = {
            symbol: OrderBook(symbol) for symbol in symbol_registry.symbols()
        }
        self._orders: dict[str, Order] = {}
        self._trades_by_symbol: dict[str, deque[Trade]] = {
            symbol: deque(maxlen=max_trades_per_symbol) for symbol in symbol_registry.symbols()
        }
        self._order_sequence = 0
        self._trade_sequence = 0

    @property
    def symbol_registry(self) -> SymbolRegistry:
        """Configured symbol registry for this engine."""
        return self._symbol_registry

    @property
    def last_order_sequence(self) -> int:
        """Most recently assigned order sequence number."""
        with self._lock:
            return self._order_sequence

    @property
    def last_trade_sequence(self) -> int:
        """Most recently assigned trade sequence number."""
        with self._lock:
            return self._trade_sequence

    def submit_order(self, order_command: SubmitOrderCommand) -> OrderResult:
        """Validate, match, and (if GTC limit remainder) rest an incoming order."""
        result, _, _ = self.submit_order_transactional(order_command)
        return result

    def submit_order_transactional(
        self,
        order_command: SubmitOrderCommand,
    ) -> tuple[OrderResult, tuple[OrderSnapshot, ...], Callable[[], None]]:
        """Submit an order and return (result, modified_resting_orders, rollback_fn).

        Intended for single-process service layers that persist the outcome to a
        database and need to undo the in-memory mutation if persistence fails.
        """
        if not isinstance(order_command, SubmitOrderCommand):
            raise InvalidOrderError("order_command must be a SubmitOrderCommand instance.")

        validate_order_command(order_command, self._symbol_registry)

        with self._lock:
            order_id = order_command.order_id or f"ord-{uuid4().hex}"
            if order_id in self._orders:
                raise InvalidOrderError(f"Duplicate order_id '{order_id}'.")

            prev_order_seq = self._order_sequence
            prev_trade_seq = self._trade_sequence
            now = self._clock()
            self._order_sequence += 1
            assert order_command.time_in_force is not None
            incoming = Order(
                order_id=order_id,
                trader_id=order_command.trader_id,
                symbol=order_command.symbol,
                side=order_command.side,
                order_type=order_command.order_type,
                quantity=order_command.quantity,
                remaining_quantity=order_command.quantity,
                limit_price_ticks=order_command.limit_price_ticks,
                status=OrderStatus.OPEN,
                time_in_force=order_command.time_in_force,
                sequence_number=self._order_sequence,
                created_at=now,
                updated_at=now,
                filled_quantity=0,
            )

            book = self._books[incoming.symbol]
            trades_created, fill_undo_log = self._match_incoming_order(incoming, book, now)

            rested_in_book = False
            if incoming.remaining_quantity > 0:
                if (
                    incoming.order_type == OrderType.LIMIT
                    and incoming.time_in_force == TimeInForce.GTC
                ):
                    book.add_order(incoming)
                    rested_in_book = True
                else:
                    # Market orders (and any non-GTC remainder) never rest on the book.
                    incoming.remaining_quantity = 0
                    incoming.status = OrderStatus.CANCELLED
                    incoming.updated_at = now

            self._orders[incoming.order_id] = incoming
            result = OrderResult(
                order=incoming.to_snapshot(),
                trades=tuple(trades_created),
                accepted=True,
            )

            modified_orders: dict[str, Order] = {}
            for resting, *_ in fill_undo_log:
                modified_orders[resting.order_id] = resting
            modified_snapshots = tuple(o.to_snapshot() for o in modified_orders.values())

            def rollback() -> None:
                with self._lock:
                    if rested_in_book:
                        book.remove_order(incoming.order_id)
                    self._orders.pop(incoming.order_id, None)
                    trade_queue = self._trades_by_symbol[incoming.symbol]
                    for _ in trades_created:
                        if trade_queue:
                            trade_queue.pop()
                    for (
                        resting,
                        prev_remaining,
                        prev_filled,
                        prev_status,
                        prev_updated_at,
                        was_evicted,
                    ) in reversed(fill_undo_log):
                        book.restore_fill_to_opposite(
                            incoming.side,
                            resting,
                            prev_remaining=prev_remaining,
                            prev_filled=prev_filled,
                            prev_status=prev_status,
                            prev_updated_at=prev_updated_at,
                            was_evicted=was_evicted,
                        )
                    self._order_sequence = prev_order_seq
                    self._trade_sequence = prev_trade_seq

            return result, modified_snapshots, rollback

    def _match_incoming_order(
        self,
        incoming: Order,
        book: OrderBook,
        now: datetime,
    ) -> tuple[list[Trade], list[tuple[Order, int, int, OrderStatus, datetime, bool]]]:
        trades_created: list[Trade] = []
        fill_undo_log: list[tuple[Order, int, int, OrderStatus, datetime, bool]] = []

        while incoming.remaining_quantity > 0:
            resting = book.peek_best_opposite(incoming.side)
            if resting is None:
                break

            if not self._prices_cross(incoming, resting):
                break

            assert resting.limit_price_ticks is not None
            assert resting.filled_quantity is not None
            prev_remaining = resting.remaining_quantity
            prev_filled = resting.filled_quantity
            prev_status = resting.status
            prev_updated_at = resting.updated_at

            exec_qty = min(incoming.remaining_quantity, resting.remaining_quantity)
            exec_price = resting.limit_price_ticks

            self._trade_sequence += 1
            buy_order_id = incoming.order_id if incoming.side == Side.BUY else resting.order_id
            sell_order_id = resting.order_id if incoming.side == Side.BUY else incoming.order_id
            trade = Trade(
                trade_id=f"trd-{uuid4().hex}",
                symbol=incoming.symbol,
                buy_order_id=buy_order_id,
                sell_order_id=sell_order_id,
                price_ticks=exec_price,
                quantity=exec_qty,
                sequence_number=self._trade_sequence,
                executed_at=now,
            )

            book.apply_fill_to_best_opposite(incoming.side, exec_qty, now)
            was_evicted = resting.remaining_quantity == 0
            fill_undo_log.append(
                (resting, prev_remaining, prev_filled, prev_status, prev_updated_at, was_evicted)
            )

            incoming.remaining_quantity -= exec_qty
            assert incoming.filled_quantity is not None
            incoming.filled_quantity += exec_qty
            incoming.updated_at = now
            incoming.status = (
                OrderStatus.FILLED
                if incoming.remaining_quantity == 0
                else OrderStatus.PARTIALLY_FILLED
            )

            trades_created.append(trade)
            self._trades_by_symbol[incoming.symbol].append(trade)

        return trades_created, fill_undo_log

    @staticmethod
    def _prices_cross(incoming: Order, resting: Order) -> bool:
        if incoming.order_type == OrderType.MARKET:
            return True
        assert incoming.limit_price_ticks is not None
        assert resting.limit_price_ticks is not None
        if incoming.side == Side.BUY:
            return incoming.limit_price_ticks >= resting.limit_price_ticks
        return incoming.limit_price_ticks <= resting.limit_price_ticks

    def cancel_order(self, order_id: str, trader_id: str) -> CancellationResult:
        """Cancel an eligible active order owned by trader_id."""
        result, _ = self.cancel_order_transactional(order_id, trader_id)
        return result

    def cancel_order_transactional(
        self,
        order_id: str,
        trader_id: str,
    ) -> tuple[CancellationResult, Callable[[], None]]:
        """Cancel an eligible active order and return (result, rollback_fn)."""
        if not isinstance(order_id, str) or not order_id.strip():
            raise ValidationError("order_id must be a non-empty string.")
        if not isinstance(trader_id, str) or not trader_id.strip():
            raise ValidationError("trader_id must be a non-empty string.")

        def noop() -> None:
            return None

        with self._lock:
            order = self._orders.get(order_id)
            if order is None:
                return (
                    CancellationResult(
                        order_id=order_id,
                        symbol=None,
                        cancelled=False,
                        cancelled_quantity=0,
                        order=None,
                        reason=f"Order '{order_id}' was not found.",
                    ),
                    noop,
                )

            if order.trader_id != trader_id:
                return (
                    CancellationResult(
                        order_id=order_id,
                        symbol=order.symbol,
                        cancelled=False,
                        cancelled_quantity=0,
                        order=order.to_snapshot(),
                        reason=(
                            f"Trader '{trader_id}' is not authorized to cancel order '{order_id}'."
                        ),
                    ),
                    noop,
                )

            if order.status not in ACTIVE_ORDER_STATUSES or order.remaining_quantity == 0:
                return (
                    CancellationResult(
                        order_id=order_id,
                        symbol=order.symbol,
                        cancelled=False,
                        cancelled_quantity=0,
                        order=order.to_snapshot(),
                        reason=(
                            f"Order '{order_id}' cannot be cancelled in status "
                            f"{order.status.value}."
                        ),
                    ),
                    noop,
                )

            book = self._books[order.symbol]
            removed = book.remove_order(order_id)
            if removed is None:
                return (
                    CancellationResult(
                        order_id=order_id,
                        symbol=order.symbol,
                        cancelled=False,
                        cancelled_quantity=0,
                        order=order.to_snapshot(),
                        reason=f"Order '{order_id}' is not active in the order book.",
                    ),
                    noop,
                )

            prev_remaining = order.remaining_quantity
            prev_status = order.status
            prev_updated_at = order.updated_at

            cancelled_qty = order.remaining_quantity
            order.remaining_quantity = 0
            order.status = OrderStatus.CANCELLED
            order.updated_at = self._clock()

            def rollback() -> None:
                with self._lock:
                    order.remaining_quantity = prev_remaining
                    order.status = prev_status
                    order.updated_at = prev_updated_at
                    book.restore_cancelled_order(order)

            return (
                CancellationResult(
                    order_id=order.order_id,
                    symbol=order.symbol,
                    cancelled=True,
                    cancelled_quantity=cancelled_qty,
                    order=order.to_snapshot(),
                    reason=None,
                ),
                rollback,
            )

    def get_order_book(self, symbol: str, depth: int | None = None) -> OrderBookSnapshot:
        """Return a snapshot of the order book for symbol."""
        self._symbol_registry.get(symbol)
        with self._lock:
            return self._books[symbol].snapshot(
                depth=depth,
                sequence_number=self._order_sequence,
                timestamp=self._clock(),
            )

    def get_order(self, order_id: str) -> OrderSnapshot:
        """Return an immutable snapshot of an order by ID or raise OrderNotFoundError."""
        if not isinstance(order_id, str) or not order_id.strip():
            raise ValidationError("order_id must be a non-empty string.")
        with self._lock:
            order = self._orders.get(order_id)
            if order is None:
                raise OrderNotFoundError(f"Order '{order_id}' was not found.")
            return order.to_snapshot()

    def get_recent_trades(self, symbol: str, limit: int = 100) -> list[Trade]:
        """Return up to ``limit`` most recent trades for symbol (newest first)."""
        self._symbol_registry.get(symbol)
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValidationError(f"limit must be a positive integer, got {limit!r}.")
        with self._lock:
            trades = list(self._trades_by_symbol[symbol])
            if limit < len(trades):
                trades = trades[-limit:]
            trades.reverse()
            return trades

    def list_orders(
        self,
        *,
        trader_id: str | None = None,
        symbol: str | None = None,
        limit: int = 100,
    ) -> list[OrderSnapshot]:
        """Return recent orders optionally filtered by trader_id and symbol (newest first)."""
        if symbol is not None:
            self._symbol_registry.get(symbol)
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValidationError(f"limit must be a positive integer, got {limit!r}.")

        with self._lock:
            matches = [
                order.to_snapshot()
                for order in self._orders.values()
                if (trader_id is None or order.trader_id == trader_id)
                and (symbol is None or order.symbol == symbol)
            ]
            matches.sort(key=lambda o: o.sequence_number, reverse=True)
            return matches[:limit]

    def restore_active_order(self, order: Order) -> None:
        """Restore a persisted active order directly into the book during startup recovery.

        Maintains FIFO order by ``sequence_number`` and rejects crossed resting state.
        """
        if not order.is_active:
            raise InvalidOrderError(
                f"Only active orders can be restored to the book; got {order.status.value}."
            )
        self._symbol_registry.get(order.symbol).validate_price_ticks(order.limit_price_ticks)
        assert order.limit_price_ticks is not None
        with self._lock:
            if order.order_id in self._orders:
                raise InvalidOrderError(f"Order '{order.order_id}' already exists in engine.")
            book = self._books[order.symbol]
            if order.side == Side.BUY:
                best_ask = book.best_ask()
                if best_ask is not None and order.limit_price_ticks >= best_ask:
                    raise InvalidOrderError(
                        f"Cannot restore crossed BUY order '{order.order_id}' "
                        f"({order.limit_price_ticks} >= best ask {best_ask})."
                    )
            else:
                best_bid = book.best_bid()
                if best_bid is not None and order.limit_price_ticks <= best_bid:
                    raise InvalidOrderError(
                        f"Cannot restore crossed SELL order '{order.order_id}' "
                        f"({order.limit_price_ticks} <= best bid {best_bid})."
                    )

            book.restore_cancelled_order(order)
            self._orders[order.order_id] = order
            if order.sequence_number > self._order_sequence:
                self._order_sequence = order.sequence_number

    def set_sequence_watermarks(self, *, order_sequence: int, trade_sequence: int) -> None:
        """Advance internal sequence counters after loading persisted state."""
        if order_sequence < 0 or trade_sequence < 0:
            raise ValidationError("Sequence watermarks must be non-negative.")
        with self._lock:
            self._order_sequence = max(self._order_sequence, order_sequence)
            self._trade_sequence = max(self._trade_sequence, trade_sequence)

    def get_internal_book(self, symbol: str) -> OrderBook:
        """Expose internal OrderBook for invariant testing only."""
        self._symbol_registry.get(symbol)
        return self._books[symbol]
