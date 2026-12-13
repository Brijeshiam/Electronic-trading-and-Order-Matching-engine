"""Shared fixtures for integration tests."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.main import create_app
from app.persistence.database import create_db_engine, create_session_factory
from app.persistence.models import OrderRecord, TradeRecord
from app.settings import AppSettings

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def run_alembic_upgrade(database_url: str, revision: str = "head") -> None:
    """Run Alembic upgrade programmatically against database_url."""
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    cfg.attributes["database_url"] = database_url
    command.upgrade(cfg, revision)


def run_alembic_downgrade(database_url: str, revision: str = "base") -> None:
    """Run Alembic downgrade programmatically against database_url."""
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    cfg.attributes["database_url"] = database_url
    command.downgrade(cfg, revision)


@pytest.fixture
def migrated_db_url(tmp_path: Path) -> Iterator[str]:
    """Provide an isolated migrated database URL for each integration test."""
    external_url = os.environ.get("TEST_DATABASE_URL")
    if external_url:
        run_alembic_upgrade(external_url, "head")
        engine = create_db_engine(external_url)
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            session.execute(delete(TradeRecord))
            session.execute(delete(OrderRecord))
            session.commit()
        yield external_url
        with session_factory() as session:
            session.execute(delete(TradeRecord))
            session.execute(delete(OrderRecord))
            session.commit()
        engine.dispose()
        return

    db_file = tmp_path / "test_pyexchange.db"
    sqlite_url = f"sqlite:///{db_file.as_posix()}"
    run_alembic_upgrade(sqlite_url, "head")
    yield sqlite_url


@pytest.fixture
def client(migrated_db_url: str) -> Iterator[TestClient]:
    """Provide a FastAPI TestClient wired to an isolated migrated database."""
    app = create_app(AppSettings(DATABASE_URL=migrated_db_url))
    with TestClient(app) as test_client:
        yield test_client
