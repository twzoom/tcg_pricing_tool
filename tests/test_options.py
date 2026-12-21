"""Tests for option parsing, filtering and change display."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tcg_pricing_tool.options import (
    OptionError,
    format_amount,
    parse_money,
    update_money,
)

LABEL = "Minimum price"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0.25", "0.25"),
        (" 0.25 ", "0.25"),
        ("$0.25", "0.25"),
        ("1", "1"),
        ("1.", "1"),
        (".5", "0.5"),
        ("0", "0"),
        ("14.90", "14.90"),
    ],
)
def test_parse_money_accepts(text: str, expected: str) -> None:
    assert parse_money(text, LABEL) == Decimal(expected)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "enter an amount"),
        ("abc", "enter an amount"),
        ("1.2.3", "enter an amount"),
        ("1,50", "enter an amount"),
        ("$", "enter an amount"),
        ("nan", "enter an amount"),
        ("inf", "enter an amount"),
        ("1e2", "enter an amount"),
        ("\u0661", "enter an amount"),
        ("-1", "can't be negative"),
        ("-0.25", "can't be negative"),
        ("0.255", "at most two decimal places"),
    ],
)
def test_parse_money_refuses(text: str, message: str) -> None:
    with pytest.raises(OptionError) as error:
        parse_money(text, LABEL)
    assert str(error.value).startswith(f"{LABEL}: ")
    assert message in str(error.value)


def test_update_money_keeps_last_good() -> None:
    current = Decimal("0.25")

    assert update_money(current, "x", LABEL) == (
        current,
        f"{LABEL}: enter an amount like 0.25",
    )
    assert update_money(current, "0.50", LABEL) == (Decimal("0.50"), None)


def test_format_amount() -> None:
    assert format_amount(Decimal("0.25")) == "0.25"
    assert format_amount(Decimal("14.90")) == "14.90"
    assert format_amount(Decimal(0)) == "0.00"
    assert format_amount(Decimal("1.5")) == "1.50"
