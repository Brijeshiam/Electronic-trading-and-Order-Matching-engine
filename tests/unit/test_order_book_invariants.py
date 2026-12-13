"""Invariant verification and Hypothesis property-based tests for MatchingEngine."""

from __future__ import annotations

from collections import defaultdict

from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.enums import ACTIVE_ORDER_STATUSES, OrderStatus, OrderType, Side
from app.domain.models import SubmitOrderCommand
from app.engine.matching_engine import MatchingEngine


def assert_engine_invariants(engine: MatchingEngine) -> None:
    """Assert all Section 3.6 order-book and trade invariants across every symbol."""
    all_orders = {o.order_id: o for o in engine.list_orders(limit=100_000)}
    executed_by_order: dict[str, int] = defaultdict(int)

    for symbol in engine.symbol_registry.symbols():
        book = engine.get_internal_book(symbol)
        active_in_book = book.active_orders()
        active_ids = {o.order_id for o in active_in_book}

        # 1-3: Active book orders are active with positive remaining_quantity
        for order in active_in_book:
            assert order.remaining_quantity > 0
            assert order.status in ACTIVE_ORDER_STATUSES
            assert order.status not in {OrderStatus.CANCELLED, OrderStatus.FILLED}
            assert order.symbol == symbol

        # No cancelled/filled/zero-remaining order is active in the book
        for order_id, order_snap in all_orders.items():
            if order_snap.symbol != symbol:
                continue
            if not order_snap.is_active:
                assert order_id not in active_ids
            else:
                assert order_id in active_ids

        # 4: FIFO ordering at every price level and cached level totals accuracy
        for book_side in (book.bids, book.asks):
            for level in book_side.level_snapshots():
                level_orders = book_side.level_orders_at(level.price_ticks)
                assert len(level_orders) == level.order_count
                assert sum(o.remaining_quantity for o in level_orders) == level.total_quantity
                seqs = [o.sequence_number for o in level_orders]
                assert seqs == sorted(seqs)

        # 5-7: Best bid/ask accuracy and non-crossed book invariant
        snapshot = engine.get_order_book(symbol)
        bid_prices = [o.limit_price_ticks for o in book.bids.iter_orders()]
        ask_prices = [o.limit_price_ticks for o in book.asks.iter_orders()]
        if bid_prices:
            assert snapshot.best_bid_ticks == max(p for p in bid_prices if p is not None)
        else:
            assert snapshot.best_bid_ticks is None
        if ask_prices:
            assert snapshot.best_ask_ticks == min(p for p in ask_prices if p is not None)
        else:
            assert snapshot.best_ask_ticks is None
        if snapshot.best_bid_ticks is not None and snapshot.best_ask_ticks is not None:
            assert snapshot.best_bid_ticks < snapshot.best_ask_ticks

        # 8-9: Trade accounting invariants
        for trade in engine.get_recent_trades(symbol, limit=100_000):
            assert trade.quantity > 0
            assert trade.price_ticks > 0
            assert trade.buy_order_id in all_orders
            assert trade.sell_order_id in all_orders
            buy_order = all_orders[trade.buy_order_id]
            sell_order = all_orders[trade.sell_order_id]
            assert buy_order.side == Side.BUY
            assert sell_order.side == Side.SELL
            assert trade.quantity <= buy_order.quantity
            assert trade.quantity <= sell_order.quantity
            executed_by_order[trade.buy_order_id] += trade.quantity
            executed_by_order[trade.sell_order_id] += trade.quantity

    for order_id, order_snap in all_orders.items():
        total_exec = executed_by_order[order_id]
        assert total_exec <= order_snap.quantity
        assert total_exec == order_snap.executed_quantity


def test_deterministic_command_sequence_invariants() -> None:
    engine = MatchingEngine()
    commands = [
        ("submit", SubmitOrderCommand("t1", "ABC", Side.SELL, OrderType.LIMIT, 10, 10200)),
        ("submit", SubmitOrderCommand("t2", "ABC", Side.SELL, OrderType.LIMIT, 5, 10100)),
        ("submit", SubmitOrderCommand("t3", "ABC", Side.BUY, OrderType.LIMIT, 7, 10100)),
        ("submit", SubmitOrderCommand("t4", "ABC", Side.BUY, OrderType.LIMIT, 10, 10050)),
        ("submit", SubmitOrderCommand("t5", "ABC", Side.SELL, OrderType.MARKET, 6)),
        ("submit", SubmitOrderCommand("t6", "XYZ", Side.BUY, OrderType.LIMIT, 4, 10505)),
        ("submit", SubmitOrderCommand("t7", "XYZ", Side.SELL, OrderType.LIMIT, 8, 10500)),
    ]

    submitted_ids: list[tuple[str, str]] = []
    for _, cmd in commands:
        res = engine.submit_order(cmd)
        submitted_ids.append((res.order.order_id, res.order.trader_id))
        assert_engine_invariants(engine)

    for order_id, trader_id in submitted_ids:
        engine.cancel_order(order_id, trader_id)
        assert_engine_invariants(engine)


_ACTION_STRATEGY = st.lists(
    st.one_of(
        st.tuples(
            st.just("limit"),
            st.sampled_from(["t1", "t2", "t3"]),
            st.sampled_from(["ABC", "XYZ"]),
            st.sampled_from([Side.BUY, Side.SELL]),
            st.integers(min_value=1, max_value=25),
            st.integers(min_value=1990, max_value=2030).map(lambda x: x * 5),
        ),
        st.tuples(
            st.just("market"),
            st.sampled_from(["t1", "t2", "t3"]),
            st.sampled_from(["ABC", "XYZ"]),
            st.sampled_from([Side.BUY, Side.SELL]),
            st.integers(min_value=1, max_value=25),
        ),
        st.tuples(
            st.just("cancel"),
            st.integers(min_value=0, max_value=50),
            st.sampled_from(["t1", "t2", "t3"]),
        ),
    ),
    min_size=5,
    max_size=60,
)


@settings(max_examples=50, deadline=None)
@given(actions=_ACTION_STRATEGY)
def test_property_based_invariants_hold_under_arbitrary_sequences(actions: list[tuple]) -> None:
    engine = MatchingEngine()
    known_orders: list[str] = []

    for action in actions:
        kind = action[0]
        if kind == "limit":
            _, trader, symbol, side, qty, price = action
            res = engine.submit_order(
                SubmitOrderCommand(trader, symbol, side, OrderType.LIMIT, qty, price)
            )
            known_orders.append(res.order.order_id)
        elif kind == "market":
            _, trader, symbol, side, qty = action
            res = engine.submit_order(
                SubmitOrderCommand(trader, symbol, side, OrderType.MARKET, qty)
            )
            known_orders.append(res.order.order_id)
        elif kind == "cancel" and known_orders:
            _, idx, trader = action
            order_id = known_orders[idx % len(known_orders)]
            engine.cancel_order(order_id, trader)

        assert_engine_invariants(engine)
