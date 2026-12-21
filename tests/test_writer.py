"""Tests for writing the repriced CSV."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest

from tcg_pricing_tool.pricing import (
    ADD_QUANTITY,
    MARKETPLACE,
    PricingSettings,
    SaveError,
    format_price,
    load_exports,
    price_rows,
    read_export,
    repriced_path,
    save_repriced,
)
from tests.exports import HEADER, make_row, write_csv, write_xlsx

if TYPE_CHECKING:
    from pathlib import Path

TODAY = date(2026, 12, 20)
SETTINGS = PricingSettings()


def save(source: Path, today: date = TODAY) -> Path:
    """Load, price and save a file; return the output path."""
    load = load_exports([source])
    return save_repriced(source, load.columns, price_rows(load.rows, SETTINGS), today)


def test_format_price() -> None:
    assert format_price(Decimal("0.25")) == "0.2500"
    assert format_price(Decimal(3)) == "3.0000"


def test_write_round_trip(tmp_path: Path) -> None:
    header = (*HEADER, "Extra Note")
    rows = [
        make_row(TCGplayer_Id="1", TCG_Low_Price="0.9900", Add_to_Quantity="4")
        | {"Extra Note": "hi"},
        make_row(TCGplayer_Id="2", TCG_Low_Price="0.1000", Product_Name='B, "q"'),
    ]
    source = write_csv(tmp_path / "shop.csv", rows, header=header)

    output = read_export(save(source))

    assert output.columns == header
    assert [row.tcgplayer_id for row in output.rows] == ["1", "2"]
    first, second = output.rows
    assert first.values["TCG Marketplace Price"] == "0.9900"
    assert second.values["TCG Marketplace Price"] == "0.2500"
    assert first.values["Add to Quantity"] == "0"
    assert first.values["Total Quantity"] == "3"
    assert first.values["Extra Note"] == "hi"
    assert second.values["Product Name"] == 'B, "q"'
    for written, original in zip(output.rows, read_export(source).rows, strict=True):
        kept = {MARKETPLACE, ADD_QUANTITY}
        assert {k: v for k, v in written.values.items() if k not in kept} == {
            k: v for k, v in original.values.items() if k not in kept
        }


def test_write_format_bytes(tmp_path: Path) -> None:
    source = write_csv(tmp_path / "shop.csv", [make_row()])

    data = save(source).read_bytes()

    assert data.startswith(b'"TCGplayer Id","Product Line"')
    assert data.endswith(b"\r\n")
    lines = data.split(b"\r\n")
    assert len(lines) == 3
    assert all(line.startswith(b'"') and line.endswith(b'"') for line in lines if line)
    assert b'"0.9900"' in lines[1]
    assert b"\n" not in data.replace(b"\r\n", b"")


def test_write_uses_first_file_columns(tmp_path: Path) -> None:
    other_header = (HEADER[0], *reversed(HEADER[1:]))
    first = write_csv(tmp_path / "a.csv", [make_row(TCGplayer_Id="1")])
    second = write_csv(
        tmp_path / "b.csv",
        [make_row(TCGplayer_Id="2")],
        header=other_header,
    )
    load = load_exports([first, second])

    path = save_repriced(first, load.columns, price_rows(load.rows, SETTINGS), TODAY)

    output = read_export(path)
    assert output.columns == HEADER
    assert [row.tcgplayer_id for row in output.rows] == ["1", "2"]


def test_output_name(tmp_path: Path) -> None:
    assert repriced_path(tmp_path / "shop.csv", TODAY) == (
        tmp_path / "shop_repriced_2026-12-20.csv"
    )
    assert repriced_path(tmp_path / "shop.xlsx", TODAY).name == (
        "shop_repriced_2026-12-20.csv"
    )
    assert repriced_path(tmp_path / "shop.csv", TODAY, 2).name == (
        "shop_repriced_2026-12-20_2.csv"
    )


def test_never_overwrites(tmp_path: Path) -> None:
    source = write_csv(tmp_path / "shop.csv", [make_row()])
    taken = tmp_path / "shop_repriced_2026-12-20.csv"
    taken.write_text("mine", encoding="utf-8")

    second = save(source)
    third = save(source)

    assert taken.read_text(encoding="utf-8") == "mine"
    assert second.name == "shop_repriced_2026-12-20_2.csv"
    assert third.name == "shop_repriced_2026-12-20_3.csv"


def test_xlsx_to_csv_round_trip(tmp_path: Path) -> None:
    source = write_xlsx(tmp_path / "shop.xlsx", [make_row(TCGplayer_Id="1001")])

    path = save(source)

    assert path.suffix == ".csv"
    assert path.read_bytes().split(b"\r\n")[1].startswith(b'"1001",')
    written = read_export(path).rows[0]
    assert written.tcgplayer_id == "1001"
    assert written.values["TCG Low Price"] == "0.99"
    assert written.values["TCG Marketplace Price"] == "0.9900"


def test_failed_write_leaves_no_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = write_csv(tmp_path / "shop.csv", [make_row()])
    monkeypatch.setattr(
        "tcg_pricing_tool.pricing.format_price",
        lambda _price: (_ for _ in ()).throw(OSError("disk full")),
    )

    with pytest.raises(SaveError, match="disk full"):
        save(source)

    assert [p.name for p in tmp_path.iterdir()] == ["shop.csv"]


def test_save_error_names_file(tmp_path: Path) -> None:
    source = tmp_path / "gone" / "shop.csv"
    load = load_exports([write_csv(tmp_path / "x.csv", [make_row()])])

    with pytest.raises(SaveError, match=r"shop_repriced_2026-12-20\.csv"):
        save_repriced(source, load.columns, price_rows(load.rows, SETTINGS), TODAY)
