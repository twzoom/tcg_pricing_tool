"""Made-up export files in the Seller Portal's layout, for tests."""

from __future__ import annotations

import csv
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

HEADER = (
    "TCGplayer Id",
    "Product Line",
    "Set Name",
    "Product Name",
    "Title",
    "Number",
    "Rarity",
    "Condition",
    "TCG Market Price",
    "TCG Direct Low",
    "TCG Low Price With Shipping",
    "TCG Low Price",
    "Total Quantity",
    "Add to Quantity",
    "TCG Marketplace Price",
    "Photo URL",
)


def make_row(**overrides: str) -> dict[str, str]:
    """Return a made-up in-stock row; keyword names use `_` for spaces."""
    row = {
        "TCGplayer Id": "1001",
        "Product Line": "Flesh & Blood TCG",
        "Set Name": "Test Set",
        "Product Name": "Test Card",
        "Title": "",
        "Number": "T001",
        "Rarity": "Common",
        "Condition": "Near Mint",
        "TCG Market Price": "1.2500",
        "TCG Direct Low": "",
        "TCG Low Price With Shipping": "1.9900",
        "TCG Low Price": "0.9900",
        "Total Quantity": "3",
        "Add to Quantity": "0",
        "TCG Marketplace Price": "1.1000",
        "Photo URL": "",
    }
    for key, value in overrides.items():
        row[key.replace("_", " ")] = value
    return row


def write_csv(
    path: Path,
    rows: Sequence[Mapping[str, str]],
    *,
    header: Sequence[str] = HEADER,
    bom: bool = False,
) -> Path:
    """Write rows as the export does: every field quoted, CRLF endings."""
    encoding = "utf-8-sig" if bom else "utf-8"
    with path.open("w", encoding=encoding, newline="") as handle:
        writer = csv.writer(handle, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
        writer.writerow(header)
        writer.writerows([row.get(name, "") for name in header] for row in rows)
    return path
