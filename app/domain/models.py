"""Pure Python domain models and validation for PyExchange.

This module intentionally avoids importing FastAPI, Pydantic, or SQLAlchemy
so the matching engine remains independent of web and database frameworks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.core.config import DEFAULT_SYMBOLS, SymbolConfig, SymbolRegistry
from app.core.exceptions import (
    InvalidOrderError,
    InvalidPriceError,
    InvalidQuantityError,
    ValidationError,
)
from app.domain.enums import (
    ACTIVE_ORDER_STATUSES,
    OrderStatus,
    OrderType,
    Side,
    TimeInForce,
)


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def _require_non_empty_str(
    value: object,
    field_name: str,
    exc_type: type[ValidationError] = ValidationError,
) -> str:
    if not isinstance(value, str) or not value.strip():
        raise exc_type(f"{field_name} must be a non-empty string.")
    if value != value.strip():
        raise exc_type(f"{field_name} must not have leading or trailing whitespace.")
    return value


def _require_strict_int(
    value: object,
    field_name: str,
    *,
    min_value: int,
    exc_type: type[ValidationError],
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise exc_type(f"{field_name} must be an integer, got {type(value).__name__}.")
    if value < min_value:
        comparator = "positive" if min_value == 1 else f">= {min_value}"
        raise exc_type(f"{field_name} must be {comparator}, got {value}.")
    return value


def _require_utc_datetime(value: object, field_name: str) -> datetime:
    if not isinstance(value, datetime):
        raise ValidationError(f"{field_name} must be a datetime instance.")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError(f"{field_name} must be timezone-aware.")
    return value


def _validate_order_shape(
    *,
    order_type: object,
    side: object,
    quantity: object,
    limit_price_ticks: object,
    time_in_force: object,
) -> tuple[Side, OrderType, int, int | None, TimeInForce]:
    if not isinstance(side, Side):
        raise InvalidOrderError(f"side must be a Side enum value, got {side!r}.")
    if not isinstance(order_type, OrderType):
        raise InvalidOrderError(f"order_type must be an OrderType enum value, got {order_type!r}.")

    validated_qty = _require_strict_int(
        quantity,
        "quantity",
        min_value=1,
        exc_type=InvalidQuantityError,
    )

    if order_type == OrderType.LIMIT:
        if limit_price_ticks is None:
            raise InvalidPriceError("limit_price_ticks is required for LIMIT orders.")
        validated_price = _require_strict_int(
            limit_price_ticks,
            "limit_price_ticks",
            min_value=1,
            exc_type=InvalidPriceError,
        )
        resolved_tif = TimeInForce.GTC if time_in_force is None else time_in_force
        if not isinstance(resolved_tif, TimeInForce):
            raise InvalidOrderError(
                f"time_in_force must be a TimeInForce enum value, got {resolved_tif!r}."
            )
        if resolved_tif != TimeInForce.GTC:
            raise InvalidOrderError(
                f"LIMIT orders in Level 1 only support GTC time-in-force, got {resolved_tif.value}."
            )
        return side, order_type, validated_qty, validated_price, resolved_tif

    # MARKET order
    if limit_price_ticks is not None:
        raise InvalidPriceError("limit_price_ticks must be omitted (None) for MARKET orders.")
    resolved_tif = TimeInForce.IOC if time_in_force is None else time_in_force
    if not isinstance(resolved_tif, TimeInForce):
        raise InvalidOrderError(
            f"time_in_force must be a TimeInForce enum value, got {resolved_tif!r}."
        )
    if resolved_tif != TimeInForce.IOC:
        raise InvalidOrderError(
            f"MARKET orders cannot rest on the book and must use IOC, got {resolved_tif.value}."
        )
    return side, order_type, validated_qty, None, resolved_tif


@dataclass(frozen=True, slots=True)
class SubmitOrderCommand:
    """Command to submit a new order to the matching engine."""

    trader_id: str
    symbol: str
    side: Side
    order_type: OrderType
    quantity: int
    limit_price_ticks: int | None = None
    time_in_force: TimeInForce | None = None
    order_id: str | None = None

    def __post_init__(self) -> None:
        _require_non_empty_str(self.trader_id, "trader_id", InvalidOrderError)
        _require_non_empty_str(self.symbol, "symbol", InvalidOrderError)
        if self.order_id is not None:
            _require_non_empty_str(self.order_id, "order_id", InvalidOrderError)

        _, _, _, _, resolved_tif = _validate_order_shape(
            order_type=self.order_type,
            side=self.side,
            quantity=self.quantity,
            limit_price_ticks=self.limit_price_ticks,
            time_in_force=self.time_in_force,
        )
        if self.time_in_force is None:
            object.__setattr__(self, "time_in_force", resolved_tif)

    def validate(self, symbol_registry: SymbolRegistry = DEFAULT_SYMBOLS) -> SymbolConfig:
        """Validate symbol existence and tick-size alignment against symbol_registry."""
        return validate_order_command(self, symbol_registry)


def validate_order_command(
    command: SubmitOrderCommand,
    symbol_registry: SymbolRegistry = DEFAULT_SYMBOLS,
) -> SymbolConfig:
    """Validate an order command against the configured symbol table."""
    symbol_config = symbol_registry.get(command.symbol)
    if command.order_type == OrderType.LIMIT:
        symbol_config.validate_price_ticks(command.limit_price_ticks)
    return symbol_config


@dataclass(frozen=True, slots=True)
class OrderSnapshot:
    """Immutable view of an order's state."""

    order_id: str
    trader_id: str
    symbol: str
    side: Side
    order_type: OrderType
    quantity: int
    remaining_quantity: int
    limit_price_ticks: int | None
    status: OrderStatus
    time_in_force: TimeInForce
    sequence_number: int
    created_at: datetime
    updated_at: datetime
    filled_quantity: int | None = None

    def __post_init__(self) -> None:
        if self.filled_quantity is None:
            object.__setattr__(self, "filled_quantity", self.quantity - self.remaining_quantity)

    @property
    def executed_quantity(self) -> int:
        """Total quantity executed so far."""
        assert self.filled_quantity is not None
        return self.filled_quantity

    @property
    def is_active(self) -> bool:
        """True if the order can still rest or match on the book."""
        return self.status in ACTIVE_ORDER_STATUSES and self.remaining_quantity > 0


@dataclass(slots=True)
class Order:
    """Domain entity representing an exchange order."""

    order_id: str
    trader_id: str
    symbol: str
    side: Side
    order_type: OrderType
    quantity: int
    remaining_quantity: int
    limit_price_ticks: int | None
    status: OrderStatus
    time_in_force: TimeInForce
    sequence_number: int
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    filled_quantity: int | None = None

    def __post_init__(self) -> None:
        _require_non_empty_str(self.order_id, "order_id", InvalidOrderError)
        _require_non_empty_str(self.trader_id, "trader_id", InvalidOrderError)
        _require_non_empty_str(self.symbol, "symbol", InvalidOrderError)

        _validate_order_shape(
            order_type=self.order_type,
            side=self.side,
            quantity=self.quantity,
            limit_price_ticks=self.limit_price_ticks,
            time_in_force=self.time_in_force,
        )

        if not isinstance(self.status, OrderStatus):
            raise InvalidOrderError(
                f"status must be an OrderStatus enum value, got {self.status!r}."
            )

        remaining = _require_strict_int(
            self.remaining_quantity,
            "remaining_quantity",
            min_value=0,
            exc_type=InvalidQuantityError,
        )
        if remaining > self.quantity:
            raise InvalidQuantityError(
                f"remaining_quantity ({remaining}) cannot exceed quantity ({self.quantity})."
            )

        if self.filled_quantity is None:
            self.filled_quantity = self.quantity - remaining
        else:
            filled = _require_strict_int(
                self.filled_quantity,
                "filled_quantity",
                min_value=0,
                exc_type=InvalidQuantityError,
            )
            if filled + remaining > self.quantity:
                raise InvalidQuantityError(
                    f"filled_quantity ({filled}) + remaining_quantity ({remaining}) "
                    f"cannot exceed quantity ({self.quantity})."
                )

        _require_strict_int(
            self.sequence_number,
            "sequence_number",
            min_value=0,
            exc_type=InvalidOrderError,
        )
        _require_utc_datetime(self.created_at, "created_at")
        _require_utc_datetime(self.updated_at, "updated_at")
        if self.updated_at < self.created_at:
            raise InvalidOrderError("updated_at cannot be earlier than created_at.")

        if self.status == OrderStatus.FILLED and remaining != 0:
            raise InvalidOrderError("FILLED orders must have remaining_quantity == 0.")
        if self.status == OrderStatus.FILLED and self.filled_quantity != self.quantity:
            raise InvalidOrderError("FILLED orders must have filled_quantity == quantity.")
        if self.status in ACTIVE_ORDER_STATUSES and remaining == 0:
            raise InvalidOrderError(
                f"Active order with status {self.status.value} must have remaining_quantity > 0."
            )
        if self.status == OrderStatus.OPEN and self.filled_quantity != 0:
            raise InvalidOrderError("OPEN orders must have filled_quantity == 0.")
        if self.status == OrderStatus.PARTIALLY_FILLED and remaining == self.quantity:
            raise InvalidOrderError(
                "PARTIALLY_FILLED order must have remaining_quantity < quantity."
            )

    @property
    def executed_quantity(self) -> int:
        """Total quantity executed so far."""
        assert self.filled_quantity is not None
        return self.filled_quantity

    @property
    def is_active(self) -> bool:
        """True if the order is eligible to rest or match on the book."""
        return self.status in ACTIVE_ORDER_STATUSES and self.remaining_quantity > 0

    def to_snapshot(self) -> OrderSnapshot:
        """Return an immutable snapshot of this order."""
        return OrderSnapshot(
            order_id=self.order_id,
            trader_id=self.trader_id,
            symbol=self.symbol,
            side=self.side,
            order_type=self.order_type,
            quantity=self.quantity,
            remaining_quantity=self.remaining_quantity,
            limit_price_ticks=self.limit_price_ticks,
            status=self.status,
            time_in_force=self.time_in_force,
            sequence_number=self.sequence_number,
            created_at=self.created_at,
            updated_at=self.updated_at,
            filled_quantity=self.filled_quantity,
        )


@dataclass(frozen=True, slots=True)
class Trade:
    """Executed trade between a resting order and an incoming order."""

    trade_id: str
    symbol: str
    buy_order_id: str
    sell_order_id: str
    price_ticks: int
    quantity: int
    sequence_number: int
    executed_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        _require_non_empty_str(self.trade_id, "trade_id")
        _require_non_empty_str(self.symbol, "symbol")
        _require_non_empty_str(self.buy_order_id, "buy_order_id")
        _require_non_empty_str(self.sell_order_id, "sell_order_id")
        if self.buy_order_id == self.sell_order_id:
            raise InvalidOrderError("buy_order_id and sell_order_id must be distinct.")
        _require_strict_int(
            self.price_ticks,
            "price_ticks",
            min_value=1,
            exc_type=InvalidPriceError,
        )
        _require_strict_int(
            self.quantity,
            "quantity",
            min_value=1,
            exc_type=InvalidQuantityError,
        )
        _require_strict_int(
            self.sequence_number,
            "sequence_number",
            min_value=1,
            exc_type=ValidationError,
        )
        _require_utc_datetime(self.executed_at, "executed_at")


@dataclass(frozen=True, slots=True)
class PriceLevelSnapshot:
    """Aggregated resting volume at a single price level."""

    price_ticks: int
    total_quantity: int
    order_count: int

    def __post_init__(self) -> None:
        _require_strict_int(
            self.price_ticks,
            "price_ticks",
            min_value=1,
            exc_type=InvalidPriceError,
        )
        _require_strict_int(
            self.total_quantity,
            "total_quantity",
            min_value=1,
            exc_type=InvalidQuantityError,
        )
        _require_strict_int(
            self.order_count,
            "order_count",
            min_value=1,
            exc_type=ValidationError,
        )


@dataclass(frozen=True, slots=True)
class OrderBookSnapshot:
    """Point-in-time snapshot of a symbol's bid and ask price levels."""

    symbol: str
    bids: tuple[PriceLevelSnapshot, ...]
    asks: tuple[PriceLevelSnapshot, ...]
    sequence_number: int = 0
    timestamp: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        _require_non_empty_str(self.symbol, "symbol")
        _require_strict_int(
            self.sequence_number,
            "sequence_number",
            min_value=0,
            exc_type=ValidationError,
        )
        _require_utc_datetime(self.timestamp, "timestamp")

        for idx in range(1, len(self.bids)):
            if self.bids[idx].price_ticks >= self.bids[idx - 1].price_ticks:
                raise ValidationError("Bid levels must be strictly descending by price_ticks.")

        for idx in range(1, len(self.asks)):
            if self.asks[idx].price_ticks <= self.asks[idx - 1].price_ticks:
                raise ValidationError("Ask levels must be strictly ascending by price_ticks.")

        if self.bids and self.asks and self.bids[0].price_ticks >= self.asks[0].price_ticks:
            raise ValidationError(
                "OrderBookSnapshot cannot be crossed: best bid must be below best ask."
            )

    @property
    def best_bid_ticks(self) -> int | None:
        """Highest resting bid price in ticks, or None if no bids."""
        return self.bids[0].price_ticks if self.bids else None

    @property
    def best_ask_ticks(self) -> int | None:
        """Lowest resting ask price in ticks, or None if no asks."""
        return self.asks[0].price_ticks if self.asks else None

    @property
    def spread_ticks(self) -> int | None:
        """Difference between best ask and best bid in ticks, or None if either side is empty."""
        if not self.bids or not self.asks:
            return None
        return self.asks[0].price_ticks - self.bids[0].price_ticks
