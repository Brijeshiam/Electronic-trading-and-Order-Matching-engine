# PyExchange — FinTech Order Matching Engine (Simulator)

PyExchange is an educational electronic trading exchange simulator built with Python 3.12+, FastAPI, SQLAlchemy 2.x, Alembic, and PostgreSQL. It maintains per-symbol order books, matches `LIMIT` and `MARKET` orders using **price-time priority**, records trades, persists state to PostgreSQL, and reconstructs active order books on restart.

> **Simulation Disclaimer:** This project is a **simulation only**. It is not production-ready, is not exchange-certified, and must **not** be connected to brokers, used to route real orders, or used with real money.

---

## Architecture Overview

- **Pure-Python Matching Engine (`app/core/`, `app/domain/`, `app/engine/`)**: Framework-independent domain models, integer-tick validation, `BookSide` (`dict[int, deque[Order]]` + lazy-deletion `heapq`), `OrderBook`, and thread-safe `MatchingEngine`. Zero imports of FastAPI, Pydantic, or SQLAlchemy.
- **Persistence & Migrations (`app/persistence/`, `migrations/`)**: SQLAlchemy 2.x ORM models (`orders` and `trades` tables with check/unique/FK constraints and indexes), `SqlAlchemyUnitOfWork`, and Alembic migrations.
- **Application Services (`app/services/`)**: `OrderService` (single-process `RLock` serialization, DB failure rollback, idempotency keys, startup recovery) and `MarketDataService` (live depth + DB trade history).
- **REST API & Web UI (`app/api/`, `app/ui/`, `app/main.py`)**: FastAPI endpoints, strict Pydantic schemas, simulated `X-Trader-ID` identity header, structured JSON errors, OpenAPI documentation (`/docs`, `/openapi.json`), and a dark-mode Trading Terminal UI served at `/`.

For deeper notes on complexity, transaction boundaries, and crash-window limitations, see [docs/architecture.md](docs/architecture.md).

---

## Price Representation & Matching Rules

### Integer Ticks (`price_ticks`)
- Python `float` is **never** used for order prices, quantities, or trade calculations.
- Prices are positive integer ticks (`price_ticks`), and quantities are positive integers.
- Each symbol defines `price_scale` and `tick_size` in `app/core/config.py`:
  $$\text{human\_price} = \frac{\text{price\_ticks}}{\text{price\_scale}}$$
  For example, `10525` ticks with `price_scale=100` represents `105.25`.
- Default symbols:
  - `ABC`: `price_scale=100`, `tick_size=1` (increments of `0.01`, e.g. `10100` = `101.00`)
  - `XYZ`: `price_scale=100`, `tick_size=5` (increments of `0.05`, e.g. `10505` = `105.05`; `10502` is rejected)
  - `DEF`: `price_scale=1000`, `tick_size=10` (increments of `0.010`)

### Price-Time Priority Rules
1. **Best Bid / Best Ask**: Highest resting buy price / lowest resting sell price.
2. **FIFO at Same Price**: Earlier-accepted resting orders execute first.
3. **Crossing & Execution Price**:
   - A `BUY` limit order crosses if `limit_price_ticks >= best_ask`.
   - A `SELL` limit order crosses if `limit_price_ticks <= best_bid`.
   - Trades always execute at the **resting order's price**.
4. **Remainders**:
   - Unfilled `GTC` `LIMIT` remainders rest on the book.
   - `MARKET` orders consume available liquidity and cancel any unfilled remainder (they never rest).
5. **Cancellation**:
   - Only the owning `trader_id` may cancel an `OPEN` or `PARTIALLY_FILLED` order.
   - Cancelling a partially filled order preserves its `executed_quantity` and cancels only `remaining_quantity`.

### Worked Matching Example
1. `trader-1` submits `SELL LIMIT ABC qty=10 @ 10100` (`GTC`) -> No bids exist, so it rests (`OPEN`, `remaining_quantity=10`).
2. `trader-2` submits `BUY LIMIT ABC qty=4 @ 10200` (`GTC`) -> Crosses the resting ask (`10200 >= 10100`).
   - **Trade created**: `quantity=4`, `price_ticks=10100` (resting price), `price="101.00"`.
   - `trader-2`'s buy order is `FILLED` (`remaining_quantity=0`, `executed_quantity=4`).
   - `trader-1`'s resting sell order is `PARTIALLY_FILLED` (`remaining_quantity=6`, `executed_quantity=4`).
   - **Order book state**: `asks=[{price_ticks: 10100, total_quantity: 6, order_count: 1}]`, `bids=[]`.

---

## Setup & Running Locally

### Option 1: Docker Compose (Recommended for API + PostgreSQL)

```bash
cp .env.example .env
docker compose up --build
```

The API container automatically runs `alembic upgrade head` and starts Uvicorn with `--workers 1` on `http://localhost:8000`.

### Option 2: Local Python Virtual Environment

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -e ".[dev]"
```

Run migrations and start the API (with PostgreSQL running and `DATABASE_URL` set):

```bash
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

> **Important:** Always run with `--workers 1`. Multiple worker processes would maintain separate in-memory order books and produce inconsistent matching state.

---

## API Endpoints & `curl` Demo

> **Simulated Auth Notice:** Order endpoints require an `X-Trader-ID` header as a simulated development identity. This is **not** production authentication.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Application & database health check |
| `POST` | `/api/v1/orders` | Submit a `LIMIT` or `MARKET` order (supports `Idempotency-Key`) |
| `GET` | `/api/v1/orders` | List orders for the `X-Trader-ID` trader (paginated) |
| `GET` | `/api/v1/orders/{order_id}` | Query order status and quantities |
| `DELETE` | `/api/v1/orders/{order_id}` | Cancel an eligible order owned by `X-Trader-ID` |
| `GET` | `/api/v1/orderbook/{symbol}` | Get current order book depth snapshot |
| `GET` | `/api/v1/trades/{symbol}` | Get recent persisted trades (newest first, paginated) |
| `GET` | `/api/v1/market/quote/{symbol}` | Get best bid, best ask, and spread |

### Demo Commands

```bash
# 1. Check health
curl http://localhost:8000/health

# 2. Submit a resting sell limit order (price 101.00 = 10100 ticks)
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

# 3. Submit a crossing buy limit order (executes 4 @ 10100)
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

# 4. Inspect live order book, quote, and persisted trades
curl http://localhost:8000/api/v1/orderbook/ABC
curl http://localhost:8000/api/v1/market/quote/ABC
curl http://localhost:8000/api/v1/trades/ABC
```

---

## Tests, Linting & Benchmark

```bash
# Run all unit, invariant, Hypothesis property-based, and integration tests
pytest

# Run integration tests against a dedicated PostgreSQL test database
# TEST_DATABASE_URL=postgresql+psycopg://pyexchange:pyexchange_dev_only@localhost:5432/pyexchange_test pytest tests/integration

# Format & lint checks
ruff format --check app tests scripts migrations
ruff check app tests scripts migrations

# Run repeatable Level 1 matching benchmark (20,000 deterministic commands)
python scripts/benchmark_matching.py
```

---

## Known Limitations

- **Simulation only**: No broker connectivity, real settlement, risk limits, or production auth.
- **Single-process in-memory book**: Does not support multi-worker Uvicorn or distributed matching nodes.
- **Educational durability**: Uses serialized single-process command locking with compensating in-memory rollback on DB errors and startup recovery from active orders, rather than a replicated WAL/event-sourced engine.
- **Level 1+2 order types**: Supports `LIMIT` (`GTC`) and `MARKET` (`IOC`) orders only (`FOK` and stop/iceberg orders are out of scope).
