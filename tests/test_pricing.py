"""Tests for loading pricing exports."""

from __future__ import annotations

import ast
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from tcg_pricing_tool import pricing
from tcg_pricing_tool.pricing import LoadError, read_export
from tests.exports import HEADER, make_row, write_csv, write_xlsx


@pytest.mark.parametrize("bom", [False, True])
def test_read_csv_with_and_without_bom(tmp_path: Path, *, bom: bool) -> None:
    path = write_csv(tmp_path / "a.csv", [make_row()], bom=bom)

    export = read_export(path)

    assert export.columns == HEADER
    assert export.columns[0] == "TCGplayer Id"
    assert export.rows[0].tcgplayer_id == "1001"
    assert export.rows[0].values["Product Name"] == "Test Card"
    assert export.rows[0].total_quantity == 3
    assert export.rows[0].row == 2


def test_columns_and_unused_values_kept(tmp_path: Path) -> None:
    header = (*HEADER, "Extra Note")
    row = make_row(Photo_URL="http://example.test/1.jpg") | {"Extra Note": "hi"}
    path = write_csv(tmp_path / "a.csv", [row], header=header)

    export = read_export(path)

    assert export.columns == header
    assert export.rows[0].values["Photo URL"] == "http://example.test/1.jpg"
    assert export.rows[0].values["Extra Note"] == "hi"


def test_blank_prices_are_none(tmp_path: Path) -> None:
    row = make_row(
        TCG_Market_Price="",
        TCG_Low_Price="",
        TCG_Marketplace_Price="",
    )
    path = write_csv(tmp_path / "a.csv", [row])

    loaded = read_export(path).rows[0]

    assert loaded.price("TCG Market Price") is None
    assert loaded.price("TCG Direct Low") is None
    assert loaded.price("TCG Low Price") is None
    assert loaded.price("TCG Marketplace Price") is None
    assert loaded.price("No Such Column") is None


def test_prices_are_decimal(tmp_path: Path) -> None:
    path = write_csv(tmp_path / "a.csv", [make_row()])

    loaded = read_export(path).rows[0]

    low = loaded.price("TCG Low Price")
    assert isinstance(low, Decimal)
    assert low == Decimal("0.9900")
    assert str(low) == "0.9900"


def test_missing_column_names_file_and_column(tmp_path: Path) -> None:
    header = tuple(name for name in HEADER if name != "TCG Low Price")
    path = write_csv(tmp_path / "shop.csv", [make_row()], header=header)

    with pytest.raises(LoadError) as error:
        read_export(path)

    assert "shop.csv" in str(error.value)
    assert "'TCG Low Price'" in str(error.value)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("TCG_Low_Price", "abc"),
        ("TCG_Market_Price", "NaN"),
        ("TCG_Marketplace_Price", "-1.00"),
        ("Total_Quantity", "many"),
        ("Total_Quantity", "2.5"),
        ("Total_Quantity", ""),
        ("Add_to_Quantity", "x"),
    ],
)
def test_bad_number_names_file_and_row(
    tmp_path: Path,
    column: str,
    value: str,
) -> None:
    rows = [make_row(), make_row(TCGplayer_Id="1002", **{column: value})]
    path = write_csv(tmp_path / "shop.csv", rows)

    with pytest.raises(LoadError) as error:
        read_export(path)

    message = str(error.value)
    assert "shop.csv" in message
    assert "row 3" in message
    assert column.replace("_", " ") in message


def test_load_errors_name_the_file(tmp_path: Path) -> None:
    blank_id = write_csv(tmp_path / "blank_id.csv", [make_row(TCGplayer_Id="")])
    extra = tmp_path / "extra.csv"
    extra.write_text(
        ",".join(HEADER) + "\r\n" + ",".join(["1"] * (len(HEADER) + 1)) + "\r\n",
        encoding="utf-8",
    )
    suffix = tmp_path / "notes.txt"
    suffix.write_text("hello", encoding="utf-8")
    latin = tmp_path / "latin.csv"
    latin.write_bytes(b"\xff\xfe\x00bad")
    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")

    for path in (blank_id, extra, suffix, latin, empty):
        with pytest.raises(LoadError) as error:
            read_export(path)
        assert path.name in str(error.value)


def test_blank_rows_skipped_and_short_rows_padded(tmp_path: Path) -> None:
    path = tmp_path / "a.csv"
    head = ",".join(HEADER)
    short = "1001,Magic,S,Card,,N,C,Near Mint,1.00,,,0.50,2,0"
    path.write_bytes(f"{head}\r\n\r\n{short}\r\n".encode())

    export = read_export(path)

    assert len(export.rows) == 1
    assert export.rows[0].row == 3
    assert export.rows[0].values["TCG Marketplace Price"] == ""
    assert export.rows[0].price("TCG Marketplace Price") is None


def test_read_xlsx_numeric_cells(tmp_path: Path) -> None:
    row = make_row(TCG_Market_Price="", TCG_Low_Price="0.9900")
    path = write_xlsx(tmp_path / "a.xlsx", [row])

    loaded = read_export(path).rows[0]

    assert read_export(path).columns == HEADER
    assert loaded.values["TCGplayer Id"] == "1001"
    assert loaded.price("TCG Low Price") == Decimal("0.99")
    assert str(loaded.price("TCG Low Price")) == "0.99"
    assert loaded.total_quantity == 3
    assert loaded.values["TCG Market Price"] == ""
    assert loaded.price("TCG Market Price") is None


def test_xlsx_id_has_no_decimal_point(tmp_path: Path) -> None:
    path = write_xlsx(tmp_path / "a.xlsx", [make_row(TCGplayer_Id="7771574")])

    assert read_export(path).rows[0].tcgplayer_id == "7771574"


def test_read_xlsx_first_sheet_only(tmp_path: Path) -> None:
    path = write_xlsx(tmp_path / "a.xlsx", [make_row()])
    workbook = load_workbook(path)
    other = workbook.create_sheet("Other")
    other.append(["junk"])
    workbook.save(path)

    export = read_export(path)

    assert len(export.rows) == 1


def test_bad_xlsx_names_file(tmp_path: Path) -> None:
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"not a zip file")
    empty_zip = tmp_path / "zip.xlsx"
    with zipfile.ZipFile(empty_zip, "w") as archive:
        archive.writestr("hello.txt", "hi")

    for bad in (path, empty_zip):
        with pytest.raises(LoadError) as error:
            read_export(bad)
        assert bad.name in str(error.value)


def test_pricing_has_no_gui_imports() -> None:
    tree = ast.parse(Path(pricing.__file__).read_text(encoding="utf-8"))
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
