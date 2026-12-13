"""Repeatable single-process matching benchmark for PyExchange Level 1."""

from __future__ import annotations

import random
import time

from app.domain.enums import OrderType, Side
from app.domain.models import SubmitOrderCommand
from app.engine.matching_engine import MatchingEngine


def run_benchmark(num_orders: int = 20_000, seed: int = 42) -> None:
    """Execute a deterministic order workload and report throughput."""
    rng = random.Random(seed)
    engine = MatchingEngine()
    open_orders: list[tuple[str, str]] = []
    traders = ("trader-1", "trader-2", "trader-3", "trader-4")

    total_trades = 0
    total_cancels = 0

    start = time.perf_counter()
    for step in range(num_orders):
        action = rng.random()
        if open_orders and action < 0.15:
            idx = rng.randrange(len(open_orders))
            order_id, trader_id = open_orders.pop(idx)
            res = engine.cancel_order(order_id, trader_id)
            if res.cancelled:
                total_cancels += 1
            continue

        trader = traders[step % len(traders)]
        side = Side.BUY if rng.random() < 0.5 else Side.SELL
        qty = rng.randint(1, 20)
        if action < 0.25:
            cmd = SubmitOrderCommand(trader, "ABC", side, OrderType.MARKET, qty)
        else:
            price = 10000 + rng.randint(-25, 25)
            cmd = SubmitOrderCommand(trader, "ABC", side, OrderType.LIMIT, qty, price)

        order_res = engine.submit_order(cmd)
        total_trades += len(order_res.trades)
        if order_res.order.is_active:
            open_orders.append((order_res.order.order_id, trader))

    elapsed = time.perf_counter() - start
    ops_per_sec = num_orders / elapsed if elapsed > 0 else 0.0
    print(f"Benchmark completed (seed={seed}):")
    print(f"  Commands processed : {num_orders}")
    print(f"  Trades generated   : {total_trades}")
    print(f"  Cancellations      : {total_cancels}")
    print(f"  Elapsed seconds    : {elapsed:.4f}s")
    print(f"  Throughput         : {ops_per_sec:,.0f} commands/sec")


if __name__ == "__main__":
    run_benchmark()
