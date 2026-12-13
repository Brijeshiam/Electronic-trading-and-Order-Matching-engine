"""Unit tests for partial fills and multi-level execution."""

from app.domain.enums import OrderStatus, OrderType, Side
from app.domain.models import SubmitOrderCommand
from app.engine.matching_engine import MatchingEngine


class TestPartialFills:
    def test_incoming_order_consumes_multiple_price_levels_in_priority_order(self) -> None:
        engine = MatchingEngine()
        a1 = engine.submit_order(
            SubmitOrderCommand("s1", "ABC", Side.SELL, OrderType.LIMIT, 3, 10100)
        )
        a2 = engine.submit_order(
            SubmitOrderCommand("s2", "ABC", Side.SELL, OrderType.LIMIT, 4, 10200)
        )
        a3 = engine.submit_order(
            SubmitOrderCommand("s3", "ABC", Side.SELL, OrderType.LIMIT, 5, 10300)
        )

        buy = engine.submit_order(
            SubmitOrderCommand("b1", "ABC", Side.BUY, OrderType.LIMIT, 10, 10300)
        )
        assert buy.order.status == OrderStatus.FILLED
        assert buy.order.remaining_quantity == 0
        assert buy.order.executed_quantity == 10
        assert [(t.sell_order_id, t.price_ticks, t.quantity) for t in buy.trades] == [
            (a1.order.order_id, 10100, 3),
            (a2.order.order_id, 10200, 4),
            (a3.order.order_id, 10300, 3),
        ]

        assert engine.get_order(a1.order.order_id).status == OrderStatus.FILLED
        assert engine.get_order(a2.order.order_id).status == OrderStatus.FILLED
        a3_snap = engine.get_order(a3.order.order_id)
        assert a3_snap.status == OrderStatus.PARTIALLY_FILLED
        assert a3_snap.remaining_quantity == 2
        assert a3_snap.executed_quantity == 3

        book = engine.get_order_book("ABC")
        assert book.best_bid_ticks is None
        assert book.best_ask_ticks == 10300
        assert book.asks[0].total_quantity == 2

    def test_incoming_order_partially_filled_and_remainder_rests(self) -> None:
        engine = MatchingEngine()
        engine.submit_order(SubmitOrderCommand("s1", "ABC", Side.SELL, OrderType.LIMIT, 4, 10100))
        engine.submit_order(SubmitOrderCommand("s2", "ABC", Side.SELL, OrderType.LIMIT, 5, 10300))

        buy = engine.submit_order(
            SubmitOrderCommand("b1", "ABC", Side.BUY, OrderType.LIMIT, 10, 10200)
        )
        assert len(buy.trades) == 1
        assert buy.trades[0].quantity == 4
        assert buy.trades[0].price_ticks == 10100
        assert buy.order.status == OrderStatus.PARTIALLY_FILLED
        assert buy.order.remaining_quantity == 6
        assert buy.order.executed_quantity == 4

        book = engine.get_order_book("ABC")
        assert book.best_bid_ticks == 10200
        assert book.bids[0].total_quantity == 6
        assert book.best_ask_ticks == 10300
        assert book.asks[0].total_quantity == 5

    def test_resting_order_partially_filled_keeps_fifo_priority(self) -> None:
        engine = MatchingEngine()
        first = engine.submit_order(
            SubmitOrderCommand("s1", "ABC", Side.SELL, OrderType.LIMIT, 10, 10100)
        )
        second = engine.submit_order(
            SubmitOrderCommand("s2", "ABC", Side.SELL, OrderType.LIMIT, 10, 10100)
        )

        # Partially fill first order
        b1 = engine.submit_order(
            SubmitOrderCommand("b1", "ABC", Side.BUY, OrderType.LIMIT, 4, 10100)
        )
        assert b1.trades[0].sell_order_id == first.order.order_id
        assert engine.get_order(first.order.order_id).remaining_quantity == 6

        # Next buy must continue matching against the first order before the second
        b2 = engine.submit_order(
            SubmitOrderCommand("b2", "ABC", Side.BUY, OrderType.LIMIT, 8, 10100)
        )
        assert [(t.sell_order_id, t.quantity) for t in b2.trades] == [
            (first.order.order_id, 6),
            (second.order.order_id, 2),
        ]
        assert engine.get_order(first.order.order_id).status == OrderStatus.FILLED
        assert engine.get_order(second.order.order_id).remaining_quantity == 8
