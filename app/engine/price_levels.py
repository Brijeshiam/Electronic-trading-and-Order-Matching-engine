"""Price-level data structures for maintaining FIFO order queues per price."""

from __future__ import annotations

import heapq
from collections import deque
from datetime import datetime

from app.core.exceptions import InvalidOrderError, InvalidQuantityError
from app.domain.enums import OrderStatus, Side
from app.domain.models import Order, PriceLevelSnapshot


class BookSide:
    """One side (BUY bids or SELL asks) of a single symbol's order book.

    Maintains:
    - ``_levels``: mapping from ``price_ticks`` to a FIFO ``deque[Order]``.
    - ``_level_totals``: cached sum of ``remaining_quantity`` at each price level.
    - ``_heap``: min-heap of ``+price_ticks`` for asks or ``-price_ticks`` for bids,
      with lazy deletion of emptied price levels.
    """

    def __init__(self, side: Side) -> None:
        self._side = side
        self._is_bids = side == Side.BUY
        self._levels: dict[int, deque[Order]] = {}
        self._level_totals: dict[int, int] = {}
        self._heap: list[int] = []

    @property
    def side(self) -> Side:
        """Side represented by this book side (BUY or SELL)."""
        return self._side

    def __len__(self) -> int:
        return sum(len(queue) for queue in self._levels.values())

    def is_empty(self) -> bool:
        """Return True if no active orders rest on this side."""
        return not self._levels

    def best_price(self) -> int | None:
        """Return the best active price in ticks, or None if empty."""
        while self._heap:
            raw = self._heap[0]
            price = -raw if self._is_bids else raw
            queue = self._levels.get(price)
            if queue:
                return price
            heapq.heappop(self._heap)
        return None

    def peek_best_order(self) -> Order | None:
        """Return the earliest resting order at the best price without removing it."""
        price = self.best_price()
        if price is None:
            return None
        return self._levels[price][0]

    def add_order(self, order: Order) -> None:
        """Add an active limit order to the back of its price-level FIFO queue."""
        if order.side != self._side:
            raise InvalidOrderError(
                f"Cannot add {order.side.value} order to {self._side.value} book side."
            )
        if order.limit_price_ticks is None:
            raise InvalidOrderError("Only limit orders with a price can rest on the book.")
        if not order.is_active:
            raise InvalidOrderError(
                f"Only active orders can rest on the book; got status={order.status.value}."
            )

        price = order.limit_price_ticks
        queue = self._levels.get(price)
        if queue is None:
            queue = deque()
            self._levels[price] = queue
            self._level_totals[price] = 0
            heapq.heappush(self._heap, -price if self._is_bids else price)

        queue.append(order)
        self._level_totals[price] += order.remaining_quantity

    def remove_order(self, order: Order) -> bool:
        """Remove a resting order from its price level (e.g., on cancellation).

        Returns True if the order was present and removed, False otherwise.
        """
        if order.limit_price_ticks is None:
            return False
        price = order.limit_price_ticks
        queue = self._levels.get(price)
        if not queue:
            return False

        for idx, queued in enumerate(queue):
            if queued.order_id == order.order_id:
                del queue[idx]
                self._level_totals[price] -= queued.remaining_quantity
                if not queue:
                    del self._levels[price]
                    del self._level_totals[price]
                return True
        return False

    def apply_fill_to_best(self, executed_qty: int, now: datetime) -> Order:
        """Apply an execution to the earliest order at the best price level.

        Removes the resting order and cleans up an empty price level if fully filled.
        """
        if isinstance(executed_qty, bool) or not isinstance(executed_qty, int) or executed_qty <= 0:
            raise InvalidQuantityError(f"executed_qty must be positive, got {executed_qty}.")

        price = self.best_price()
        if price is None:
            raise InvalidOrderError(f"No resting orders available on {self._side.value} side.")

        queue = self._levels[price]
        resting = queue[0]
        if executed_qty > resting.remaining_quantity:
            raise InvalidQuantityError(
                f"executed_qty ({executed_qty}) exceeds resting remaining_quantity "
                f"({resting.remaining_quantity})."
            )

        resting.remaining_quantity -= executed_qty
        assert resting.filled_quantity is not None
        resting.filled_quantity += executed_qty
        resting.updated_at = now
        resting.status = (
            OrderStatus.FILLED if resting.remaining_quantity == 0 else OrderStatus.PARTIALLY_FILLED
        )
        self._level_totals[price] -= executed_qty

        if resting.remaining_quantity == 0:
            queue.popleft()
            if not queue:
                del self._levels[price]
                del self._level_totals[price]

        return resting

    def level_snapshots(self, depth: int | None = None) -> tuple[PriceLevelSnapshot, ...]:
        """Return sorted price-level snapshots with aggregated quantities."""
        prices = sorted(self._levels.keys(), reverse=self._is_bids)
        if depth is not None:
            prices = prices[:depth]
        return tuple(
            PriceLevelSnapshot(
                price_ticks=price,
                total_quantity=self._level_totals[price],
                order_count=len(self._levels[price]),
            )
            for price in prices
        )

    def iter_orders(self) -> list[Order]:
        """Return active orders ordered by price priority then FIFO insertion order."""
        orders: list[Order] = []
        for price in sorted(self._levels.keys(), reverse=self._is_bids):
            orders.extend(self._levels[price])
        return orders

    def level_orders_at(self, price_ticks: int) -> tuple[Order, ...]:
        """Return the FIFO tuple of orders resting at a specific price level."""
        queue = self._levels.get(price_ticks)
        return tuple(queue) if queue else ()

    def restore_front_fill(
        self,
        order: Order,
        *,
        prev_remaining: int,
        prev_filled: int,
        prev_status: OrderStatus,
        prev_updated_at: datetime,
        was_evicted: bool,
    ) -> None:
        """Undo a fill applied to the front of a price level during rollback."""
        assert order.limit_price_ticks is not None
        price = order.limit_price_ticks
        delta = prev_remaining - order.remaining_quantity

        order.remaining_quantity = prev_remaining
        order.filled_quantity = prev_filled
        order.status = prev_status
        order.updated_at = prev_updated_at

        if was_evicted:
            queue = self._levels.get(price)
            if queue is None:
                queue = deque()
                self._levels[price] = queue
                self._level_totals[price] = 0
                heapq.heappush(self._heap, -price if self._is_bids else price)
            queue.appendleft(order)
            self._level_totals[price] += prev_remaining
        else:
            self._level_totals[price] += delta

    def restore_order_in_fifo(self, order: Order) -> None:
        """Re-insert an order into its price level preserving ascending sequence_number."""
        assert order.limit_price_ticks is not None
        price = order.limit_price_ticks
        queue = self._levels.get(price)
        if queue is None:
            queue = deque([order])
            self._levels[price] = queue
            self._level_totals[price] = order.remaining_quantity
            heapq.heappush(self._heap, -price if self._is_bids else price)
            return

        inserted = False
        rebuilt: deque[Order] = deque()
        for existing in queue:
            if not inserted and order.sequence_number < existing.sequence_number:
                rebuilt.append(order)
                inserted = True
            rebuilt.append(existing)
        if not inserted:
            rebuilt.append(order)
        self._levels[price] = rebuilt
        self._level_totals[price] += order.remaining_quantity
