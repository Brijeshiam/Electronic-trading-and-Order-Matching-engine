"""Single-symbol limit order book maintaining bid and ask sides."""

from __future__ import annotations

from datetime import datetime

from app.core.exceptions import InvalidOrderError, ValidationError
from app.domain.enums import OrderStatus, Side
from app.domain.models import Order, OrderBookSnapshot, utc_now
from app.engine.price_levels import BookSide


class OrderBook:
    """In-memory order book for a single tradable symbol."""

    def __init__(self, symbol: str) -> None:
        if not isinstance(symbol, str) or not symbol.strip():
            raise ValidationError("OrderBook symbol must be a non-empty string.")
        self._symbol = symbol
        self._bids = BookSide(Side.BUY)
        self._asks = BookSide(Side.SELL)
        self._active_orders: dict[str, Order] = {}

    @property
    def symbol(self) -> str:
        """Symbol managed by this order book."""
        return self._symbol

    @property
    def bids(self) -> BookSide:
        """Bid (BUY) side of the book."""
        return self._bids

    @property
    def asks(self) -> BookSide:
        """Ask (SELL) side of the book."""
        return self._asks

    def best_bid(self) -> int | None:
        """Highest resting bid price in ticks, or None."""
        return self._bids.best_price()

    def best_ask(self) -> int | None:
        """Lowest resting ask price in ticks, or None."""
        return self._asks.best_price()

    def get_active_order(self, order_id: str) -> Order | None:
        """Return an active resting order by ID, or None if not in the book."""
        return self._active_orders.get(order_id)

    def add_order(self, order: Order) -> None:
        """Place an active limit order onto the book."""
        if order.symbol != self._symbol:
            raise InvalidOrderError(
                f"Order symbol '{order.symbol}' does not match book symbol '{self._symbol}'."
            )
        if order.order_id in self._active_orders:
            raise InvalidOrderError(
                f"Order '{order.order_id}' is already active in the '{self._symbol}' book."
            )

        side_book = self._bids if order.side == Side.BUY else self._asks
        side_book.add_order(order)
        self._active_orders[order.order_id] = order

    def remove_order(self, order_id: str) -> Order | None:
        """Remove an active order from the book by order_id."""
        order = self._active_orders.pop(order_id, None)
        if order is None:
            return None
        side_book = self._bids if order.side == Side.BUY else self._asks
        side_book.remove_order(order)
        return order

    def peek_best_opposite(self, incoming_side: Side) -> Order | None:
        """Peek at the highest-priority resting order on the opposite side."""
        if incoming_side == Side.BUY:
            return self._asks.peek_best_order()
        return self._bids.peek_best_order()

    def apply_fill_to_best_opposite(
        self,
        incoming_side: Side,
        executed_qty: int,
        now: datetime,
    ) -> Order:
        """Apply a fill to the best opposite-side resting order and evict if filled."""
        opposite_book = self._asks if incoming_side == Side.BUY else self._bids
        resting = opposite_book.apply_fill_to_best(executed_qty, now)
        if resting.remaining_quantity == 0:
            self._active_orders.pop(resting.order_id, None)
        return resting

    def restore_fill_to_opposite(
        self,
        incoming_side: Side,
        order: Order,
        *,
        prev_remaining: int,
        prev_filled: int,
        prev_status: OrderStatus,
        prev_updated_at: datetime,
        was_evicted: bool,
    ) -> None:
        """Undo a fill on an opposite-side resting order during rollback."""
        opposite_book = self._asks if incoming_side == Side.BUY else self._bids
        opposite_book.restore_front_fill(
            order,
            prev_remaining=prev_remaining,
            prev_filled=prev_filled,
            prev_status=prev_status,
            prev_updated_at=prev_updated_at,
            was_evicted=was_evicted,
        )
        if was_evicted:
            self._active_orders[order.order_id] = order

    def restore_cancelled_order(self, order: Order) -> None:
        """Re-insert a cancelled order back into the active book during rollback."""
        side_book = self._bids if order.side == Side.BUY else self._asks
        side_book.restore_order_in_fifo(order)
        self._active_orders[order.order_id] = order

    def active_orders(self) -> list[Order]:
        """Return all active orders currently resting in the book."""
        return list(self._active_orders.values())

    def snapshot(
        self,
        depth: int | None = None,
        sequence_number: int = 0,
        timestamp: datetime | None = None,
    ) -> OrderBookSnapshot:
        """Build an immutable depth snapshot of bids and asks."""
        if depth is not None and (
            isinstance(depth, bool) or not isinstance(depth, int) or depth <= 0
        ):
            raise ValidationError(f"depth must be a positive integer or None, got {depth!r}.")
        return OrderBookSnapshot(
            symbol=self._symbol,
            bids=self._bids.level_snapshots(depth),
            asks=self._asks.level_snapshots(depth),
            sequence_number=sequence_number,
            timestamp=utc_now() if timestamp is None else timestamp,
        )
