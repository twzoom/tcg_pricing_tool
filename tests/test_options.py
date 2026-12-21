"""Tests for option parsing, filtering and change display."""

from __future__ import annotations

import ast
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tcg_pricing_tool import options
from tcg_pricing_tool.options import (
    Direction,
    LineFilter,
    OptionError,
    change_direction,
    format_amount,
    format_change,
    line_matches,
    parse_money,
    rows_in_line,
    rows_to_save,
    update_money,
    visible_rows,
)
from tcg_pricing_tool.pricing import (
    PricingSettings,
    load_exports,
    price_rows,
    read_export,
    save_repriced,
)
from tests.exports import make_row, write_csv

if TYPE_CHECKING:
    from tcg_pricing_tool.pricing import Priced, Row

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


FNB = "Flesh & Blood TCG"


@pytest.mark.parametrize(
    ("choice", "matching", "refused"),
    [
        (LineFilter.ALL, [FNB, "Magic", "Pokemon", ""], []),
        (
            LineFilter.FLESH_AND_BLOOD,
            [FNB, f" {FNB} "],
            ["Flesh and Blood", FNB.lower(), "Magic", ""],
        ),
        (LineFilter.MAGIC, ["Magic"], ["Magic: The Gathering", "magic", FNB]),
        (
            LineFilter.OTHER,
            ["Lorcana TCG", "Pokemon", "Grand Archive", "", "All", "Other"],
            [FNB, "Magic"],
        ),
    ],
)
def test_line_matches(
    choice: LineFilter, matching: list[str], refused: list[str]
) -> None:
    assert all(line_matches(value, choice) for value in matching)
    assert not any(line_matches(value, choice) for value in refused)


def _loaded(tmp_path: Path) -> tuple[Row, ...]:
    lines = [FNB, "Magic", "Lorcana TCG", "Pokemon", FNB]
    rows = [
        make_row(TCGplayer_Id=str(1000 + n), Product_Line=line)
        for n, line in enumerate(lines)
    ]
    return load_exports([write_csv(tmp_path / "a.csv", rows)]).rows


@pytest.mark.parametrize(
    ("choice", "ids"),
    [
        (LineFilter.ALL, ["1000", "1001", "1002", "1003", "1004"]),
        (LineFilter.FLESH_AND_BLOOD, ["1000", "1004"]),
        (LineFilter.MAGIC, ["1001"]),
        (LineFilter.OTHER, ["1002", "1003"]),
    ],
)
def test_rows_in_line_keeps_order(
    tmp_path: Path, choice: LineFilter, ids: list[str]
) -> None:
    kept = rows_in_line(_loaded(tmp_path), choice)

    assert [row.tcgplayer_id for row in kept] == ids


@pytest.mark.parametrize(
    ("current", "new", "expected"),
    [
        ("1.10", "0.99", Direction.DOWN),
        ("0.99", "1.25", Direction.UP),
        ("0.9900", "0.99", None),
        (None, "0.25", Direction.UP),
    ],
)
def test_change_direction(
    current: str | None, new: str, expected: Direction | None
) -> None:
    before = None if current is None else Decimal(current)

    assert change_direction(before, Decimal(new)) == expected


@pytest.mark.parametrize(
    ("current", "new", "expected"),
    [
        ("1.10", "0.99", "-$0.11 (-10.0%)"),
        ("0.99", "1.25", "+$0.26 (+26.3%)"),
        ("20.00", "20.01", "+$0.01 (+0.1%)"),
        ("0.99", "0.9900", ""),
        (None, "0.25", "+$0.25"),
        ("0.00", "0.25", "+$0.25"),
        ("1000.00", "2500.00", "+$1,500.00 (+150.0%)"),
    ],
)
def test_format_change(current: str | None, new: str, expected: str) -> None:
    before = None if current is None else Decimal(current)

    assert format_change(before, Decimal(new)) == expected


def test_options_has_no_gui_imports() -> None:
    tree = ast.parse(Path(options.__file__).read_text(encoding="utf-8"))
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        (node.module or "").split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }

    assert not imported & {"tkinter", "tkinterdnd2"}
    assert "gui" not in imported


def _priced(tmp_path: Path) -> tuple[Path, list[Priced], int]:
    lines = [FNB, "Magic", FNB, "Pokemon"]
    lows = ["0.99", "5.00", "2.50", "1.00"]
    rows = [
        make_row(
            TCGplayer_Id=str(2000 + n),
            Product_Line=line,
            TCG_Low_Price=low,
            TCG_Marketplace_Price=low if n == 2 else "9.00",
        )
        for n, (line, low) in enumerate(zip(lines, lows, strict=True))
    ]
    path = write_csv(tmp_path / "a.csv", rows)
    load = load_exports([path])
    return path, list(price_rows(load.rows, PricingSettings())), len(load.rows)


def test_visible_rows_filter_and_changed_only(tmp_path: Path) -> None:
    _, priced, _ = _priced(tmp_path)

    def ids(choice: LineFilter, *, changed_only: bool) -> list[str]:
        shown = visible_rows(priced, choice, changed_only=changed_only)
        return [item.row.tcgplayer_id for item in shown]

    assert ids(LineFilter.ALL, changed_only=False) == ["2000", "2001", "2002", "2003"]
    assert ids(LineFilter.FLESH_AND_BLOOD, changed_only=False) == ["2000", "2002"]
    assert ids(LineFilter.OTHER, changed_only=False) == ["2003"]
    assert ids(LineFilter.ALL, changed_only=True) == ["2000", "2001", "2003"]
    assert ids(LineFilter.FLESH_AND_BLOOD, changed_only=True) == ["2000"]


def test_save_holds_every_row_whatever_is_shown(tmp_path: Path) -> None:
    path, priced, _ = _priced(tmp_path)
    shown = visible_rows(priced, LineFilter.MAGIC, changed_only=True)

    saved = save_repriced(
        path,
        load_exports([path]).columns,
        rows_to_save(priced),
        date(2026, 12, 20),
    )

    assert [item.row.tcgplayer_id for item in shown] == ["2001"]
    ids = [row.tcgplayer_id for row in read_export(saved).rows]
    assert ids == ["2000", "2001", "2002", "2003"]
