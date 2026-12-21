"""Option parsing, filtering and display text for the window.

This module has no GUI imports; the window calls into it.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import TYPE_CHECKING

from tcg_pricing_tool.pricing import MARKETPLACE, PRODUCT_LINE, Size

if TYPE_CHECKING:
    from collections.abc import Iterable

    from tcg_pricing_tool.pricing import Priced, Row

MINIMUM_LABEL = "Minimum price"
RATE_LABELS = {
    Size.MEDIUM: "Medium rate",
    Size.LARGE: "Large rate",
    Size.EXTRA_LARGE: "Extra Large rate",
}

_AMOUNT = re.compile(r"\d+(\.\d{0,2})?|\.\d{1,2}", re.ASCII)
_NEGATIVE = re.compile(r"-\s*(\d+(\.\d*)?|\.\d+)", re.ASCII)
_TOO_PRECISE = re.compile(r"\d*\.\d{3,}", re.ASCII)


class OptionError(ValueError):
    """Option input was refused; the message is shown to the owner as-is."""


def parse_money(text: str, label: str) -> Decimal:
    """Parse an amount like `0.25` or `$14.90`, or raise `OptionError`."""
    cleaned = text.strip().removeprefix("$").strip()
    if _AMOUNT.fullmatch(cleaned):
        return Decimal(cleaned.rstrip(".") or "0")
    if _NEGATIVE.fullmatch(cleaned):
        msg = f"{label}: can't be negative"
    elif _TOO_PRECISE.fullmatch(cleaned):
        msg = f"{label}: use at most two decimal places"
    else:
        msg = f"{label}: enter an amount like 0.25"
    raise OptionError(msg)


def update_money(current: Decimal, text: str, label: str) -> tuple[Decimal, str | None]:
    """Return the parsed value and `None`, or `current` and the message."""
    try:
        return parse_money(text, label), None
    except OptionError as error:
        return current, str(error)


def format_amount(value: Decimal) -> str:
    """Format an amount with two decimals and no `$`."""
    return f"{value:.2f}"


class LineFilter(StrEnum):
    """The product line filter's choices, in the order the window lists them."""

    ALL = "All"
    FLESH_AND_BLOOD = "Flesh & Blood TCG"
    MAGIC = "Magic"
    OTHER = "Other"


_NAMED_LINES = (LineFilter.FLESH_AND_BLOOD, LineFilter.MAGIC)


def line_matches(product_line: str, choice: LineFilter) -> bool:
    """Say whether a Product Line value passes the filter."""
    value = product_line.strip()
    if choice is LineFilter.ALL:
        return True
    if choice is LineFilter.OTHER:
        return value not in _NAMED_LINES
    return value == choice


def rows_in_line(rows: Iterable[Row], choice: LineFilter) -> tuple[Row, ...]:
    """Keep the rows whose Product Line passes the filter, in order."""
    return tuple(
        row for row in rows if line_matches(row.values.get(PRODUCT_LINE, ""), choice)
    )


class Direction(StrEnum):
    """Which way a price moved; also the preview's row tag names."""

    UP = "up"
    DOWN = "down"


def change_direction(current: Decimal | None, new: Decimal) -> Direction | None:
    """Return the way the price moved, `None` when it did not.

    A blank current price counts as up.
    """
    if current is None or new > current:
        return Direction.UP
    if new < current:
        return Direction.DOWN
    return None


def format_change(current: Decimal | None, new: Decimal) -> str:
    """Return the Change column text, empty when the price did not move."""
    direction = change_direction(current, new)
    if direction is None:
        return ""
    change = new - (current or Decimal(0))
    sign = "+" if direction is Direction.UP else "-"
    text = f"{sign}${abs(change):,.2f}"
    if current:
        percent = (abs(change) / current * 100).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        text += f" ({sign}{percent}%)"
    return text


def rows_to_save(priced: Iterable[Priced]) -> tuple[Priced, ...]:
    """Return the rows Save writes: every in-stock row.

    The product line filter and "Changed only" narrow the preview, never the file.
    """
    return tuple(priced)


def visible_rows(
    priced: Iterable[Priced],
    choice: LineFilter,
    *,
    changed_only: bool,
) -> tuple[Priced, ...]:
    """Narrow the preview by product line and, optionally, to moved prices.

    This only narrows what is shown; Save writes every priced row.
    """
    return tuple(
        item
        for item in priced
        if line_matches(item.row.values.get(PRODUCT_LINE, ""), choice)
        and (
            not changed_only
            or change_direction(item.row.price(MARKETPLACE), item.price) is not None
        )
    )
