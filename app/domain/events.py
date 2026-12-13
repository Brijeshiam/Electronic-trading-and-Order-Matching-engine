"""Command result types returned by the matching engine."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.exceptions import InvalidQuantityError, ValidationError
from app.domain.models import OrderSnapshot, Trade


@dataclass(frozen=True, slots=True)
class OrderResult:
    """Outcome of submitting an order command."""

    order: OrderSnapshot
    trades: tuple[Trade, ...] = ()
    accepted: bool = True
    rejection_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.accepted and not self.rejection_reason:
            raise ValidationError("Rejected OrderResult must include a rejection_reason.")
        if not self.accepted and self.trades:
            raise ValidationError("Rejected OrderResult cannot contain trades.")


@dataclass(frozen=True, slots=True)
class CancellationResult:
    """Outcome of attempting to cancel an order."""

    order_id: str
    symbol: str | None
    cancelled: bool
    cancelled_quantity: int = 0
    order: OrderSnapshot | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.order_id, str) or not self.order_id.strip():
            raise ValidationError("order_id must be a non-empty string.")
        if isinstance(self.cancelled_quantity, bool) or not isinstance(
            self.cancelled_quantity, int
        ):
            raise InvalidQuantityError("cancelled_quantity must be an integer.")
        if self.cancelled_quantity < 0:
            raise InvalidQuantityError("cancelled_quantity cannot be negative.")
        if self.cancelled and self.cancelled_quantity == 0:
            raise InvalidQuantityError(
                "Successful cancellation must report positive cancelled_quantity."
            )
        if not self.cancelled and not self.reason:
            raise ValidationError("Failed cancellation must include a reason.")
