"""Option parsing, filtering and display text for the window.

This module has no GUI imports; the window calls into it.
"""

from __future__ import annotations

import re
from decimal import Decimal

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
