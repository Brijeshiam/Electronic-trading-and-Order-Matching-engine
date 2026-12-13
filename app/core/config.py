"""Symbol configuration and price tick utilities for PyExchange."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.core.exceptions import InvalidPriceError, InvalidSymbolError


def _require_strict_positive_int(value: object, field_name: str) -> int:
    """Validate that a value is a positive integer (rejecting booleans and floats)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidPriceError(f"{field_name} must be an integer, got {type(value).__name__}.")
    if value <= 0:
        raise InvalidPriceError(f"{field_name} must be positive, got {value}.")
    return value


@dataclass(frozen=True, slots=True)
class SymbolConfig:
    """Configuration for a tradable symbol's price representation and tick alignment.

    Prices in the matching engine are represented strictly as integer ticks:
        human_price = Decimal(price_ticks) / Decimal(price_scale)

    For example, with ``price_scale=100`` and ``tick_size=1``, ``10525`` ticks
    represents ``105.25`` and every valid price must be a positive multiple of ``1``.
    With ``price_scale=100`` and ``tick_size=5``, valid prices increment by ``0.05``
    (``5`` ticks).
    """

    symbol: str
    price_scale: int = 100
    tick_size: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.symbol, str) or not self.symbol.strip():
            raise InvalidSymbolError("Symbol must be a non-empty string.")
        if self.symbol != self.symbol.strip() or self.symbol != self.symbol.upper():
            raise InvalidSymbolError(
                f"Symbol '{self.symbol}' must be uppercase without leading or trailing whitespace."
            )
        _require_strict_positive_int(self.price_scale, "price_scale")
        _require_strict_positive_int(self.tick_size, "tick_size")

    def validate_price_ticks(self, price_ticks: object) -> int:
        """Validate that price_ticks is a positive integer aligned to tick_size."""
        ticks = _require_strict_positive_int(price_ticks, "price_ticks")
        if ticks % self.tick_size != 0:
            raise InvalidPriceError(
                f"Price {ticks} ticks for {self.symbol} must be a multiple of "
                f"tick_size={self.tick_size}."
            )
        return ticks

    def is_valid_price_ticks(self, price_ticks: object) -> bool:
        """Return True if price_ticks is a valid aligned price for this symbol."""
        try:
            self.validate_price_ticks(price_ticks)
        except InvalidPriceError:
            return False
        return True

    def ticks_to_decimal(self, price_ticks: object) -> Decimal:
        """Convert validated integer ticks to an exact Decimal display price."""
        ticks = self.validate_price_ticks(price_ticks)
        quantum = Decimal(1) / Decimal(self.price_scale)
        return (Decimal(ticks) / Decimal(self.price_scale)).quantize(quantum)

    def format_tick_delta(self, tick_delta: int) -> Decimal:
        """Convert a non-negative tick difference (e.g. spread) to exact Decimal."""
        if isinstance(tick_delta, bool) or not isinstance(tick_delta, int) or tick_delta < 0:
            raise InvalidPriceError(
                f"tick_delta must be a non-negative integer, got {tick_delta!r}."
            )
        quantum = Decimal(1) / Decimal(self.price_scale)
        return (Decimal(tick_delta) / Decimal(self.price_scale)).quantize(quantum)

    def decimal_to_ticks(self, price: Decimal | str | int) -> int:
        """Convert an exact Decimal, integer, or decimal string to validated integer ticks.

        Python ``float`` inputs are explicitly rejected to avoid binary floating-point
        rounding errors.
        """
        if isinstance(price, float):
            raise InvalidPriceError(
                "Float prices are not permitted; pass Decimal, str, or integer ticks."
            )
        if isinstance(price, bool):
            raise InvalidPriceError("Boolean values are not valid prices.")

        try:
            decimal_price = Decimal(price) if isinstance(price, int) else Decimal(str(price))
        except InvalidOperation as exc:
            raise InvalidPriceError(f"Invalid decimal price: {price!r}.") from exc

        if not decimal_price.is_finite():
            raise InvalidPriceError(f"Price must be finite, got {price!r}.")

        scaled = decimal_price * Decimal(self.price_scale)
        if scaled != scaled.to_integral_value():
            raise InvalidPriceError(
                f"Price {decimal_price} cannot be represented exactly with "
                f"price_scale={self.price_scale}."
            )
        return self.validate_price_ticks(int(scaled))


class SymbolRegistry:
    """Registry of supported symbols and their tick configurations."""

    def __init__(self, configs: tuple[SymbolConfig, ...] | list[SymbolConfig]) -> None:
        if not configs:
            raise InvalidSymbolError("SymbolRegistry requires at least one SymbolConfig.")
        mapping: dict[str, SymbolConfig] = {}
        for config in configs:
            if config.symbol in mapping:
                raise InvalidSymbolError(f"Duplicate symbol configuration for '{config.symbol}'.")
            mapping[config.symbol] = config
        self._configs = mapping

    def get(self, symbol: object) -> SymbolConfig:
        """Look up configuration for a symbol or raise InvalidSymbolError."""
        if not isinstance(symbol, str) or not symbol.strip():
            raise InvalidSymbolError("Symbol must be a non-empty string.")
        config = self._configs.get(symbol)
        if config is None:
            supported = ", ".join(sorted(self._configs))
            raise InvalidSymbolError(
                f"Unsupported symbol '{symbol}'. Supported symbols: {supported}."
            )
        return config

    def is_supported(self, symbol: object) -> bool:
        """Return True if the symbol is registered."""
        return isinstance(symbol, str) and symbol in self._configs

    def symbols(self) -> tuple[str, ...]:
        """Return registered symbols in sorted order."""
        return tuple(sorted(self._configs))


DEFAULT_SYMBOLS = SymbolRegistry(
    [
        SymbolConfig(symbol="ABC", price_scale=100, tick_size=1),
        SymbolConfig(symbol="XYZ", price_scale=100, tick_size=5),
        SymbolConfig(symbol="DEF", price_scale=1000, tick_size=10),
    ]
)
