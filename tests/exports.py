"""Made-up export files in the Seller Portal's layout, for tests."""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from openpyxl import Workbook

from tcg_pricing_tool.pricing import PRICE_COLUMNS, Row

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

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


_NUMERIC = {
    "TCGplayer Id": int,
    "TCG Market Price": float,
    "TCG Direct Low": float,
    "TCG Low Price With Shipping": float,
    "TCG Low Price": float,
    "Total Quantity": int,
    "Add to Quantity": int,
    "TCG Marketplace Price": float,
}


def write_xlsx(
    path: Path,
    rows: Sequence[Mapping[str, str]],
    *,
    header: Sequence[str] = HEADER,
) -> Path:
    """Write rows with Ids, prices and quantities as numeric cells."""
    workbook = Workbook()
    sheet = workbook.create_sheet(title="Pricing", index=0)
    workbook.remove(workbook.worksheets[1])
    sheet.append(list(header))
    for row in rows:
        cells: list[object] = []
        for name in header:
            text = row.get(name, "")
            kind = _NUMERIC.get(name)
            if kind is None or not text:
                cells.append(text or None)
            elif kind is int:
                cells.append(int(text))
            else:
                cells.append(float(Decimal(text)))
        sheet.append(cells)
    workbook.save(path)
    return path


def make_loaded_row(**overrides: str) -> Row:
    """Return a loaded `Row` without a file; keyword names use `_` for spaces."""
    values = make_row(**overrides)
    prices = {
        column: Decimal(values[column]) if values[column].strip() else None
        for column in PRICE_COLUMNS
    }
    return Row(
        values,
        prices,
        int(values["Total Quantity"]),
        Path("test.csv"),
        2,
    )
