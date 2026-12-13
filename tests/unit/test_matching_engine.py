"""Unit tests for market orders, order queries, trade history, and engine isolation."""

import ast
from pathlib import Path

import pytest

from app.core.exceptions import InvalidOrderError, OrderNotFoundError, ValidationError
from app.domain.enums import OrderStatus, OrderType, Side, TimeInForce
from app.domain.models import Order, SubmitOrderCommand
from app.engine.matching_engine import MatchingEngine


class TestMarketOrdersAndQueries:
    def test_market_buy_consumes_asks_lowest_to_highest(self) -> None:
        engine = MatchingEngine()
        a_high = engine.submit_order(
            SubmitOrderCommand("s1", "ABC", Side.SELL, OrderType.LIMIT, 5, 10300)
        )
        a_low = engine.submit_order(
            SubmitOrderCommand("s2", "ABC", Side.SELL, OrderType.LIMIT, 4, 10100)
        )
        a_mid = engine.submit_order(
            SubmitOrderCommand("s3", "ABC", Side.SELL, OrderType.LIMIT, 3, 10200)
        )

        mkt_buy = engine.submit_order(
            SubmitOrderCommand("b1", "ABC", Side.BUY, OrderType.MARKET, 9)
        )
        assert mkt_buy.order.status == OrderStatus.FILLED
        assert mkt_buy.order.remaining_quantity == 0
        assert mkt_buy.order.executed_quantity == 9
        assert [(t.sell_order_id, t.price_ticks, t.quantity) for t in mkt_buy.trades] == [
            (a_low.order.order_id, 10100, 4),
            (a_mid.order.order_id, 10200, 3),
            (a_high.order.order_id, 10300, 2),
        ]

        book = engine.get_order_book("ABC")
        assert book.best_bid_ticks is None
        assert book.best_ask_ticks == 10300
        assert book.asks[0].total_quantity == 3

    def test_market_sell_consumes_bids_highest_to_lowest(self) -> None:
        engine = MatchingEngine()
        b_low = engine.submit_order(
            SubmitOrderCommand("b1", "ABC", Side.BUY, OrderType.LIMIT, 5, 9900)
        )
        b_high = engine.submit_order(
            SubmitOrderCommand("b2", "ABC", Side.BUY, OrderType.LIMIT, 4, 10100)
        )
        b_mid = engine.submit_order(
            SubmitOrderCommand("b3", "ABC", Side.BUY, OrderType.LIMIT, 3, 10000)
        )

        mkt_sell = engine.submit_order(
            SubmitOrderCommand("s1", "ABC", Side.SELL, OrderType.MARKET, 8)
        )
        assert mkt_sell.order.status == OrderStatus.FILLED
        assert [(t.buy_order_id, t.price_ticks, t.quantity) for t in mkt_sell.trades] == [
            (b_high.order.order_id, 10100, 4),
            (b_mid.order.order_id, 10000, 3),
            (b_low.order.order_id, 9900, 1),
        ]

        book = engine.get_order_book("ABC")
        assert book.best_ask_ticks is None
        assert book.best_bid_ticks == 9900
        assert book.bids[0].total_quantity == 4

    def test_market_order_with_insufficient_liquidity_cancels_remainder(self) -> None:
        engine = MatchingEngine()
        engine.submit_order(SubmitOrderCommand("s1", "ABC", Side.SELL, OrderType.LIMIT, 4, 10100))

        mkt_buy = engine.submit_order(
            SubmitOrderCommand("b1", "ABC", Side.BUY, OrderType.MARKET, 10)
        )
        assert len(mkt_buy.trades) == 1
        assert mkt_buy.trades[0].quantity == 4
        assert mkt_buy.order.status == OrderStatus.CANCELLED
        assert mkt_buy.order.remaining_quantity == 0
        assert mkt_buy.order.executed_quantity == 4

        # Remainder must never rest on the book.
        book = engine.get_order_book("ABC")
        assert book.bids == ()
        assert book.asks == ()

        persisted = engine.get_order(mkt_buy.order.order_id)
        assert persisted.status == OrderStatus.CANCELLED
        assert persisted.executed_quantity == 4

    def test_market_order_with_no_liquidity_is_cancelled_without_trade(self) -> None:
        engine = MatchingEngine()
        mkt_sell = engine.submit_order(
            SubmitOrderCommand("s1", "ABC", Side.SELL, OrderType.MARKET, 5)
        )
        assert mkt_sell.trades == ()
        assert mkt_sell.order.status == OrderStatus.CANCELLED
        assert mkt_sell.order.remaining_quantity == 0
        assert mkt_sell.order.executed_quantity == 0
        assert engine.get_order_book("ABC").asks == ()

    def test_unknown_order_and_duplicate_order_id_errors(self) -> None:
        engine = MatchingEngine()
        with pytest.raises(OrderNotFoundError):
            engine.get_order("does-not-exist")

        engine.submit_order(
            SubmitOrderCommand("t1", "ABC", Side.BUY, OrderType.LIMIT, 5, 10000, order_id="ord-1")
        )
        with pytest.raises(InvalidOrderError, match="Duplicate order_id"):
            engine.submit_order(
                SubmitOrderCommand(
                    "t1", "ABC", Side.BUY, OrderType.LIMIT, 5, 10000, order_id="ord-1"
                )
            )

    def test_recent_trades_and_list_orders(self) -> None:
        engine = MatchingEngine()
        engine.submit_order(SubmitOrderCommand("s1", "ABC", Side.SELL, OrderType.LIMIT, 2, 10100))
        engine.submit_order(SubmitOrderCommand("s2", "ABC", Side.SELL, OrderType.LIMIT, 3, 10200))
        engine.submit_order(SubmitOrderCommand("b1", "ABC", Side.BUY, OrderType.LIMIT, 5, 10200))

        recent_all = engine.get_recent_trades("ABC")
        assert len(recent_all) == 2
        # Newest first
        assert recent_all[0].price_ticks == 10200
        assert recent_all[1].price_ticks == 10100

        recent_one = engine.get_recent_trades("ABC", limit=1)
        assert len(recent_one) == 1
        assert recent_one[0].price_ticks == 10200

        with pytest.raises(ValidationError):
            engine.get_recent_trades("ABC", limit=0)

        s1_orders = engine.list_orders(trader_id="s1")
        assert len(s1_orders) == 1
        assert s1_orders[0].trader_id == "s1"

    def test_restore_active_order_rejects_crossed_and_preserves_fifo(self) -> None:
        engine = MatchingEngine()
        # Restore seq 2 first, then seq 1 at the same price; seq 1 must still fill first
        o2 = Order(
            order_id="ord-2",
            trader_id="s2",
            symbol="ABC",
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=5,
            remaining_quantity=5,
            limit_price_ticks=10100,
            status=OrderStatus.OPEN,
            time_in_force=TimeInForce.GTC,
            sequence_number=2,
        )
        o1 = Order(
            order_id="ord-1",
            trader_id="s1",
            symbol="ABC",
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=5,
            remaining_quantity=5,
            limit_price_ticks=10100,
            status=OrderStatus.OPEN,
            time_in_force=TimeInForce.GTC,
            sequence_number=1,
        )
        engine.restore_active_order(o2)
        engine.restore_active_order(o1)

        crossed_bid = Order(
            order_id="ord-cross",
            trader_id="b1",
            symbol="ABC",
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=5,
            remaining_quantity=5,
            limit_price_ticks=10100,
            status=OrderStatus.OPEN,
            time_in_force=TimeInForce.GTC,
            sequence_number=3,
        )
        with pytest.raises(InvalidOrderError, match="crossed"):
            engine.restore_active_order(crossed_bid)

        buy = engine.submit_order(
            SubmitOrderCommand("b1", "ABC", Side.BUY, OrderType.LIMIT, 5, 10100)
        )
        assert buy.trades[0].sell_order_id == "ord-1"

    def test_engine_and_domain_have_no_framework_imports(self) -> None:
        forbidden = {"fastapi", "pydantic", "sqlalchemy", "alembic"}
        project_root = Path(__file__).resolve().parents[2]
        for folder in ("app/core", "app/domain", "app/engine"):
            for py_file in (project_root / folder).glob("*.py"):
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            top = alias.name.split(".")[0]
                            assert top not in forbidden, f"{py_file} imports forbidden {top}"
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        top = node.module.split(".")[0]
                        assert top not in forbidden, f"{py_file} imports forbidden {top}"
