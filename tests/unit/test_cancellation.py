"""Unit tests for order cancellation rules."""

from app.domain.enums import OrderStatus, OrderType, Side
from app.domain.models import SubmitOrderCommand
from app.engine.matching_engine import MatchingEngine


class TestCancellation:
    def test_cancel_open_limit_order(self) -> None:
        engine = MatchingEngine()
        placed = engine.submit_order(
            SubmitOrderCommand("trader-1", "ABC", Side.SELL, OrderType.LIMIT, 10, 10100)
        )

        res = engine.cancel_order(placed.order.order_id, "trader-1")
        assert res.cancelled is True
        assert res.cancelled_quantity == 10
        assert res.symbol == "ABC"
        assert res.order is not None
        assert res.order.status == OrderStatus.CANCELLED
        assert res.order.remaining_quantity == 0
        assert res.order.executed_quantity == 0

        assert engine.get_order_book("ABC").asks == ()

        # Cancelled order must never match later
        buy = engine.submit_order(
            SubmitOrderCommand("trader-2", "ABC", Side.BUY, OrderType.LIMIT, 10, 10100)
        )
        assert buy.trades == ()

    def test_cancel_partially_filled_limit_order_preserves_executed_qty(self) -> None:
        engine = MatchingEngine()
        sell = engine.submit_order(
            SubmitOrderCommand("seller-1", "ABC", Side.SELL, OrderType.LIMIT, 10, 10100)
        )
        buy = engine.submit_order(
            SubmitOrderCommand("buyer-1", "ABC", Side.BUY, OrderType.LIMIT, 4, 10100)
        )
        assert len(buy.trades) == 1

        cancel = engine.cancel_order(sell.order.order_id, "seller-1")
        assert cancel.cancelled is True
        assert cancel.cancelled_quantity == 6
        assert cancel.order is not None
        assert cancel.order.status == OrderStatus.CANCELLED
        assert cancel.order.remaining_quantity == 0
        assert cancel.order.executed_quantity == 4

        # Prior trade remains untouched
        trades = engine.get_recent_trades("ABC")
        assert len(trades) == 1
        assert trades[0].quantity == 4

        # Remaining cancelled quantity cannot be matched later
        buy2 = engine.submit_order(
            SubmitOrderCommand("buyer-2", "ABC", Side.BUY, OrderType.LIMIT, 6, 10100)
        )
        assert buy2.trades == ()

    def test_cannot_cancel_filled_or_already_cancelled_order(self) -> None:
        engine = MatchingEngine()
        sell = engine.submit_order(
            SubmitOrderCommand("seller-1", "ABC", Side.SELL, OrderType.LIMIT, 5, 10100)
        )
        engine.submit_order(
            SubmitOrderCommand("buyer-1", "ABC", Side.BUY, OrderType.LIMIT, 5, 10100)
        )

        filled_cancel = engine.cancel_order(sell.order.order_id, "seller-1")
        assert filled_cancel.cancelled is False
        assert filled_cancel.cancelled_quantity == 0
        assert filled_cancel.reason is not None
        assert "FILLED" in filled_cancel.reason

        open_order = engine.submit_order(
            SubmitOrderCommand("seller-1", "ABC", Side.SELL, OrderType.LIMIT, 5, 10200)
        )
        first_cancel = engine.cancel_order(open_order.order.order_id, "seller-1")
        assert first_cancel.cancelled is True

        second_cancel = engine.cancel_order(open_order.order.order_id, "seller-1")
        assert second_cancel.cancelled is False
        assert second_cancel.reason is not None
        assert "CANCELLED" in second_cancel.reason

    def test_non_owner_cannot_cancel_order(self) -> None:
        engine = MatchingEngine()
        order = engine.submit_order(
            SubmitOrderCommand("owner-1", "ABC", Side.BUY, OrderType.LIMIT, 10, 10000)
        )

        unauthorized = engine.cancel_order(order.order.order_id, "other-trader")
        assert unauthorized.cancelled is False
        assert unauthorized.cancelled_quantity == 0
        assert unauthorized.reason is not None
        assert "not authorized" in unauthorized.reason

        # Order remains open on the book
        snap = engine.get_order(order.order.order_id)
        assert snap.status == OrderStatus.OPEN
        assert snap.remaining_quantity == 10
        assert engine.get_order_book("ABC").best_bid_ticks == 10000

    def test_cancel_unknown_order_returns_clear_not_found_result(self) -> None:
        engine = MatchingEngine()
        res = engine.cancel_order("unknown-id", "trader-1")
        assert res.cancelled is False
        assert res.symbol is None
        assert res.order is None
        assert res.reason is not None
        assert "not found" in res.reason.lower()
