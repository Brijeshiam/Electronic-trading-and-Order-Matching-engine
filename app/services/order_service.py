"""Order command and query service coordinating matching engine and PostgreSQL."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from threading import RLock

from sqlalchemy.exc import SQLAlchemyError

from app.core.exceptions import (
    IdempotencyConflictError,
    InvalidOrderError,
    OrderNotCancellableError,
    OrderNotFoundError,
    PersistenceError,
    UnauthorizedOrderActionError,
    ValidationError,
)
from app.domain.enums import OrderStatus
from app.domain.events import CancellationResult, OrderResult
from app.domain.models import (
    OrderSnapshot,
    SubmitOrderCommand,
    validate_order_command,
)
from app.engine.matching_engine import MatchingEngine
from app.persistence.repositories import (
    record_to_order,
    record_to_order_snapshot,
    record_to_trade,
)
from app.persistence.unit_of_work import SqlAlchemyUnitOfWork


def _hash_submit_command(command: SubmitOrderCommand) -> str:
    payload = {
        "trader_id": command.trader_id,
        "symbol": command.symbol,
        "side": command.side.value,
        "order_type": command.order_type.value,
        "quantity": command.quantity,
        "limit_price_ticks": command.limit_price_ticks,
        "time_in_force": command.time_in_force.value if command.time_in_force else None,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class OrderService:
    """Single-process serialized service for order submission, cancellation, and recovery."""

    def __init__(
        self,
        engine: MatchingEngine,
        uow_factory: Callable[[], SqlAlchemyUnitOfWork],
    ) -> None:
        self._engine = engine
        self._uow_factory = uow_factory
        self._command_lock = RLock()

    @property
    def engine(self) -> MatchingEngine:
        """Underlying matching engine instance."""
        return self._engine

    def recover_from_persistence(self) -> int:
        """Rebuild active in-memory order books from persisted active orders on startup."""
        with self._command_lock:
            try:
                with self._uow_factory() as uow:
                    active_records = uow.orders.list_active_orders_ordered()
                    max_order_seq = uow.orders.max_sequence_number()
                    max_trade_seq = uow.trades.max_sequence_number()
            except SQLAlchemyError as exc:
                raise PersistenceError(
                    "Failed to load persisted active orders during startup recovery."
                ) from exc

            for record in active_records:
                self._engine.restore_active_order(record_to_order(record))

            self._engine.set_sequence_watermarks(
                order_sequence=max_order_seq,
                trade_sequence=max_trade_seq,
            )
            return len(active_records)

    def submit_order(
        self,
        command: SubmitOrderCommand,
        *,
        idempotency_key: str | None = None,
    ) -> OrderResult:
        """Validate, match in memory, and persist the order and generated trades."""
        validate_order_command(command, self._engine.symbol_registry)

        normalized_key: str | None = None
        request_hash: str | None = None
        if idempotency_key is not None:
            normalized_key = idempotency_key.strip()
            if not normalized_key:
                raise ValidationError("Idempotency-Key header cannot be blank.")
            if len(normalized_key) > 128:
                raise ValidationError("Idempotency-Key header must be at most 128 characters.")
            request_hash = _hash_submit_command(command)

        with self._command_lock:
            if normalized_key is not None or command.order_id is not None:
                try:
                    with self._uow_factory() as uow:
                        if normalized_key is not None:
                            existing = uow.orders.get_by_idempotency_key(
                                command.trader_id,
                                normalized_key,
                            )
                            if existing is not None:
                                if existing.request_hash != request_hash:
                                    raise IdempotencyConflictError(
                                        f"Idempotency-Key '{normalized_key}' was already used "
                                        "with different order parameters."
                                    )
                                trades = tuple(
                                    record_to_trade(trd)
                                    for trd in uow.trades.list_by_order_id(existing.order_id)
                                )
                                return OrderResult(
                                    order=record_to_order_snapshot(existing),
                                    trades=trades,
                                    accepted=True,
                                )
                        if (
                            command.order_id is not None
                            and uow.orders.get_by_id(command.order_id) is not None
                        ):
                            raise InvalidOrderError(f"Duplicate order_id '{command.order_id}'.")
                except (IdempotencyConflictError, InvalidOrderError):
                    raise
                except SQLAlchemyError as exc:
                    raise PersistenceError(
                        "Failed to verify order pre-conditions against database."
                    ) from exc

            result, modified_resting, rollback_fn = self._engine.submit_order_transactional(command)

            try:
                with self._uow_factory() as uow:
                    uow.orders.add_order(
                        result.order,
                        idempotency_key=normalized_key,
                        request_hash=request_hash,
                    )
                    # Flush incoming order first so foreign keys on trades resolve cleanly.
                    uow.flush()
                    for resting_snap in modified_resting:
                        uow.orders.update_order(resting_snap)
                    if result.trades:
                        uow.trades.add_trades(result.trades)
                    uow.commit()
            except SQLAlchemyError as exc:
                rollback_fn()
                raise PersistenceError(
                    "Failed to persist submitted order and trades; in-memory state rolled back."
                ) from exc

            return result

    def cancel_order(self, order_id: str, trader_id: str) -> CancellationResult:
        """Cancel an eligible active order and persist the updated state."""
        if not isinstance(order_id, str) or not order_id.strip():
            raise ValidationError("order_id must be a non-empty string.")
        if not isinstance(trader_id, str) or not trader_id.strip():
            raise ValidationError("trader_id must be a non-empty string.")

        with self._command_lock:
            result, rollback_fn = self._engine.cancel_order_transactional(order_id, trader_id)
            if not result.cancelled:
                if result.order is None:
                    self._raise_not_found_or_ineligible_from_db(order_id, trader_id)
                if result.order.trader_id != trader_id:
                    raise UnauthorizedOrderActionError(
                        result.reason or "Trader is not authorized to cancel this order."
                    )
                raise OrderNotCancellableError(
                    result.reason or "Order cannot be cancelled in its current status."
                )

            assert result.order is not None
            try:
                with self._uow_factory() as uow:
                    uow.orders.update_order(result.order)
                    uow.commit()
            except SQLAlchemyError as exc:
                rollback_fn()
                raise PersistenceError(
                    "Failed to persist order cancellation; in-memory state rolled back."
                ) from exc

            return result

    def _raise_not_found_or_ineligible_from_db(self, order_id: str, trader_id: str) -> None:
        try:
            with self._uow_factory() as uow:
                record = uow.orders.get_by_id(order_id)
        except SQLAlchemyError as exc:
            raise PersistenceError("Failed to look up order in database.") from exc

        if record is None:
            raise OrderNotFoundError(f"Order '{order_id}' was not found.")
        if record.trader_id != trader_id:
            raise UnauthorizedOrderActionError(
                f"Trader '{trader_id}' is not authorized to cancel order '{order_id}'."
            )
        raise OrderNotCancellableError(
            f"Order '{order_id}' cannot be cancelled in status {record.status}."
        )

    def get_order(self, order_id: str) -> OrderSnapshot:
        """Look up an order's current state from PostgreSQL."""
        if not isinstance(order_id, str) or not order_id.strip():
            raise ValidationError("order_id must be a non-empty string.")
        try:
            with self._uow_factory() as uow:
                record = uow.orders.get_by_id(order_id)
        except SQLAlchemyError as exc:
            raise PersistenceError("Failed to query order from database.") from exc

        if record is None:
            raise OrderNotFoundError(f"Order '{order_id}' was not found.")
        return record_to_order_snapshot(record)

    def list_orders(
        self,
        trader_id: str,
        *,
        symbol: str | None = None,
        status: OrderStatus | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[OrderSnapshot]:
        """List orders belonging to trader_id from PostgreSQL."""
        if symbol is not None:
            self._engine.symbol_registry.get(symbol)
        if limit <= 0:
            raise ValidationError("limit must be positive.")
        if offset < 0:
            raise ValidationError("offset cannot be negative.")

        try:
            with self._uow_factory() as uow:
                records = uow.orders.list_orders(
                    trader_id=trader_id,
                    symbol=symbol,
                    status=status,
                    limit=limit,
                    offset=offset,
                )
        except SQLAlchemyError as exc:
            raise PersistenceError("Failed to list orders from database.") from exc

        return [record_to_order_snapshot(record) for record in records]
