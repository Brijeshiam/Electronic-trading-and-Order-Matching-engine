"""Unit tests for Milestone 1.1 domain models, ticks, and validation."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.config import DEFAULT_SYMBOLS, SymbolConfig, SymbolRegistry
from app.core.exceptions import (
    InvalidOrderError,
    InvalidPriceError,
    InvalidQuantityError,
    InvalidSymbolError,
    ValidationError,
)
from app.domain.enums import OrderStatus, OrderType, Side, TimeInForce
from app.domain.events import CancellationResult, OrderResult
from app.domain.models import (
    Order,
    OrderBookSnapshot,
    PriceLevelSnapshot,
    SubmitOrderCommand,
    Trade,
    validate_order_command,
)


class TestSymbolConfigAndRegistry:
    def test_tick_validation_and_decimal_conversion(self) -> None:
        config = SymbolConfig(symbol="ABC", price_scale=100, tick_size=1)
        assert config.validate_price_ticks(10525) == 10525
        assert config.is_valid_price_ticks(10525) is True
        assert config.ticks_to_decimal(10525) == Decimal("105.25")
        assert config.decimal_to_ticks(Decimal("105.25")) == 10525
        assert config.decimal_to_ticks("105.25") == 10525

    def test_multi_tick_size_alignment(self) -> None:
        config = SymbolConfig(symbol="XYZ", price_scale=100, tick_size=5)
        assert config.validate_price_ticks(10505) == 10505
        assert config.is_valid_price_ticks(10502) is False
        with pytest.raises(InvalidPriceError, match="tick_size=5"):
            config.validate_price_ticks(10502)

    @pytest.mark.parametrize("bad_price", [105.25, True, False, 0, -100, "10525"])
    def test_reject_invalid_price_ticks_types_and_values(self, bad_price: object) -> None:
        config = SymbolConfig(symbol="ABC", price_scale=100, tick_size=1)
        with pytest.raises(InvalidPriceError):
            config.validate_price_ticks(bad_price)

    def test_reject_float_and_inexact_decimal_in_decimal_to_ticks(self) -> None:
        config = SymbolConfig(symbol="ABC", price_scale=100, tick_size=1)
        with pytest.raises(InvalidPriceError, match="Float prices"):
            config.decimal_to_ticks(105.25)  # type: ignore[arg-type]
        with pytest.raises(InvalidPriceError, match="cannot be represented"):
            config.decimal_to_ticks(Decimal("105.255"))

    def test_symbol_config_validation(self) -> None:
        with pytest.raises(InvalidSymbolError):
            SymbolConfig(symbol="", price_scale=100, tick_size=1)
        with pytest.raises(InvalidSymbolError):
            SymbolConfig(symbol="abc", price_scale=100, tick_size=1)
        with pytest.raises(InvalidPriceError):
            SymbolConfig(symbol="ABC", price_scale=0, tick_size=1)
        with pytest.raises(InvalidPriceError):
            SymbolConfig(symbol="ABC", price_scale=100, tick_size=0)

    def test_symbol_registry_lookup_and_errors(self) -> None:
        assert DEFAULT_SYMBOLS.is_supported("ABC") is True
        assert DEFAULT_SYMBOLS.get("ABC").tick_size == 1
        assert DEFAULT_SYMBOLS.get("XYZ").tick_size == 5
        assert DEFAULT_SYMBOLS.symbols() == ("ABC", "DEF", "XYZ")

        with pytest.raises(InvalidSymbolError, match="Unsupported symbol"):
            DEFAULT_SYMBOLS.get("UNKNOWN")
        with pytest.raises(InvalidSymbolError):
            SymbolRegistry([])
        with pytest.raises(InvalidSymbolError, match="Duplicate"):
            SymbolRegistry([SymbolConfig("ABC"), SymbolConfig("ABC")])


class TestSubmitOrderCommandValidation:
    def test_valid_limit_order_defaults_to_gtc(self) -> None:
        cmd = SubmitOrderCommand(
            trader_id="trader-1",
            symbol="ABC",
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=10,
            limit_price_ticks=10100,
        )
        assert cmd.time_in_force == TimeInForce.GTC
        cfg = validate_order_command(cmd, DEFAULT_SYMBOLS)
        assert cfg.symbol == "ABC"

    def test_valid_market_order_defaults_to_ioc(self) -> None:
        cmd = SubmitOrderCommand(
            trader_id="trader-2",
            symbol="XYZ",
            side=Side.SELL,
            order_type=OrderType.MARKET,
            quantity=5,
        )
        assert cmd.time_in_force == TimeInForce.IOC
        assert cmd.limit_price_ticks is None
        cfg = cmd.validate(DEFAULT_SYMBOLS)
        assert cfg.symbol == "XYZ"

    @pytest.mark.parametrize("bad_qty", [0, -1, 1.5, True, False, "10"])
    def test_reject_invalid_quantities(self, bad_qty: object) -> None:
        with pytest.raises(InvalidQuantityError):
            SubmitOrderCommand(
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=bad_qty,  # type: ignore[arg-type]
                limit_price_ticks=10100,
            )

    def test_limit_order_requires_valid_price_ticks(self) -> None:
        with pytest.raises(InvalidPriceError, match="required for LIMIT"):
            SubmitOrderCommand(
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=10,
                limit_price_ticks=None,
            )

        with pytest.raises(InvalidPriceError):
            SubmitOrderCommand(
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=10,
                limit_price_ticks=101.5,  # type: ignore[arg-type]
            )

    def test_market_order_rejects_limit_price_and_gtc(self) -> None:
        with pytest.raises(InvalidPriceError, match="omitted"):
            SubmitOrderCommand(
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.MARKET,
                quantity=10,
                limit_price_ticks=10100,
            )

        with pytest.raises(InvalidOrderError, match="IOC"):
            SubmitOrderCommand(
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.MARKET,
                quantity=10,
                time_in_force=TimeInForce.GTC,
            )

    def test_limit_order_rejects_unsupported_tif_in_level1(self) -> None:
        with pytest.raises(InvalidOrderError, match="GTC"):
            SubmitOrderCommand(
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=10,
                limit_price_ticks=10100,
                time_in_force=TimeInForce.IOC,
            )

    def test_reject_unknown_symbol_and_misaligned_tick_price(self) -> None:
        unknown_sym_cmd = SubmitOrderCommand(
            trader_id="trader-1",
            symbol="NOPE",
            side=Side.BUY,
            order_type=OrderType.MARKET,
            quantity=5,
        )
        with pytest.raises(InvalidSymbolError):
            validate_order_command(unknown_sym_cmd, DEFAULT_SYMBOLS)

        misaligned_cmd = SubmitOrderCommand(
            trader_id="trader-1",
            symbol="XYZ",
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=5,
            limit_price_ticks=10102,
        )
        with pytest.raises(InvalidPriceError, match="tick_size=5"):
            validate_order_command(misaligned_cmd, DEFAULT_SYMBOLS)

    def test_reject_blank_identifiers(self) -> None:
        with pytest.raises(InvalidOrderError, match="trader_id"):
            SubmitOrderCommand(
                trader_id="   ",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.MARKET,
                quantity=5,
            )
        with pytest.raises(InvalidOrderError, match="order_id"):
            SubmitOrderCommand(
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.MARKET,
                quantity=5,
                order_id=" ord-1",
            )


class TestDomainModels:
    def test_order_lifecycle_properties_and_snapshot(self) -> None:
        now = datetime.now(UTC)
        order = Order(
            order_id="ord-1",
            trader_id="trader-1",
            symbol="ABC",
            side=Side.SELL,
            order_type=OrderType.LIMIT,
            quantity=10,
            remaining_quantity=6,
            limit_price_ticks=10100,
            status=OrderStatus.PARTIALLY_FILLED,
            time_in_force=TimeInForce.GTC,
            sequence_number=1,
            created_at=now,
            updated_at=now,
        )
        assert order.executed_quantity == 4
        assert order.is_active is True

        snap = order.to_snapshot()
        assert snap.executed_quantity == 4
        assert snap.is_active is True
        assert snap.order_id == "ord-1"

    def test_order_invariant_checks(self) -> None:
        now = datetime.now(UTC)
        with pytest.raises(InvalidQuantityError, match="cannot exceed"):
            Order(
                order_id="ord-1",
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=5,
                remaining_quantity=6,
                limit_price_ticks=10100,
                status=OrderStatus.OPEN,
                time_in_force=TimeInForce.GTC,
                sequence_number=1,
                created_at=now,
                updated_at=now,
            )

        with pytest.raises(InvalidOrderError, match="remaining_quantity == 0"):
            Order(
                order_id="ord-1",
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=5,
                remaining_quantity=1,
                limit_price_ticks=10100,
                status=OrderStatus.FILLED,
                time_in_force=TimeInForce.GTC,
                sequence_number=1,
                created_at=now,
                updated_at=now,
            )

        with pytest.raises(InvalidOrderError, match="filled_quantity == quantity"):
            Order(
                order_id="ord-1",
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=5,
                remaining_quantity=0,
                filled_quantity=3,
                limit_price_ticks=10100,
                status=OrderStatus.FILLED,
                time_in_force=TimeInForce.GTC,
                sequence_number=1,
                created_at=now,
                updated_at=now,
            )

        with pytest.raises(InvalidOrderError, match="filled_quantity == 0"):
            Order(
                order_id="ord-1",
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=5,
                remaining_quantity=3,
                filled_quantity=2,
                limit_price_ticks=10100,
                status=OrderStatus.OPEN,
                time_in_force=TimeInForce.GTC,
                sequence_number=1,
                created_at=now,
                updated_at=now,
            )

        with pytest.raises(InvalidOrderError, match="remaining_quantity > 0"):
            Order(
                order_id="ord-1",
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=5,
                remaining_quantity=0,
                limit_price_ticks=10100,
                status=OrderStatus.OPEN,
                time_in_force=TimeInForce.GTC,
                sequence_number=1,
                created_at=now,
                updated_at=now,
            )

        with pytest.raises(InvalidOrderError, match="updated_at"):
            Order(
                order_id="ord-1",
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=5,
                remaining_quantity=5,
                limit_price_ticks=10100,
                status=OrderStatus.OPEN,
                time_in_force=TimeInForce.GTC,
                sequence_number=1,
                created_at=now,
                updated_at=now - timedelta(seconds=1),
            )

        with pytest.raises(ValidationError, match="timezone-aware"):
            Order(
                order_id="ord-1",
                trader_id="trader-1",
                symbol="ABC",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                quantity=5,
                remaining_quantity=5,
                limit_price_ticks=10100,
                status=OrderStatus.OPEN,
                time_in_force=TimeInForce.GTC,
                sequence_number=1,
                created_at=datetime(2026, 1, 1),
                updated_at=datetime(2026, 1, 1),
            )

    def test_trade_validation(self) -> None:
        trade = Trade(
            trade_id="trd-1",
            symbol="ABC",
            buy_order_id="ord-buy",
            sell_order_id="ord-sell",
            price_ticks=10100,
            quantity=4,
            sequence_number=1,
        )
        assert trade.price_ticks == 10100

        with pytest.raises(InvalidOrderError, match="distinct"):
            Trade(
                trade_id="trd-1",
                symbol="ABC",
                buy_order_id="ord-1",
                sell_order_id="ord-1",
                price_ticks=10100,
                quantity=4,
                sequence_number=1,
            )

    def test_order_book_snapshot_ordering_and_non_crossed_invariant(self) -> None:
        snap = OrderBookSnapshot(
            symbol="ABC",
            bids=(
                PriceLevelSnapshot(price_ticks=10050, total_quantity=10, order_count=2),
                PriceLevelSnapshot(price_ticks=10000, total_quantity=5, order_count=1),
            ),
            asks=(
                PriceLevelSnapshot(price_ticks=10100, total_quantity=6, order_count=1),
                PriceLevelSnapshot(price_ticks=10200, total_quantity=8, order_count=1),
            ),
            sequence_number=3,
        )
        assert snap.best_bid_ticks == 10050
        assert snap.best_ask_ticks == 10100
        assert snap.spread_ticks == 50

        with pytest.raises(ValidationError, match="crossed"):
            OrderBookSnapshot(
                symbol="ABC",
                bids=(PriceLevelSnapshot(price_ticks=10100, total_quantity=5, order_count=1),),
                asks=(PriceLevelSnapshot(price_ticks=10100, total_quantity=5, order_count=1),),
            )

        with pytest.raises(ValidationError, match="descending"):
            OrderBookSnapshot(
                symbol="ABC",
                bids=(
                    PriceLevelSnapshot(price_ticks=10000, total_quantity=5, order_count=1),
                    PriceLevelSnapshot(price_ticks=10050, total_quantity=5, order_count=1),
                ),
                asks=(),
            )

        with pytest.raises(ValidationError, match="ascending"):
            OrderBookSnapshot(
                symbol="ABC",
                bids=(),
                asks=(
                    PriceLevelSnapshot(price_ticks=10200, total_quantity=5, order_count=1),
                    PriceLevelSnapshot(price_ticks=10100, total_quantity=5, order_count=1),
                ),
            )

    def test_command_results_validation(self) -> None:
        now = datetime.now(UTC)
        snap = Order(
            order_id="ord-1",
            trader_id="trader-1",
            symbol="ABC",
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=10,
            remaining_quantity=0,
            limit_price_ticks=10100,
            status=OrderStatus.CANCELLED,
            time_in_force=TimeInForce.GTC,
            sequence_number=1,
            created_at=now,
            updated_at=now,
        ).to_snapshot()

        ok_res = OrderResult(order=snap, trades=(), accepted=True)
        assert ok_res.accepted is True

        with pytest.raises(ValidationError, match="rejection_reason"):
            OrderResult(order=snap, trades=(), accepted=False)

        cancel_ok = CancellationResult(
            order_id="ord-1",
            symbol="ABC",
            cancelled=True,
            cancelled_quantity=10,
            order=snap,
        )
        assert cancel_ok.cancelled is True

        with pytest.raises(InvalidQuantityError, match="positive cancelled_quantity"):
            CancellationResult(
                order_id="ord-1",
                symbol="ABC",
                cancelled=True,
                cancelled_quantity=0,
                order=snap,
            )

        with pytest.raises(ValidationError, match="reason"):
            CancellationResult(
                order_id="ord-1",
                symbol="ABC",
                cancelled=False,
            )
