"""The preview table's columns, formatting, search and sort.

This module has no GUI imports; the window calls into it.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from tcg_pricing_tool import options, pricing

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

SET_NAME = "Set Name"


@dataclass(frozen=True)
class Column:
    """One preview column: a stable key, its heading and how it sorts."""

    key: str
    heading: str
    numeric: bool


COLUMNS = (
    Column("product", "Product", numeric=False),
    Column("set", "Set", numeric=False),
    Column("condition", "Condition", numeric=False),
    Column("qty", "Qty", numeric=True),
    Column("market", "Market", numeric=True),
    Column("low", "TCG Low", numeric=True),
    Column("direct_low", "Direct Low", numeric=True),
    Column("low_with_shipping", "Low With Shipping", numeric=True),
    Column("current", "Current price", numeric=True),
)

PRICED_COLUMNS = (
    Column("new", "New price", numeric=True),
    Column("change", "Change", numeric=True),
    Column("reason", "Reason", numeric=False),
    Column("size", "Size", numeric=False),
    Column("flags", "Flags", numeric=False),
)

_PRICE_COLUMN = {
    "market": pricing.MARKET,
    "low": pricing.LOW,
    "direct_low": pricing.DIRECT_LOW,
    "low_with_shipping": pricing.LOW_WITH_SHIPPING,
    "current": pricing.MARKETPLACE,
}
_TEXT_COLUMN = {
    "product": pricing.PRODUCT_NAME,
    "set": SET_NAME,
    "condition": pricing.CONDITION,
}


def format_price(price: Decimal | None) -> str:
    """Return a price as `$0.99`; more than whole cents are shown exactly."""
    if price is None:
        return ""
    cents = price.quantize(Decimal("0.01"))
    shown = cents if cents == price else price.normalize()
    return f"${shown:f}"


def _text(row: pricing.Row, column: str) -> str:
    return row.values.get(column, "").strip()


def cell(row: pricing.Row, key: str) -> str:
    """Return the text of one cell of a row."""
    if key == "qty":
        return str(row.total_quantity)
    if key in _PRICE_COLUMN:
        return format_price(row.price(_PRICE_COLUMN[key]))
    return _text(row, _TEXT_COLUMN[key])


def row_values(row: pricing.Row) -> tuple[str, ...]:
    """Return a row's cells in `COLUMNS` order."""
    return tuple(cell(row, column.key) for column in COLUMNS)


def priced_values(item: pricing.Priced) -> tuple[str, ...]:
    """Return a priced row's cells in `COLUMNS` then `PRICED_COLUMNS` order."""
    return (
        *row_values(item.row),
        format_price(item.price),
        options.format_change(item.row.price(pricing.MARKETPLACE), item.price),
        item.reason.value,
        item.size.value,
        ", ".join(flag.value for flag in item.flags),
    )


def filter_rows(
    rows: Sequence[pricing.Row],
    query: str,
) -> list[pricing.Row]:
    """Keep the rows whose product or set name contains the query."""
    needle = query.strip().casefold()
    if not needle:
        return list(rows)
    return [
        row
        for row in rows
        if needle in _text(row, pricing.PRODUCT_NAME).casefold()
        or needle in _text(row, SET_NAME).casefold()
    ]


def sort_rows(
    rows: Sequence[pricing.Row],
    key: str,
    *,
    descending: bool = False,
) -> list[pricing.Row]:
    """Sort rows by a column; blank prices go last either way, ties keep order."""
    column = next(c for c in COLUMNS if c.key == key)
    if not column.numeric:
        return sorted(
            rows,
            key=lambda row: _text(row, _TEXT_COLUMN[key]).casefold(),
            reverse=descending,
        )
    value: Callable[[pricing.Row], Decimal | int | None]
    if key == "qty":

        def value(row: pricing.Row) -> Decimal | int | None:
            return row.total_quantity

    else:

        def value(row: pricing.Row) -> Decimal | int | None:
            return row.price(_PRICE_COLUMN[key])

    present = [row for row in rows if value(row) is not None]
    blank = [row for row in rows if value(row) is None]
    present.sort(key=lambda row: value(row) or 0, reverse=descending)
    return present + blank


_PRICED_TEXT = {
    "reason": lambda item: item.reason.value,
    "size": lambda item: item.size.value,
    "flags": lambda item: ", ".join(flag.value for flag in item.flags),
}


def _priced_number(item: pricing.Priced, key: str) -> Decimal:
    if key == "new":
        return item.price
    return item.price - (item.row.price(pricing.MARKETPLACE) or Decimal(0))


def sort_priced(
    items: Sequence[pricing.Priced],
    key: str,
    *,
    descending: bool = False,
) -> list[pricing.Priced]:
    """Sort priced rows by any preview column; ties keep order."""
    if key in _PRICED_TEXT:
        return sorted(
            items,
            key=lambda item: _PRICED_TEXT[key](item).casefold(),
            reverse=descending,
        )
    if key in ("new", "change"):
        return sorted(
            items,
            key=lambda item: _priced_number(item, key),
            reverse=descending,
        )
    by_id = {item.row.tcgplayer_id: item for item in items}
    rows = sort_rows([item.row for item in items], key, descending=descending)
    return [by_id[row.tcgplayer_id] for row in rows]


def _count(number: int, singular: str, plural: str | None = None) -> str:
    return f"{number:,} {singular if number == 1 else plural or singular + 's'}"


def summary_text(
    result: pricing.LoadResult,
    totals: pricing.Summary | None = None,
) -> str:
    """Return the one-line summary of a load, with the repricing totals if given."""
    parts = [
        f"{len(result.rows):,} in stock",
        f"{_count(result.dropped, 'sold-out row')} dropped",
    ]
    if result.duplicates:
        duplicates = _count(result.duplicates, "identical duplicate")
        parts.append(f"{duplicates} removed")
    if result.conflicts:
        conflicts = _count(len(result.conflicts), "conflicting duplicate")
        parts.append(f"{conflicts} (first file's row kept)")
    if totals:
        parts.append(
            f"{totals.changed:,} changed ({totals.down:,} down, {totals.up:,} up)",
        )
        parts.append(f"{totals.at_minimum:,} at the minimum")
        parts.append(f"{totals.flagged:,} flagged")
        parts.append(
            f"listed value {format_price(totals.value_before)}"
            f" to {format_price(totals.value_after)}",
        )
    return " · ".join(parts)
