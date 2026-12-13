# PyExchange — Electronic Trading & Order Matching Engine

[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-REST%20%2B%20OpenAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![SQLAlchemy 2.x](https://img.shields.io/badge/SQLAlchemy-2.x%20%2B%20Alembic-D71F00)](https://www.sqlalchemy.org/)
[![Ruff](https://img.shields.io/badge/code%20style-ruff-261230)](https://docs.astral.sh/ruff/)

**PyExchange** is an educational electronic trading exchange simulator built in Python. It implements a deterministic **price-time priority (FIFO)** order matching engine, integer-tick financial arithmetic, a REST API with OpenAPI documentation, an interactive **Trading Terminal Web UI**, transactional **PostgreSQL** persistence with **Alembic** migrations, and deterministic startup recovery.

> **Simulation Disclaimer:** PyExchange is an **educational simulation only**. It is not production-ready, is not exchange-certified, and must **not** be connected to brokers, used to route real orders, or used with real money.

---

## Key Engineering Highlights

- **Framework-Independent Matching Core (`app/core`, `app/domain`, `app/engine`):** Pure Python standard library (`dataclasses`, `collections.deque`, `heapq`, `decimal.Decimal`, `threading.RLock`) with **zero imports** of FastAPI, Pydantic, or SQLAlchemy — enforced automatically by AST inspection in unit tests.
- **Zero Floating-Point Money Math:** All order prices and executions use strictly validated positive **integer ticks** (`price_ticks`) and positive integer quantities, explicitly rejecting `float` and `bool` inputs at both domain and Pydantic API boundaries.
- **Price-Time Priority & Book Invariants:** Supports `LIMIT` (`GTC`) and `MARKET` (`IOC`, cancelling unfilled remainders), multi-level sweeps, partial fills, owner-checked cancellations preserving `executed_quantity`, and **Hypothesis property-based tests** verifying non-crossed book and fill-accounting invariants after arbitrary command sequences.
- **Explicit Transaction Boundary & DB Rollback:** `OrderService` serializes commands under a single-process `RLock`, persists orders + modified resting orders + trades in a single `SqlAlchemyUnitOfWork` transaction, supports `Idempotency-Key` deduplication/conflict detection (`409`), and invokes a **compensating in-memory undo log** if PostgreSQL `commit()` fails (returning `503` without leaving phantom orders in memory).
- **Deterministic Restart Recovery:** On startup, active (`OPEN` and `PARTIALLY_FILLED`) orders are replayed from PostgreSQL in ascending `sequence_number` order to reconstruct exact FIFO book queues, while sequence watermarks prevent ID/sequence collisions across restarts.
- **Interactive Trading Terminal UI (`/`):** Zero-build dark/light exchange terminal served by FastAPI featuring 4 switchable themes (`Daylight`, `Midnight Navy`, `Amber Terminal`, `Obsidian`), live Canvas execution & bid/ask chart, L2 Depth-of-Market ladder, pre-trade fill estimation, Time & Sales tape, and trader order blotter.

---

## Architecture

```mermaid
flowchart TD
    UI["Trading Terminal UI (HTML/CSS/JS at /)"] -->|HTTP / JSON| API["FastAPI Routes & Strict Pydantic Schemas (app/api/)"]
    Client["REST / curl Clients"] -->|HTTP / JSON| API
    API --> Services["Services Layer & RLock Serialization (app/services/)"]
    Services -->|In-memory matching + rollback log| Engine["MatchingEngine / OrderBook / BookSide (app/engine/)"]
    Services -->|ACID transaction via UnitOfWork| DB["PostgreSQL 16 + Alembic Migrations (app/persistence/)"]
    Engine --> Domain["Pure-Python Domain Models & Tick Validation (app/domain/, app/core/)"]
```

For deeper analysis of Big-O complexity, consistency guarantees, and crash-window tradeoffs, see [docs/architecture.md](docs/architecture.md).

---

## Algorithmic Complexity & Data Structures

Each symbol maintains an isolated `OrderBook` with separate `BUY` and `SELL` `BookSide` structures:

| Operation | Complexity | Implementation Detail |
| --- | --- | --- |
| Best Bid / Best Ask | **O(1)** amortized | Min/max `heapq` of active prices with lazy cleanup of emptied levels |
| Add Resting Limit Order | **O(1)** amortized (`O(log P)` new level) | Appends to `dict[int, deque[Order]]` FIFO queue; maintains cached `_level_totals` |
| Match Incoming Order (`K` fills) | **O(K + E log P)** | Consumes front of best opposite `deque` at resting price (`E` emptied levels) |
| Cancel Order by ID | **O(1)** lookup + **O(Q)** queue removal | `dict[str, Order]` active index + removal from price level of size `Q` |
| Order Book Snapshot | **O(P log P)** | Sorts `P` active price keys and reads O(1) cached `_level_totals` |

---

## Financial & Matching Rules

### Integer Tick Representation (`price_ticks`)
$$\text{Display Price} = \frac{\text{price\_ticks}}{\text{price\_scale}}$$

- Example (`ABC`): `price_scale = 100`, `tick_size = 1` → `10525` ticks = `105.25`.
- Configured symbols in `DEFAULT_SYMBOLS` ([app/core/config.py](app/core/config.py)):
  - `ABC`: `price_scale=100`, `tick_size=1` (increments of `0.01`)
  - `XYZ`: `price_scale=100`, `tick_size=5` (increments of `0.05` — off-tick prices like `10502` are rejected)
  - `DEF`: `price_scale=1000`, `tick_size=10` (increments of `0.010`)

### Matching Behaviour
1. **Priority:** Highest bid / lowest ask first; FIFO (`sequence_number`) at the same price.
2. **Execution Price:** Trades always execute at the **resting order's limit price**.
3. **Remainders:** Unfilled `LIMIT` (`GTC`) quantity rests on the book; `MARKET` (`IOC`) orders consume available opposite liquidity and cancel any unfilled remainder.
4. **Cancellation:** Only the owning `X-Trader-ID` may cancel `OPEN` or `PARTIALLY_FILLED` orders; `executed_quantity` is preserved when cancelling a partially filled order.

---

## Quick Start

### Option 1: Docker Compose (Recommended)

```bash
cp .env.example .env
docker compose up -d --build
```

> If host port `5432` is already in use, override it via `POSTGRES_HOST_PORT=5433 docker compose up -d --build`.

Once healthy, open:
- **Trading Terminal UI:** http://localhost:8000/
- **Interactive Swagger Docs:** http://localhost:8000/docs
- **Health Check:** http://localhost:8000/health

### Option 2: Local Virtual Environment

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -e ".[dev]"
```

Run Alembic migrations and start the single-worker server (with PostgreSQL running and `DATABASE_URL` configured):

```bash
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

> **Single-Worker Requirement:** Always run with `--workers 1`. Because active order books live in process memory, running multiple Uvicorn workers would split matching state across processes.

---

## REST API & Demo

> **Simulated Auth Notice:** Order endpoints require an `X-Trader-ID` header as a lightweight simulated trader identity (`1–64` chars). This is **not** production authentication.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/` | Trading Terminal Web UI |
| `GET` | `/health` | Application & PostgreSQL connectivity health check |
| `POST` | `/api/v1/orders` | Submit `LIMIT` (`GTC`) or `MARKET` (`IOC`) order (supports `Idempotency-Key`) |
| `GET` | `/api/v1/orders` | List persisted orders for `X-Trader-ID` (filterable & paginated) |
| `GET` | `/api/v1/orders/{order_id}` | Query order status, `remaining_quantity`, and `executed_quantity` |
| `DELETE` | `/api/v1/orders/{order_id}` | Cancel an eligible order owned by `X-Trader-ID` |
| `GET` | `/api/v1/market/symbols` | List configured symbols, scales, and tick sizes |
| `GET` | `/api/v1/orderbook/{symbol}` | Get live order book depth snapshot |
| `GET` | `/api/v1/market/quote/{symbol}` | Get best bid, best ask, and spread |
| `GET` | `/api/v1/trades/{symbol}` | Query persisted trades from PostgreSQL (newest first, paginated) |

### Worked `curl` Matching Demo

```bash
# 1. Trader 1 places a resting SELL limit order: 10 ABC @ 101.00 (10100 ticks)
curl -X POST http://localhost:8000/api/v1/orders \
  -H "Content-Type: application/json" \
  -H "X-Trader-ID: trader-1" \
  -d '{
    "symbol": "ABC",
    "side": "SELL",
    "order_type": "LIMIT",
    "quantity": 10,
    "limit_price_ticks": 10100,
    "time_in_force": "GTC"
  }'

# 2. Trader 2 places a crossing BUY limit order: 4 ABC @ 102.00 (10200 ticks)
#    -> Matches 4 units at the RESTING price of 10100 ticks (101.00)
#    -> Buy order: FILLED (0 remaining); Resting sell: PARTIALLY_FILLED (6 remaining)
curl -X POST http://localhost:8000/api/v1/orders \
  -H "Content-Type: application/json" \
  -H "X-Trader-ID: trader-2" \
  -H "Idempotency-Key: demo-buy-1" \
  -d '{
    "symbol": "ABC",
    "side": "BUY",
    "order_type": "LIMIT",
    "quantity": 4,
    "limit_price_ticks": 10200,
    "time_in_force": "GTC"
  }'

# 3. Inspect live depth, quote, and persisted trade tape
curl http://localhost:8000/api/v1/orderbook/ABC
curl http://localhost:8000/api/v1/market/quote/ABC
curl http://localhost:8000/api/v1/trades/ABC
```

---

## Testing, Linting & Benchmark

```bash
# Run full unit, invariant, Hypothesis property-based, and SQLite Alembic integration suite (68 tests)
pytest

# Run integration suite against a dedicated PostgreSQL 16 test database (14 tests)
TEST_DATABASE_URL=postgresql+psycopg://pyexchange:pyexchange_dev_only@localhost:5433/pyexchange_test pytest tests/integration

# Lint & formatting checks
ruff check app tests scripts migrations
ruff format --check app tests scripts migrations

# Repeatable single-process matching benchmark (20,000 deterministic commands)
python scripts/benchmark_matching.py
```

- **Test Coverage Areas:**
  - `tests/unit/` — Domain tick/quantity validation, FIFO priority, price-time matching, multi-level fills, market order remainder cancellation, owner-only cancellation, AST framework-isolation test, deterministic invariants, and Hypothesis randomized command-sequence testing.
  - `tests/integration/` — API request/header validation, idempotency replay & conflict handling, Alembic `upgrade`/`downgrade` cycle, PostgreSQL check & FK constraints, simulated `commit()` failure rollback, and full shutdown/restart book recovery.
- **Continuous Integration:** [.github/workflows/ci.yml](.github/workflows/ci.yml) runs Ruff checks, the full pytest suite, and Alembic + integration tests against a live `postgres:16-alpine` service container.

---

## Project Structure

```text
├── app/
│   ├── core/               # SymbolConfig, SymbolRegistry, integer tick utilities, exceptions
│   ├── domain/             # Pure-Python enums, Order/Trade/Snapshot models, command results
│   ├── engine/             # BookSide, OrderBook, MatchingEngine (with transactional undo)
│   ├── persistence/        # SQLAlchemy 2.x models, repositories, Unit of Work, DB engine
│   ├── services/           # OrderService (locking, idempotency, recovery), MarketDataService
│   ├── api/                # FastAPI dependencies, strict Pydantic schemas, v1 routes
│   ├── ui/                 # Institutional Trading Terminal UI (HTML, CSS themes, Canvas JS)
│   ├── main.py             # FastAPI app factory, lifespan recovery, structured error handlers
│   └── settings.py         # Pydantic environment settings
├── migrations/             # Alembic environment and schema revisions
├── tests/
│   ├── unit/               # Engine, domain, FIFO, partial fill, cancel, Hypothesis invariants
│   └── integration/        # API, Alembic, DB constraints, rollback, restart recovery
├── scripts/                # Deterministic matching engine benchmark
├── docs/                   # Architecture & consistency documentation
├── .github/workflows/      # GitHub Actions CI pipeline
├── Dockerfile
├── compose.yaml
├── alembic.ini
├── pyproject.toml
├── .env.example
└── README.md
```

---

## Known Limitations & Scope

- **Simulation Only:** No broker/FIX gateway, margin/risk checks, real settlement, or production auth.
- **Single-Process Matching:** Active books reside in single-process memory (`--workers 1`); horizontal scaling / distributed matching is intentionally out of scope.
- **Crash-Window Model:** Uses serialized single-process locking + DB commit + compensating in-memory rollback rather than a replicated write-ahead event log (WAL/Raft).
- **Order Types:** Implements `LIMIT` (`GTC`) and `MARKET` (`IOC`); `FOK`, stop, and iceberg orders are not implemented.
