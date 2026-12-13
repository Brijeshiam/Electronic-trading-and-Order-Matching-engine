# PyExchange Architecture & Engineering Notes

> **Simulation Notice:** PyExchange is an educational exchange simulator only. It is not production-ready, exchange-certified, or suitable for real-money trading.

## 1. Layered Architecture

```text
FastAPI Routes & Pydantic Schemas (app/api/)
        │
        ▼
Application Services & Serialized Lock (app/services/)
   ├──► MatchingEngine / OrderBook / BookSide (app/engine/, app/domain/, app/core/)
   └──► SqlAlchemyUnitOfWork & Repositories (app/persistence/) ──► PostgreSQL
```

- **Domain & Engine (`app/core/`, `app/domain/`, `app/engine/`)**: Pure Python standard library (`dataclasses`, `collections.deque`, `heapq`, `decimal.Decimal`, `threading.RLock`). Contains zero imports of FastAPI, Pydantic, SQLAlchemy, or Alembic.
- **Persistence (`app/persistence/`, `migrations/`)**: SQLAlchemy 2.x ORM models (`orders`, `trades`), explicit `SqlAlchemyUnitOfWork` transaction boundary, and Alembic migrations.
- **Services (`app/services/`)**: `OrderService` coordinates the in-memory `MatchingEngine` with PostgreSQL under a single-process `RLock`. `MarketDataService` reads live depth from `MatchingEngine` and historical trades from PostgreSQL.
- **API (`app/api/`, `app/main.py`)**: FastAPI routes, Pydantic request/response schemas, simulated `X-Trader-ID` header validation, `Idempotency-Key` support, structured error handlers, and OpenAPI schema generation.

## 2. Matching Algorithm & Algorithmic Complexity

Each symbol owns an isolated `OrderBook` with two `BookSide` instances (`BUY` bids and `SELL` asks):

- **Price-level queues**: `dict[int, deque[Order]]` maps `price_ticks` to a FIFO `deque`.
  - Appending a resting order: **O(1)** at an existing price level, or **O(log H)** when opening a new level (`H >= P` is the heap size including any unpopped stale levels).
  - Peeking best price (`best_bid` / `best_ask`): **O(1)** amortized (**O(S log H)** worst-case single call if `S` stale emptied levels sit at the top of `_heap` and are lazily popped).
  - Matching an incoming order that produces `K` trades and empties `E` price levels: **O(K + E log H)** amortized (**O(K + (E + S) log H)** worst-case).
  - Cancelling an order by ID: **O(1)** dictionary lookup in `_active_orders` followed by **O(Q)** removal from that price level's `deque` (`Q` orders at that price; **O(N)** worst-case if all `N` active orders share one price; an intrusive doubly-linked list could reduce this to O(1) later).
  - Depth snapshot: **O(P log P)** to sort all `P` active price levels before slicing `[:depth]` (cached `_level_totals` avoids iterating individual orders).

## 3. Consistency Model, Transaction Boundaries, and Limitations

### Why In-Memory Matching + PostgreSQL Is Not Distributed-Atomic
A Python in-memory `MatchingEngine` mutation and a PostgreSQL `COMMIT` cannot share a single ACID commit without two-phase commit or event-sourced log replay.

### Single-Process Serialized Strategy
1. **Single Uvicorn worker only (`--workers 1`)**: Running multiple worker processes would create divergent in-memory order books.
2. **Process-level `RLock` in `OrderService`**: Commands (`submit_order`, `cancel_order`, `recover_from_persistence`) execute serially.
3. **Database failure rollback**: `MatchingEngine` returns an explicit compensating `rollback_fn` from `submit_order_transactional` and `cancel_order_transactional`. If PostgreSQL `commit()` raises `SQLAlchemyError`, `OrderService` immediately invokes `rollback_fn()` to restore the in-memory book, watermarks, and trade queue, and returns HTTP `503 Service Unavailable`.
4. **Idempotency on retries**: Optional `Idempotency-Key` header is stored with `(trader_id, idempotency_key)` uniqueness and a SHA-256 request payload hash so client retries after timeouts replay the committed result instead of double-matching, while conflicting payloads return HTTP `409 Conflict`.

### Honest Crash-Window Limitations
- **Crash before `COMMIT`**: In-memory state disappears; DB has no record of the command. Client retry (or new submission) sees clean pre-command state.
- **Crash after `COMMIT` before HTTP response**: State is durably committed in PostgreSQL; on restart, active orders are restored. Clients using `Idempotency-Key` can safely retry to retrieve the committed result.
- **Not crash-safe / exchange-grade**: Unlike a replicated event log (e.g., Aeron/Raft/WAL-first sequencer), an in-process simulator is not suitable for real-money trading or high-availability failover.

## 4. Startup & Recovery Behaviour

On startup (`app/main.py` lifespan):
1. `OrderService.recover_from_persistence()` queries PostgreSQL for all orders with status `OPEN` or `PARTIALLY_FILLED`, sorted by ascending `sequence_number`.
2. Active orders are re-inserted into their symbol books in `sequence_number` order, preserving exact FIFO queue positions at every price level.
3. `FILLED`, `CANCELLED`, and `REJECTED` orders are **not** loaded into the active matching book, though they remain queryable via `GET /api/v1/orders/{order_id}` and `GET /api/v1/orders`.
4. Engine sequence watermarks (`_order_sequence`, `_trade_sequence`) are initialized to `max(persisted sequence_number)` so post-restart orders and trades never collide with historical sequence numbers.
5. `GET /api/v1/trades/{symbol}` reads persisted trades directly from PostgreSQL.

