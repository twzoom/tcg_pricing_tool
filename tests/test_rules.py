"""Tests for the pricing rules and the summary."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest

from tcg_pricing_tool.pricing import (
    Basis,
    Flag,
    Priced,
    PricingSettings,
    Reason,
    Size,
    price_row,
    price_rows,
)
from tests.exports import make_loaded_row

D = Decimal
DEFAULTS = PricingSettings()


def priced(
    size: Size = Size.SMALL,
    settings: PricingSettings = DEFAULTS,
    **cols: str,
) -> Priced:
    """Price a made-up row; `cols` use `_` for spaces in column names."""
    return price_row(make_loaded_row(**cols), settings, size)


def test_low_is_base() -> None:
    result = priced(TCG_Low_Price="0.9900", TCG_Market_Price="1.2500")

    assert result.price == D("0.99")
    assert result.reason is Reason.LOW
    assert result.flags == ()


def test_low_blank_uses_market() -> None:
    result = priced(TCG_Low_Price="", TCG_Market_Price="1.2500")

    assert result.price == D("1.25")
    assert result.reason is Reason.MARKET_FALLBACK


def test_no_price_data_keeps_current() -> None:
    result = priced(
        TCG_Low_Price="",
        TCG_Market_Price="",
        TCG_Marketplace_Price="3.1000",
    )

    assert result.price == D("3.10")
    assert result.reason is Reason.KEPT
    assert result.flags == (Flag.NO_PRICE_DATA,)


def test_kept_under_minimum_raised() -> None:
    result = priced(
        TCG_Low_Price="",
        TCG_Market_Price="",
        TCG_Marketplace_Price="0.1000",
    )

    assert result.price == D("0.25")
    assert result.reason is Reason.MINIMUM
    assert Flag.NO_PRICE_DATA in result.flags


def test_no_price_at_all_gets_minimum() -> None:
    result = priced(TCG_Low_Price="", TCG_Market_Price="", TCG_Marketplace_Price="")

    assert result.price == D("0.25")
    assert result.reason is Reason.MINIMUM
    assert result.flags == (Flag.NO_PRICE_DATA,)


def test_kept_row_skips_shipping_adjustment() -> None:
    result = priced(
        Size.LARGE,
        TCG_Low_Price="",
        TCG_Market_Price="",
        TCG_Marketplace_Price="30.0000",
    )

    assert result.price == D("30.00")
    assert result.reason is Reason.KEPT


def test_market_basis() -> None:
    settings = PricingSettings(basis=Basis.MARKET)

    result = priced(settings=settings, TCG_Low_Price="0.9900")

    assert result.price == D("1.25")
    assert result.reason is Reason.MARKET


def test_market_basis_falls_back_to_low() -> None:
    settings = PricingSettings(basis=Basis.MARKET)

    result = priced(settings=settings, TCG_Market_Price="", TCG_Low_Price="0.9900")

    assert result.price == D("0.99")
    assert result.reason is Reason.LOW_FALLBACK


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        (Size.MEDIUM, D("30.01")),
        (Size.LARGE, D("25.10")),
        (Size.EXTRA_LARGE, D("15.01")),
    ],
)
def test_shipping_adjustment(size: Size, expected: Decimal) -> None:
    result = priced(size, TCG_Low_Price="40.0000", TCG_Market_Price="40.0000")

    assert result.price == expected
    assert result.reason is Reason.SHIPPING
    assert result.base == D(40)


def test_small_never_adjusted() -> None:
    rates = {**DEFAULTS.rates, Size.SMALL: D(5)}

    result = priced(settings=PricingSettings(rates=rates), TCG_Low_Price="40.0000")

    assert result.price == D(40)
    assert result.reason is Reason.LOW


def test_custom_rate() -> None:
    rates = {**DEFAULTS.rates, Size.MEDIUM: D("4.50")}

    result = priced(
        Size.MEDIUM,
        PricingSettings(rates=rates),
        TCG_Low_Price="10.0000",
        TCG_Market_Price="10.0000",
    )

    assert result.price == D("5.50")


def test_medium_under_minimum_after_shipping() -> None:
    result = priced(Size.MEDIUM, TCG_Low_Price="10.0000", TCG_Market_Price="10.0000")

    assert result.price == D("0.25")
    assert result.reason is Reason.MINIMUM
    assert result.flags == ()


def test_shipping_above_base_flag() -> None:
    above = priced(Size.MEDIUM, TCG_Low_Price="5.0000", TCG_Market_Price="5.0000")
    equal = priced(Size.MEDIUM, TCG_Low_Price="9.9900", TCG_Market_Price="9.9900")

    assert above.price == D("0.25")
    assert above.flags == (Flag.SHIPPING_ABOVE_BASE,)
    assert equal.price == D("0.25")
    assert equal.flags == ()


def test_minimum_raises() -> None:
    result = priced(TCG_Low_Price="0.1000", TCG_Market_Price="0.1000")

    assert result.price == D("0.25")
    assert result.reason is Reason.MINIMUM


def test_at_minimum_keeps_reason() -> None:
    result = priced(TCG_Low_Price="0.2500", TCG_Market_Price="0.2500")

    assert result.price == D("0.25")
    assert result.reason is Reason.LOW


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        ("1.005", "1.01"),
        ("0.125", "0.13"),
        ("1.0049", "1.00"),
        ("2.345", "2.35"),
    ],
)
def test_round_half_up(base: str, expected: str) -> None:
    settings = PricingSettings(minimum=D("0.01"))

    result = priced(settings=settings, TCG_Low_Price=base, TCG_Market_Price=base)

    assert result.price == D(expected)
    assert result.price.as_tuple().exponent == -2


def test_never_under_one_cent() -> None:
    result = priced(
        settings=PricingSettings(minimum=D(0)),
        TCG_Low_Price="0.0049",
        TCG_Market_Price="0.0049",
    )

    assert result.price == D("0.01")
    assert result.reason is Reason.MINIMUM


@pytest.mark.parametrize(
    ("low", "market", "flagged"),
    [
        ("0.9900", "6.8300", True),
        ("0.6000", "1.5000", False),
        ("3.0000", "6.0000", False),
        ("2.9900", "6.0000", True),
        ("0.9900", "", False),
    ],
)
def test_under_market_flag(low: str, market: str, *, flagged: bool) -> None:
    result = priced(TCG_Low_Price=low, TCG_Market_Price=market)

    assert (Flag.UNDER_MARKET in result.flags) is flagged


def test_under_market_uses_base_before_shipping() -> None:
    result = priced(Size.MEDIUM, TCG_Low_Price="20.0000", TCG_Market_Price="30.0000")

    assert result.price == D("10.01")
    assert Flag.UNDER_MARKET not in result.flags


def test_conflict_flag() -> None:
    result = price_row(replace(make_loaded_row(), conflict=True), DEFAULTS)

    assert result.flags == (Flag.CONFLICT,)


def test_price_rows_sizes_by_id() -> None:
    rows = [
        make_loaded_row(TCGplayer_Id="1", TCG_Low_Price="40.0000"),
        make_loaded_row(TCGplayer_Id="2", TCG_Low_Price="40.0000"),
    ]

    first, second = price_rows(rows, DEFAULTS, {"2": Size.MEDIUM})

    assert (first.size, first.price) == (Size.SMALL, D(40))
    assert (second.size, second.price) == (Size.MEDIUM, D("30.01"))
