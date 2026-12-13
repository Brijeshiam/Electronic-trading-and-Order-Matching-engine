"""Unit tests for order book structure, FIFO ordering, and price-time priority."""

from app.domain.enums import OrderStatus, OrderType, Side
from app.domain.models import SubmitOrderCommand
from app.engine.matching_engine import MatchingEngine


class TestOrderBookAndPriceTimePriority:
    def test_non_crossing_limit_orders_rest_and_aggregate_by_level(self) -> None:
        engine = MatchingEngine()

        r1 = engine.submit_order(
            SubmitOrderCommand("t1", "ABC", Side.BUY, OrderType.LIMIT, 10, 10000)
        )
        r2 = engine.submit_order(
            SubmitOrderCommand("t2", "ABC", Side.BUY, OrderType.LIMIT, 5, 10000)
        )
        r3 = engine.submit_order(
            SubmitOrderCommand("t3", "ABC", Side.BUY, OrderType.LIMIT, 8, 10050)
        )
        r4 = engine.submit_order(
            SubmitOrderCommand("t4", "ABC", Side.SELL, OrderType.LIMIT, 7, 10100)
        )
        r5 = engine.submit_order(
            SubmitOrderCommand("t5", "ABC", Side.SELL, OrderType.LIMIT, 12, 10200)
        )

        for res in (r1, r2, r3, r4, r5):
            assert res.trades == ()
            assert res.order.status == OrderStatus.OPEN

        book = engine.get_order_book("ABC")
        assert book.best_bid_ticks == 10050
        assert book.best_ask_ticks == 10100
        assert book.spread_ticks == 50
        assert [(lvl.price_ticks, lvl.total_quantity, lvl.order_count) for lvl in book.bids] == [
            (10050, 8, 1),
            (10000, 15, 2),
        ]
        assert [(lvl.price_ticks, lvl.total_quantity, lvl.order_count) for lvl in book.asks] == [
            (10100, 7, 1),
            (10200, 12, 1),
        ]

        depth1 = engine.get_order_book("ABC", depth=1)
        assert len(depth1.bids) == 1
        assert len(depth1.asks) == 1

    def test_removing_one_order_keeps_other_orders_at_same_price(self) -> None:
        engine = MatchingEngine()
        r1 = engine.submit_order(
            SubmitOrderCommand("t1", "ABC", Side.BUY, OrderType.LIMIT, 10, 10000)
        )
        r2 = engine.submit_order(
            SubmitOrderCommand("t2", "ABC", Side.BUY, OrderType.LIMIT, 20, 10000)
        )

        cancel = engine.cancel_order(r1.order.order_id, "t1")
        assert cancel.cancelled is True

        book = engine.get_order_book("ABC")
        assert book.best_bid_ticks == 10000
        assert [(lvl.price_ticks, lvl.total_quantity, lvl.order_count) for lvl in book.bids] == [
            (10000, 20, 1)
        ]

        sell = engine.submit_order(
            SubmitOrderCommand("t3", "ABC", Side.SELL, OrderType.LIMIT, 5, 10000)
        )
        assert len(sell.trades) == 1
        assert sell.trades[0].buy_order_id == r2.order.order_id

    def test_buy_limit_matches_at_resting_ask_price_when_equal_or_above(self) -> None:
        engine = MatchingEngine()
        ask_equal = engine.submit_order(
            SubmitOrderCommand("seller-1", "ABC", Side.SELL, OrderType.LIMIT, 4, 10100)
        )
        buy_equal = engine.submit_order(
            SubmitOrderCommand("buyer-1", "ABC", Side.BUY, OrderType.LIMIT, 4, 10100)
        )
        assert len(buy_equal.trades) == 1
        assert buy_equal.trades[0].price_ticks == 10100
        assert buy_equal.trades[0].sell_order_id == ask_equal.order.order_id
        assert buy_equal.order.status == OrderStatus.FILLED

        ask_low = engine.submit_order(
            SubmitOrderCommand("seller-2", "ABC", Side.SELL, OrderType.LIMIT, 4, 10100)
        )
        buy_higher = engine.submit_order(
            SubmitOrderCommand("buyer-2", "ABC", Side.BUY, OrderType.LIMIT, 4, 10250)
        )
        assert len(buy_higher.trades) == 1
        assert buy_higher.trades[0].price_ticks == 10100
        assert buy_higher.trades[0].sell_order_id == ask_low.order.order_id

    def test_sell_limit_matches_at_resting_bid_price_when_equal_or_below(self) -> None:
        engine = MatchingEngine()
        bid_equal = engine.submit_order(
            SubmitOrderCommand("buyer-1", "ABC", Side.BUY, OrderType.LIMIT, 5, 10000)
        )
        sell_equal = engine.submit_order(
            SubmitOrderCommand("seller-1", "ABC", Side.SELL, OrderType.LIMIT, 5, 10000)
        )
        assert len(sell_equal.trades) == 1
        assert sell_equal.trades[0].price_ticks == 10000
        assert sell_equal.trades[0].buy_order_id == bid_equal.order.order_id

        bid_high = engine.submit_order(
            SubmitOrderCommand("buyer-2", "ABC", Side.BUY, OrderType.LIMIT, 5, 10050)
        )
        sell_lower = engine.submit_order(
            SubmitOrderCommand("seller-2", "ABC", Side.SELL, OrderType.LIMIT, 5, 9900)
        )
        assert len(sell_lower.trades) == 1
        assert sell_lower.trades[0].price_ticks == 10050
        assert sell_lower.trades[0].buy_order_id == bid_high.order.order_id

    def test_fifo_at_same_price_older_order_fills_first(self) -> None:
        engine = MatchingEngine()
        first = engine.submit_order(
            SubmitOrderCommand("seller-1", "ABC", Side.SELL, OrderType.LIMIT, 5, 10100)
        )
        second = engine.submit_order(
            SubmitOrderCommand("seller-2", "ABC", Side.SELL, OrderType.LIMIT, 5, 10100)
        )

        buy = engine.submit_order(
            SubmitOrderCommand("buyer-1", "ABC", Side.BUY, OrderType.LIMIT, 7, 10100)
        )
        assert len(buy.trades) == 2
        assert buy.trades[0].sell_order_id == first.order.order_id
        assert buy.trades[0].quantity == 5
        assert buy.trades[1].sell_order_id == second.order.order_id
        assert buy.trades[1].quantity == 2

        assert engine.get_order(first.order.order_id).status == OrderStatus.FILLED
        second_snap = engine.get_order(second.order.order_id)
        assert second_snap.status == OrderStatus.PARTIALLY_FILLED
        assert second_snap.remaining_quantity == 3

    def test_better_priced_order_fills_before_worse_priced_order(self) -> None:
        engine = MatchingEngine()
        worse_ask = engine.submit_order(
            SubmitOrderCommand("s1", "ABC", Side.SELL, OrderType.LIMIT, 5, 10200)
        )
        better_ask = engine.submit_order(
            SubmitOrderCommand("s2", "ABC", Side.SELL, OrderType.LIMIT, 5, 10100)
        )

        buy = engine.submit_order(
            SubmitOrderCommand("b1", "ABC", Side.BUY, OrderType.LIMIT, 5, 10200)
        )
        assert len(buy.trades) == 1
        assert buy.trades[0].sell_order_id == better_ask.order.order_id
        assert buy.trades[0].price_ticks == 10100
        assert engine.get_order(worse_ask.order.order_id).status == OrderStatus.OPEN

        worse_bid = engine.submit_order(
            SubmitOrderCommand("b2", "ABC", Side.BUY, OrderType.LIMIT, 5, 9900)
        )
        better_bid = engine.submit_order(
            SubmitOrderCommand("b3", "ABC", Side.BUY, OrderType.LIMIT, 5, 10000)
        )
        sell = engine.submit_order(
            SubmitOrderCommand("s3", "ABC", Side.SELL, OrderType.LIMIT, 5, 9900)
        )
        assert len(sell.trades) == 1
        assert sell.trades[0].buy_order_id == better_bid.order.order_id
        assert sell.trades[0].price_ticks == 10000
        assert engine.get_order(worse_bid.order.order_id).status == OrderStatus.OPEN

    def test_symbols_do_not_cross_match(self) -> None:
        engine = MatchingEngine()
        engine.submit_order(SubmitOrderCommand("s1", "ABC", Side.SELL, OrderType.LIMIT, 10, 10000))
        buy_xyz = engine.submit_order(
            SubmitOrderCommand("b1", "XYZ", Side.BUY, OrderType.LIMIT, 10, 10500)
        )
        assert buy_xyz.trades == ()
        assert buy_xyz.order.status == OrderStatus.OPEN
        assert engine.get_order_book("ABC").best_ask_ticks == 10000
        assert engine.get_order_book("XYZ").best_bid_ticks == 10500
