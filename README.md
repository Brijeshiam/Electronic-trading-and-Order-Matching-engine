# PyExchange — Electronic Trading & Order Matching Engine

[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-REST%20%2B%20OpenAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![SQLAlchemy 2.x](https://img.shields.io/badge/SQLAlchemy-2.x%20%2B%20Alembic-D71F00)](https://www.sqlalchemy.org/)
[![Ruff](https://img.shields.io/badge/code%20style-ruff-261230)](https://docs.astral.sh/ruff/)

**PyExchange** is an educational electronic trading exchange simulator in Python featuring a deterministic **price-time priority (FIFO)** order matching engine, integer-tick price arithmetic, a FastAPI REST API, an interactive Trading Terminal Web UI, and PostgreSQL persistence with startup book recovery.

> **Simulation Disclaimer:** PyExchange is an **educational simulation only**. It is not production-ready, is not exchange-certified, and must **not** be connected to brokers, used to route real orders, or used with real money.

---

## Project Overview

Electronic exchanges must solve four foundational problems reliably:
1. **Deterministic matching:** Match compatible buy and sell orders strictly by **best price first**, then **earliest arrival time (FIFO)** at identical prices, without ever leaving a crossed book.
2. **Exact financial arithmetic:** Avoid binary floating-point rounding drift (`0.1 + 0.2 != 0.3`) across prices, ticks, and quantities.
3. **Clear persistence boundaries:** Coordinate fast in-memory order-book matching with durable relational storage so failed database commits do not leave phantom resting liquidity in memory.
4. **Restart recovery:** Rebuild active resting order books in exact sequence order after an application restart without re-activating filled or cancelled orders.

PyExchange separates its pure-Python matching core (`app/core/`, `app/domain/`, `app/engine/`) from FastAPI (`app/api/`), application services (`app/services/`), and SQLAlchemy/PostgreSQL (`app/persistence/`).

---

## Screenshots

Captured from the live running application (`http://localhost:8000/`) backed by PostgreSQL 16:

### Main Trading Terminal (Daylight Theme)
![Main Trading Terminal](docs/screenshots/trading-terminal.png)

### Order Book / Market Depth Ladder & Spread
![Order Book Market Depth](docs/screenshots/order-book-depth.png)

### Executed Trades Blotter (Execution Log)
![Executed Trades Blotter](docs/screenshots/trade-blotter.png)

### Midnight Navy Theme
![Midnight Navy Trading Terminal](docs/screenshots/trading-terminal-midnight.png)

---

## Key Features

- **Framework-Independent Matching Core:** `app/core/`, `app/domain/`, and `app/engine/` use only the Python standard library (`dataclasses`, `collections.deque`, `heapq`, `decimal.Decimal`, `threading.RLock`) with zero imports of FastAPI, Pydantic, SQLAlchemy, or Alembic (verified by AST inspection in unit tests).
- **Integer-Tick Price Validation:** Prices use strictly positive integer ticks (`price_ticks`) and quantities use positive integers; `float` and `bool` inputs are explicitly rejected at both domain and Pydantic API boundaries.
- **Limit & Market Matching:** Supports `LIMIT` (`GTC`) and `MARKET` (`IOC`, cancelling unfilled remainders) orders, multi-level sweeps, partial fills, and execution at the **resting order's price**.
- **Owner-Checked Cancellation:** Only the owning `trader_id` may cancel `OPEN` or `PARTIALLY_FILLED` orders; `executed_quantity` (`filled_quantity`) is preserved when cancelling the remaining open quantity.
- **Transaction Rollback & Idempotency:** Serialized single-process execution with `SqlAlchemyUnitOfWork`, `Idempotency-Key` replay/conflict detection (`409 Conflict`), and compensating in-memory rollback if PostgreSQL `commit()` fails (`503 Service Unavailable`).
- **Deterministic Startup Recovery:** Restores active (`OPEN`, `PARTIALLY_FILLED`) orders in ascending `sequence_number` order and advances sequence watermarks above historical orders and trades.
- **Trading Terminal UI & OpenAPI Docs:** Served at `/` with 4 themes (`Daylight`, `Midnight Navy`, `Amber Terminal`, `Obsidian`), live canvas execution/quote chart, L2 depth ladder, pre-trade fill estimation, and blotter tabs, plus OpenAPI Swagger UI at `/docs`.

---

## Technology Stack

| Layer | Technology |
| --- | --- |
| Language & Runtime | Python 3.12+ (verified locally on Python 3.14.6) |
| Web Framework & Validation | FastAPI, Pydantic v2, Pydantic Settings, Uvicorn |
| Database & Migrations | PostgreSQL 16, SQLAlchemy 2.x, psycopg 3, Alembic |
| Frontend UI | Vanilla HTML5, CSS3 (multi-theme variables), JavaScript + HTML5 Canvas |
| Testing & Quality | pytest, Hypothesis (property-based invariants), httpx (`TestClient`), Ruff |
| Containers & CI | Docker, Docker Compose, GitHub Actions |

---

## Architecture Diagram

```mermaid
flowchart TD
    UI["Trading Terminal UI (HTML, CSS, Canvas JS at /)"] --> API["FastAPI Routes and Strict Pydantic Schemas (app/api)"]
    CURL["REST and curl Clients"] --> API
    API --> SVC["OrderService and MarketDataService with RLock (app/services)"]
    SVC --> ENG["MatchingEngine, OrderBook, and BookSide (app/engine)"]
    SVC --> UOW["SqlAlchemyUnitOfWork and Repositories (app/persistence)"]
    UOW --> PG["PostgreSQL 16 and Alembic Migrations"]
    ENG --> DOM["Pure-Python Domain Models and Tick Config (app/domain, app/core)"]
```

For further details on internal flows and failure boundaries, see [docs/architecture.md](docs/architecture.md).

---

## Order-Matching Rules and Worked Example

### Price & Quantity Representation
- Prices are stored as positive integer ticks (`price_ticks`):
  $$\text{Display Price} = \frac{\text{price\_ticks}}{\text{price\_scale}}$$
- Default symbols in [app/core/config.py](app/core/config.py):
  - `ABC`: `price_scale=100`, `tick_size=1` (`10100` ticks = `101.00`, step `0.01`)
  - `XYZ`: `price_scale=100`, `tick_size=5` (`10505` ticks = `105.05`, step `0.05`; off-tick prices such as `10502` are rejected)
  - `DEF`: `price_scale=1000`, `tick_size=10` (`105000` ticks = `105.000`, step `0.010`)
- Quantities are positive integers (`int`, rejecting `bool` and `float`).

### Matching Rules
1. **Price-Time Priority:** Best bid (highest buy price) / best ask (lowest sell price) executes first; orders at the same price execute in FIFO order (`sequence_number`).
2. **Crossing Condition:** A `BUY` limit order crosses when `limit_price_ticks >= best_ask`; a `SELL` limit order crosses when `limit_price_ticks <= best_bid`.
3. **Execution Price:** Every trade executes at the **resting order's price**.
4. **Remainders:** Unfilled `LIMIT` (`GTC`) quantity rests on the book; `MARKET` (`IOC`) orders cancel any unfilled remainder and never rest.

### Worked Matching Example

Suppose the `ABC` order book initially contains three resting `SELL` limit orders (`price_scale=100`):

| Sequence | Order ID | Trader | Side | Limit Price (Ticks) | Display Price | Quantity | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `#1` | `ord-1` | `seller-1` | `SELL` | `10100` | `101.00` | `4` | `OPEN` |
| `#2` | `ord-2` | `seller-2` | `SELL` | `10100` | `101.00` | `5` | `OPEN` |
| `#3` | `ord-3` | `seller-3` | `SELL` | `10200` | `102.00` | `6` | `OPEN` |

Now `buyer-1` submits an incoming **BUY LIMIT** order (`ord-4`) for **`12` units at `10200` ticks (`102.00`)**:

1. **Price priority first:** `10100` is a better ask than `10200`, so the `10100` level matches before `10200`.
2. **FIFO/time priority within `10100`:** `ord-1` (`#1`) arrived before `ord-2` (`#2`), so:
   - **Trade 1:** `ord-4` matches `ord-1` for `4` units at **`10100` ticks** (`101.00`, resting price). `ord-1` becomes `FILLED` (`remaining=0`). `ord-4` has `8` remaining.
   - **Trade 2:** `ord-4` matches `ord-2` for `5` units at **`10100` ticks** (`101.00`). `ord-2` becomes `FILLED` (`remaining=0`). `ord-4` has `3` remaining.
3. **Next price level (`10200`):** `10100` is now empty, so `ord-4` (`limit=10200`) crosses `ord-3` (`limit=10200`):
   - **Trade 3 (partial fill):** `ord-4` matches `ord-3` for `min(3, 6) = 3` units at **`10200` ticks** (`102.00`).
4. **Final state after matching:**
   - `ord-4` (`BUY`, `12`): `FILLED` (`executed_quantity=12`, `remaining_quantity=0`).
   - `ord-3` (`SELL`, `6`): `PARTIALLY_FILLED` (`executed_quantity=3`, `remaining_quantity=3` still resting at `10200` ticks).
   - `ord-1` and `ord-2` are `FILLED` and removed from the active book.

---

## Data Structures and Algorithmic Complexity

Each symbol owns an isolated `OrderBook` ([app/engine/order_book.py](app/engine/order_book.py)) with two `BookSide` instances ([app/engine/price_levels.py](app/engine/price_levels.py)):
- `_levels: dict[int, deque[Order]]` — FIFO queue at each active price level.
- `_level_totals: dict[int, int]` — cached sum of `remaining_quantity` per price level.
- `_heap: list[int]` — min-heap (`+price_ticks` for asks, `-price_ticks` for bids) storing one entry per created price level, cleaned lazily when levels empty.
- `_active_orders: dict[str, Order]` — O(1) active-order lookup by `order_id`.

Let:
- $P$ = number of currently active price levels on a book side.
- $H$ = current number of entries in `_heap` ($H \ge P$ because emptied levels remain in the heap until lazily popped).
- $K$ = number of trades created by an incoming order.
- $E$ = number of resting price levels completely emptied during that match.
- $S$ = number of stale (already emptied) heap entries encountered at the top of `_heap` during `best_price()`.
- $Q$ = number of active orders resting at the target price level ($Q \le N$, where $N$ is total active orders on that side).

| Operation | Average / Amortized | Worst Case | Implementation Notes |
| --- | --- | --- | --- |
| Best Bid / Best Ask (`best_price`) | **O(1)** amortized | **O(S log H)** single call | Reads `_heap[0]`; lazily pops any stale emptied levels (`while self._heap`) |
| Add Resting Limit Order (`add_order`) | **O(1)** existing price / **O(log H)** new level | **O(log H)** | Dict lookup + `deque.append` in O(1); `heapq.heappush` only when `price` is new |
| Match Incoming Order | **O(K + E log H)** amortized | **O(K + (E + S) log H)** | Each fill pops/updates front of best `deque` in O(1); heap pops are lazy |
| Cancel Order (`cancel_order`) | **O(1)** lookup + **O(Q)** removal | **O(N)** (all orders at 1 price) | Dict lookup in `_orders`/`_active_orders`, then linear scan & `del` in `deque` |
| Book Depth Snapshot (`snapshot`) | **O(P log P)** | **O(P log P)** | Sorts all $P$ active price keys before slicing `[:depth]`; reads cached `_level_totals` |

**Lazy Heap Cleanup Detail:** Removing the last order at a price level immediately deletes that price key from `_levels` and `_level_totals` in O(1), leaving its price entry in `_heap`. Subsequent `best_price()` calls pop any top entry whose price is no longer in `_levels`. Each pushed price level is popped at most once, keeping `best_price()` amortized O(1) while avoiding O(H) heap rebuilds on every cancellation.

---

## Database, Transactions and Recovery

- **Schema & Migrations:** Defined in [app/persistence/models.py](app/persistence/models.py) and managed via Alembic ([migrations/versions/20261212_0001_initial_schema.py](migrations/versions/20261212_0001_initial_schema.py)):
  - `orders`: `order_id` (PK), `trader_id`, `symbol`, `side`, `order_type`, `limit_price_ticks`, `original_quantity`, `remaining_quantity`, `filled_quantity`, `status`, `time_in_force`, `sequence_number` (unique), `idempotency_key`, `request_hash`, `created_at`, `updated_at`, check constraints, `(trader_id, idempotency_key)` unique constraint, and indexes on `(trader_id, created_at)` and `(symbol, status)`.
  - `trades`: `trade_id` (PK), `symbol`, `buy_order_id` (FK), `sell_order_id` (FK), `price_ticks`, `quantity`, `sequence_number` (unique), `executed_at`, check constraints, and indexes on `(symbol, executed_at)`, `buy_order_id`, and `sell_order_id`.
- **Transaction Boundary & Rollback:** `OrderService` ([app/services/order_service.py](app/services/order_service.py)) serializes mutations with a process-level `RLock`, runs `MatchingEngine.submit_order_transactional()` (or `cancel_order_transactional()`), and persists the incoming order, updated resting orders, and generated trades inside one `SqlAlchemyUnitOfWork` transaction. If `commit()` raises `SQLAlchemyError`, the compensating `rollback_fn` restores the in-memory order book, trade queue, and sequence counters, and the API returns `503 Service Unavailable`.
- **Idempotency:** Sending an `Idempotency-Key` header (`<= 128` chars) stores a SHA-256 hash of the order parameters. Identical retries return the persisted order and its trades; reusing the key with different parameters returns `409 Conflict`.
- **Startup Recovery:** On startup ([app/main.py](app/main.py)), `OrderService.recover_from_persistence()` loads all `OPEN` and `PARTIALLY_FILLED` orders sorted by ascending `sequence_number`, restores them into their symbol books, sets sequence watermarks to `max(sequence_number)` from `orders` and `trades`, and leaves `FILLED`/`CANCELLED` orders out of the active matching book while keeping them queryable in PostgreSQL.

---

## API Documentation

> **Simulated Auth Notice:** Order endpoints require an `X-Trader-ID` header (`1–64` non-blank characters). This is a simulated development identity, not production authentication.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/` | Trading Terminal Web UI |
| `GET` | `/health` | Application & database connectivity health check |
| `POST` | `/api/v1/orders` | Submit `LIMIT` (`GTC`) or `MARKET` (`IOC`) order (optional `Idempotency-Key`) |
| `GET` | `/api/v1/orders` | List orders for `X-Trader-ID` (`symbol`, `status`, `limit`, `offset`) |
| `GET` | `/api/v1/orders/{order_id}` | Query order status, `remaining_quantity`, and `executed_quantity` |
| `DELETE` | `/api/v1/orders/{order_id}` | Cancel an eligible order owned by `X-Trader-ID` |
| `GET` | `/api/v1/market/symbols` | List supported symbols, `price_scale`, and `tick_size` |
| `GET` | `/api/v1/orderbook/{symbol}` | Get live order book snapshot (`?depth=`) |
| `GET` | `/api/v1/market/quote/{symbol}` | Get best bid, best ask, and spread |
| `GET` | `/api/v1/trades/{symbol}` | Get recent persisted trades from PostgreSQL (`?limit=&offset=`) |

### `curl` Demo

**Linux / macOS (bash):**
```bash
# 1. Submit a resting SELL limit order (10 ABC @ 101.00 = 10100 ticks)
curl -X POST http://localhost:8000/api/v1/orders \
  -H "Content-Type: application/json" \
  -H "X-Trader-ID: trader-1" \
  -d '{"symbol":"ABC","side":"SELL","order_type":"LIMIT","quantity":10,"limit_price_ticks":10100,"time_in_force":"GTC"}'

# 2. Submit a crossing BUY limit order (4 ABC @ 102.00 -> matches 4 @ 101.00)
curl -X POST http://localhost:8000/api/v1/orders \
  -H "Content-Type: application/json" \
  -H "X-Trader-ID: trader-2" \
  -H "Idempotency-Key: demo-buy-1" \
  -d '{"symbol":"ABC","side":"BUY","order_type":"LIMIT","quantity":4,"limit_price_ticks":10200,"time_in_force":"GTC"}'

# 3. Inspect book, quote, and trades
curl http://localhost:8000/api/v1/orderbook/ABC
curl http://localhost:8000/api/v1/market/quote/ABC
curl http://localhost:8000/api/v1/trades/ABC
```

**Windows PowerShell:**
```powershell
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/v1/orders" `
  -Headers @{ "X-Trader-ID" = "trader-1" } -ContentType "application/json" `
  -Body '{"symbol":"ABC","side":"SELL","order_type":"LIMIT","quantity":10,"limit_price_ticks":10100,"time_in_force":"GTC"}'

Invoke-RestMethod -Uri "http://localhost:8000/api/v1/orderbook/ABC"
```

---

## Installation and Setup

### Environment Variables

See [.env.example](.env.example):

```env
ENVIRONMENT=development
POSTGRES_USER=pyexchange
POSTGRES_PASSWORD=pyexchange_dev_only
POSTGRES_DB=pyexchange
POSTGRES_HOST_PORT=5432
DATABASE_URL=postgresql+psycopg://pyexchange:pyexchange_dev_only@localhost:5432/pyexchange
SQL_ECHO=false
```

### Option 1: Docker Compose (API + PostgreSQL 16)

**Linux / macOS:**
```bash
cp .env.example .env
docker compose up -d --build
```

**Windows PowerShell:**
```powershell
Copy-Item .env.example .env
# If port 5432 is already occupied on your machine, set $env:POSTGRES_HOST_PORT = "5433"
docker compose up -d --build
```

The API container automatically runs `alembic upgrade head` and starts `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1`.

### Option 2: Local Python Environment + PostgreSQL

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
export DATABASE_URL="postgresql+psycopg://pyexchange:pyexchange_dev_only@localhost:5432/pyexchange"
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

**Windows PowerShell:**
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
$env:DATABASE_URL = "postgresql+psycopg://pyexchange:pyexchange_dev_only@localhost:5432/pyexchange"
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

> **Single-Worker Requirement:** Always run with `--workers 1`. Multiple worker processes would create divergent in-memory order books.

---

## Testing and Benchmark Results

### Automated Tests & Linting

**Linux / macOS:**
```bash
pytest
TEST_DATABASE_URL="postgresql+psycopg://pyexchange:pyexchange_dev_only@localhost:5432/pyexchange_test" pytest tests/integration
ruff check app tests scripts migrations
ruff format --check app tests scripts migrations
```

**Windows PowerShell:**
```powershell
pytest
$env:TEST_DATABASE_URL = "postgresql+psycopg://pyexchange:pyexchange_dev_only@localhost:5433/pyexchange_test"
pytest tests\integration
ruff check app tests scripts migrations
ruff format --check app tests scripts migrations
```

- **Full Suite (`pytest`):** `68 passed` (unit tests, deterministic invariants, Hypothesis property-based sequence tests, Alembic `upgrade`/`downgrade` cycle, DB check/FK constraint tests, commit-failure rollback tests, API tests, and startup recovery tests against isolated SQLite databases).
- **PostgreSQL 16 Integration Suite (`pytest tests/integration` with `TEST_DATABASE_URL`):** `14 passed` against a live `postgres:16-alpine` database.
- **CI Pipeline:** Configured in [.github/workflows/ci.yml](.github/workflows/ci.yml).

### Measured Benchmark Results

Command run:
```bash
python scripts/benchmark_matching.py
```

- **Observed Output (`seed=42`):**
  - Commands processed: `20,000`
  - Trades generated: `14,306`
  - Cancellations: `580`
  - Elapsed seconds: `0.5287s`
  - Measured throughput: **`37,831 commands/sec`**
- **Test Environment:**
  - CPU: `12th Gen Intel(R) Core(TM) i7-1255U` (10 cores, 12 logical processors)
  - RAM: `15.68 GB`
  - OS: `Windows 11` (`10.0.26300`)
  - Runtime: `Python 3.14.6`
- **Benchmark Conditions:** Measures pure in-memory single-process `MatchingEngine` throughput on symbol `ABC` (`limit`, `market`, and `cancel` commands generated deterministically with `seed=42`), excluding HTTP serialization and PostgreSQL transaction latency.

---

## Project Structure

```text
├── app/
│   ├── core/               # SymbolConfig, SymbolRegistry, tick conversions, exceptions
│   ├── domain/             # Pure-Python enums, Order/Trade/Snapshot models, command results
│   ├── engine/             # BookSide, OrderBook, MatchingEngine (with transactional undo)
│   ├── persistence/        # SQLAlchemy 2.x models, repositories, Unit of Work, DB engine
│   ├── services/           # OrderService (locking, idempotency, recovery), MarketDataService
│   ├── api/                # FastAPI dependencies, Pydantic schemas, v1 REST routes
│   ├── ui/                 # Multi-theme Trading Terminal UI (HTML, CSS, Canvas JS)
│   ├── main.py             # FastAPI app factory, lifespan recovery, error handlers
│   └── settings.py         # Pydantic environment configuration
├── docs/
│   ├── architecture.md     # Complexity, consistency boundaries, and recovery details
│   └── screenshots/        # Real captured screenshots of the running application
├── migrations/             # Alembic configuration and schema revisions
├── scripts/
│   └── benchmark_matching.py
├── tests/
│   ├── unit/               # Domain, FIFO, matching, partial fills, cancel, Hypothesis invariants
│   └── integration/        # API, Alembic, DB constraints, rollback, restart recovery
├── .github/workflows/      # GitHub Actions CI workflow
├── Dockerfile
├── compose.yaml
├── alembic.ini
├── pyproject.toml
├── .env.example
├── .gitignore
└── README.md
```

---

## Design Decisions

- **Price-Level `dict` + Lazy-Deletion `heapq`**
  - *Decision:* Store price levels in `dict[int, deque[Order]]` paired with a `heapq` of prices (`-price` for bids, `+price` for asks).
  - *Reason:* Standard-library structures avoid external C/tree dependencies while providing fast best-price lookup.
  - *Benefit:* Amortized O(1) best bid/ask lookup and simple, auditable state invariants.
- **`collections.deque` for Price-Level Queues**
  - *Decision:* Use a `deque` at each price level instead of a Python `list`.
  - *Reason:* Matching pops the oldest resting order from the front of the queue (`popleft()`).
  - *Benefit:* O(1) FIFO head eviction and O(1) tail insertion for strict time priority.
- **Integer Ticks (`price_ticks`) Instead of `float`**
  - *Decision:* Represent prices as integer multiples of symbol `tick_size` and convert with `decimal.Decimal` only at display/API boundaries.
  - *Reason:* Binary floating-point numbers introduce rounding errors in equality and modulo tick checks.
  - *Benefit:* Exact price comparisons, deterministic tick alignment, and zero rounding drift.
- **Process-Level `RLock` + Compensating Rollback**
  - *Decision:* Serialize state-mutating commands in `OrderService` under a single-process `RLock` and provide an undo callback if PostgreSQL `commit()` fails.
  - *Reason:* In-memory Python state and PostgreSQL do not share a distributed ACID transaction.
  - *Benefit:* Prevents cross-thread race conditions and rolls back in-memory mutations cleanly on DB errors.
- **PostgreSQL + Alembic + Persisted `orders` / `trades`**
  - *Decision:* Persist full order states and trade records in PostgreSQL managed through Alembic migrations.
  - *Reason:* An in-memory-only engine loses all open orders and execution history on restart.
  - *Benefit:* Enforces relational check/FK constraints, supports idempotent retries, serves historical trades from SQL, and reconstructs active books on restart.

---

## Known Limitations and Future Improvements

### Known Limitations
- **Simulation Only:** No broker/FIX connectivity, margin checks, real settlement, or production authentication (`X-Trader-ID` is simulated).
- **Single-Process Constraint:** Must run with `--workers 1`; horizontal scaling across multiple matching processes is not supported.
- **Crash-Window Model:** Uses serialized single-process locking with DB commit + in-memory rollback rather than a replicated write-ahead event log (WAL/Raft).
- **Cancellation Queue Cost:** Cancelling a resting order scans its price-level `deque` in O(Q), which degrades to O(N) if all active orders sit at a single price level.

### Planned Improvements
- Add `IOC` and `FOK` time-in-force support for `LIMIT` orders.
- Replace `deque` per-order cancellation removal with an intrusive doubly-linked list + node map for O(1) worst-case cancellation.
- Add WebSocket market-data and order-update streams to replace 1.5s UI polling.
