"""Integration tests for Alembic migrations, DB constraints, and failure rollback."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.persistence.database import create_db_engine, create_session_factory
from app.persistence.models import OrderRecord, TradeRecord
from app.persistence.unit_of_work import SqlAlchemyUnitOfWork
from tests.conftest import run_alembic_downgrade, run_alembic_upgrade


class TestPersistenceAndConstraints:
    def test_alembic_upgrade_downgrade_cycle(self, tmp_path: Path) -> None:
        db_url = f"sqlite:///{(tmp_path / 'mig_test.db').as_posix()}"
        run_alembic_upgrade(db_url, "head")

        engine = create_db_engine(db_url)
        tables = set(inspect(engine).get_table_names())
        assert {"orders", "trades", "alembic_version"} <= tables

        run_alembic_downgrade(db_url, "base")
        tables_after_down = set(inspect(engine).get_table_names())
        assert "orders" not in tables_after_down
        assert "trades" not in tables_after_down

        run_alembic_upgrade(db_url, "head")
        tables_after_reup = set(inspect(engine).get_table_names())
        assert {"orders", "trades"} <= tables_after_reup
        engine.dispose()

    def test_database_constraints_reject_invalid_rows(self, migrated_db_url: str) -> None:
        engine = create_db_engine(migrated_db_url)
        session_factory = create_session_factory(engine)
        now = datetime.now(UTC)

        with session_factory() as session:
            # remaining_quantity > original_quantity violates check constraint
            session.add(
                OrderRecord(
                    order_id="bad-1",
                    trader_id="t1",
                    symbol="ABC",
                    side="BUY",
                    order_type="LIMIT",
                    limit_price_ticks=10000,
                    original_quantity=5,
                    remaining_quantity=6,
                    filled_quantity=0,
                    status="OPEN",
                    time_in_force="GTC",
                    sequence_number=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            with pytest.raises(IntegrityError):
                session.commit()
            session.rollback()

            # Trade referencing nonexistent order violates FK constraint
            session.add(
                TradeRecord(
                    trade_id="bad-trd-1",
                    symbol="ABC",
                    buy_order_id="missing-buy",
                    sell_order_id="missing-sell",
                    price_ticks=10000,
                    quantity=1,
                    sequence_number=1,
                    executed_at=now,
                )
            )
            with pytest.raises(IntegrityError):
                session.commit()
            session.rollback()

        engine.dispose()

    def test_db_failure_rolls_back_in_memory_submit_and_cancel(
        self,
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Place a valid resting sell order first
        resting = client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "seller-1"},
            json={
                "symbol": "ABC",
                "side": "SELL",
                "order_type": "LIMIT",
                "quantity": 10,
                "limit_price_ticks": 10100,
            },
        )
        assert resting.status_code == 201
        resting_id = resting.json()["order"]["order_id"]

        # Simulate DB commit failure on crossing buy submission
        def failing_commit(_self: SqlAlchemyUnitOfWork) -> None:
            raise SQLAlchemyError("simulated commit failure")

        monkeypatch.setattr(SqlAlchemyUnitOfWork, "commit", failing_commit)

        failed_buy = client.post(
            "/api/v1/orders",
            headers={"X-Trader-ID": "buyer-1"},
            json={
                "symbol": "ABC",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 6,
                "limit_price_ticks": 10100,
            },
        )
        assert failed_buy.status_code == 503
        assert failed_buy.json()["error"]["code"] == "PersistenceError"

        # In-memory book must still show the full resting sell order of 10!
        book = client.get("/api/v1/orderbook/ABC").json()
        assert [(lvl["price_ticks"], lvl["total_quantity"]) for lvl in book["asks"]] == [
            (10100, 10)
        ]
        assert book["bids"] == []

        # Failed cancellation must also keep the resting order active in memory
        failed_cancel = client.delete(
            f"/api/v1/orders/{resting_id}",
            headers={"X-Trader-ID": "seller-1"},
        )
        assert failed_cancel.status_code == 503

        book_after_cancel_fail = client.get("/api/v1/orderbook/ABC").json()
        assert [
            (lvl["price_ticks"], lvl["total_quantity"]) for lvl in book_after_cancel_fail["asks"]
        ] == [(10100, 10)]
