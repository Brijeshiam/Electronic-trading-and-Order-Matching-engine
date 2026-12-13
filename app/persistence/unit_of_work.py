"""Unit of Work managing SQLAlchemy session and transaction boundaries."""

from __future__ import annotations

from types import TracebackType

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.persistence.repositories import OrderRepository, TradeRepository


class SqlAlchemyUnitOfWork:
    """Explicit transaction boundary over OrderRepository and TradeRepository."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory
        self._session: Session | None = None
        self.orders: OrderRepository
        self.trades: TradeRepository

    def __enter__(self) -> SqlAlchemyUnitOfWork:
        self._session = self._session_factory()
        self.orders = OrderRepository(self._session)
        self.trades = TradeRepository(self._session)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if self._session is None:
            return
        try:
            if exc_type is not None:
                self._session.rollback()
        finally:
            self._session.close()
            self._session = None

    def flush(self) -> None:
        """Flush pending ORM changes to the database without committing."""
        assert self._session is not None
        self._session.flush()

    def commit(self) -> None:
        """Commit the current database transaction."""
        assert self._session is not None
        self._session.commit()

    def rollback(self) -> None:
        """Roll back the current database transaction."""
        assert self._session is not None
        self._session.rollback()

    def ping(self) -> None:
        """Execute a lightweight query to confirm database reachability."""
        assert self._session is not None
        self._session.execute(text("SELECT 1"))
