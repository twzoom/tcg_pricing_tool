"""Tests for loading pricing exports."""

from __future__ import annotations

import ast
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from openpyxl import load_workbook

from tcg_pricing_tool import pricing
from tcg_pricing_tool.pricing import LoadError, load_exports, read_export
from tests.exports import HEADER, make_row, write_csv, write_xlsx

if TYPE_CHECKING:
    from collections.abc import Callable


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
        ("TCG_Low_Price", "1_000"),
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


def _raw_csv(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_bytes(text.encode())
    return path


def _file_with_blank_id(tmp_path: Path) -> Path:
    return write_csv(tmp_path / "f.csv", [make_row(TCGplayer_Id="")])


def _file_with_extra_fields(tmp_path: Path) -> Path:
    text = ",".join(HEADER) + "\r\n" + ",".join(["1"] * (len(HEADER) + 1)) + "\r\n"
    return _raw_csv(tmp_path, "f.csv", text)


def _file_with_text_suffix(tmp_path: Path) -> Path:
    return _raw_csv(tmp_path, "f.txt", "hello")


def _file_not_utf8(tmp_path: Path) -> Path:
    path = tmp_path / "f.csv"
    path.write_bytes(b"\xff\xfe\x00bad")
    return path


def _file_empty(tmp_path: Path) -> Path:
    return _raw_csv(tmp_path, "f.csv", "")


def _file_with_duplicate_header(tmp_path: Path) -> Path:
    return write_csv(tmp_path / "f.csv", [make_row()], header=(*HEADER, HEADER[0]))


def _file_with_blank_column_name(tmp_path: Path) -> Path:
    header = (*HEADER[:3], "", *HEADER[3:])
    return write_csv(tmp_path / "f.csv", [make_row()], header=header)


@pytest.mark.parametrize(
    ("make_file", "fragment"),
    [
        (_file_with_blank_id, "'TCGplayer Id' is blank"),
        (_file_with_extra_fields, "more fields"),
        (_file_with_text_suffix, "unsupported file type"),
        (_file_not_utf8, "not UTF-8"),
        (_file_empty, "empty"),
        (_file_with_duplicate_header, "more than once"),
        (_file_with_blank_column_name, "blank column name"),
    ],
)
def test_load_errors_name_the_file(
    tmp_path: Path,
    make_file: Callable[[Path], Path],
    fragment: str,
) -> None:
    path = make_file(tmp_path)

    with pytest.raises(LoadError) as error:
        read_export(path)

    assert path.name in str(error.value)
    assert fragment in str(error.value)


def test_header_only_file_has_no_rows(tmp_path: Path) -> None:
    path = write_csv(tmp_path / "a.csv", [])

    assert read_export(path).rows == ()


def test_trailing_blank_header_cells_dropped(tmp_path: Path) -> None:
    csv_path = write_csv(tmp_path / "a.csv", [make_row()], header=(*HEADER, "", ""))
    xlsx_path = write_xlsx(tmp_path / "a.xlsx", [make_row()], header=(*HEADER, ""))

    assert read_export(csv_path).columns == HEADER
    assert read_export(xlsx_path).columns == HEADER


def test_id_with_spaces_is_one_row(tmp_path: Path) -> None:
    paths = _two(tmp_path, [make_row()], [make_row(TCGplayer_Id=" 1001")])

    result = load_exports(paths)

    assert len(result.rows) == 1
    assert result.duplicates == 1


def test_blank_add_quantity_equals_zero(tmp_path: Path) -> None:
    paths = _two(tmp_path, [make_row()], [make_row(Add_to_Quantity="")])

    result = load_exports(paths)

    assert result.duplicates == 1
    assert result.conflicts == ()


def test_report_uses_singular_for_one(tmp_path: Path) -> None:
    paths = _two(
        tmp_path, [make_row(Total_Quantity="0")], [make_row(Total_Quantity="0")]
    )

    lines = load_exports(paths).report()

    assert lines[0] == "Dropped 1 sold-out row (Total Quantity 0)."
    assert lines[1] == "Removed 1 identical duplicate row."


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
    workbook.active = other
    workbook.save(path)

    export = read_export(path)

    assert len(export.rows) == 1


def test_bad_xlsx_names_file(tmp_path: Path) -> None:
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"not a zip file")
    empty_zip = tmp_path / "zip.xlsx"
    with zipfile.ZipFile(empty_zip, "w") as archive:
        archive.writestr("hello.txt", "hi")

    bad_xml = tmp_path / "xml.xlsx"
    with zipfile.ZipFile(bad_xml, "w") as archive:
        archive.writestr("[Content_Types].xml", "<<<not xml")

    for bad in (path, empty_zip, bad_xml):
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


def _two(
    tmp_path: Path,
    first: list[dict[str, str]],
    second: list[dict[str, str]],
) -> list[Path]:
    return [
        write_csv(tmp_path / "a.csv", first),
        write_csv(tmp_path / "b.csv", second),
    ]


def test_merge_identical_duplicate(tmp_path: Path) -> None:
    paths = _two(tmp_path, [make_row()], [make_row(TCG_Low_Price="0.99")])

    result = load_exports(paths)

    assert len(result.rows) == 1
    assert result.duplicates == 1
    assert result.conflicts == ()
    assert not result.rows[0].conflict


def test_merge_csv_and_xlsx_same_rows(tmp_path: Path) -> None:
    rows = [make_row(), make_row(TCGplayer_Id="1002", TCG_Low_Price="1.2500")]
    paths = [
        write_csv(tmp_path / "a.csv", rows),
        write_xlsx(tmp_path / "b.xlsx", rows),
    ]

    result = load_exports(paths)

    assert len(result.rows) == 2
    assert result.duplicates == 2
    assert result.conflicts == ()


@pytest.mark.parametrize(
    "change",
    [{"TCG_Marketplace_Price": "2.0000"}, {"Total_Quantity": "5"}],
)
def test_merge_conflicting_duplicate(
    tmp_path: Path,
    change: dict[str, str],
) -> None:
    paths = _two(tmp_path, [make_row()], [make_row(**change)])

    result = load_exports(paths)

    assert len(result.rows) == 1
    assert result.rows[0].source == paths[0]
    assert result.rows[0].conflict
    assert len(result.conflicts) == 1
    assert result.conflicts[0].tcgplayer_id == "1001"
    assert result.duplicates == 0
    line = result.report()[-1]
    assert "1001" in line
    assert "a.csv" in line
    assert "b.csv" in line


def test_sold_out_rows_dropped(tmp_path: Path) -> None:
    first = [make_row(), make_row(TCGplayer_Id="1002", Total_Quantity="0")]
    second = [make_row(TCGplayer_Id="1003", Total_Quantity="0")]
    paths = _two(tmp_path, first, second)

    result = load_exports(paths)

    assert [row.tcgplayer_id for row in result.rows] == ["1001"]
    assert result.dropped == 2
    assert [(f.rows, f.in_stock, f.sold_out) for f in result.files] == [
        (2, 1, 1),
        (1, 0, 1),
    ]
    assert "2" in result.report()[0]


def test_sold_out_first_row_wins_over_later_stock(tmp_path: Path) -> None:
    paths = _two(
        tmp_path,
        [make_row(Total_Quantity="0")],
        [make_row(Total_Quantity="4")],
    )

    result = load_exports(paths)

    assert result.rows == ()
    assert result.dropped == 1
    assert len(result.conflicts) == 1


def test_merge_column_mismatch(tmp_path: Path) -> None:
    a = write_csv(tmp_path / "a.csv", [make_row()])
    b = write_csv(tmp_path / "b.csv", [make_row()], header=(*HEADER, "Extra"))

    with pytest.raises(LoadError) as error:
        load_exports([a, b])

    assert "a.csv" in str(error.value)
    assert "b.csv" in str(error.value)
    assert "'Extra'" in str(error.value)


def test_merge_reordered_columns(tmp_path: Path) -> None:
    a = write_csv(tmp_path / "a.csv", [make_row()])
    b = write_csv(
        tmp_path / "b.csv",
        [make_row(TCGplayer_Id="1002")],
        header=tuple(reversed(HEADER)),
    )

    result = load_exports([a, b])

    assert result.columns == HEADER
    assert len(result.rows) == 2


def test_duplicates_within_one_file(tmp_path: Path) -> None:
    path = write_csv(tmp_path / "a.csv", [make_row(), make_row()])

    result = load_exports([path])

    assert len(result.rows) == 1
    assert result.duplicates == 1


def test_load_no_files_is_an_error() -> None:
    with pytest.raises(LoadError):
        load_exports([])


def test_add_exports_skips_loaded_path(tmp_path: Path) -> None:
    path = write_csv(tmp_path / "a.csv", [make_row()])
    loaded, errors = pricing.add_exports([], [path, path])

    again, more = pricing.add_exports(loaded, [path])

    assert len(loaded) == 1
    assert errors == []
    assert again == loaded
    assert more == []


def test_add_exports_keeps_earlier_on_error(tmp_path: Path) -> None:
    first = write_csv(tmp_path / "a.csv", [make_row()])
    bad = tmp_path / "notes.txt"
    bad.write_text("hello", encoding="utf-8")
    second = write_csv(tmp_path / "b.csv", [make_row(TCGplayer_Id="2002")])
    loaded, _ = pricing.add_exports([], [first])

    after, errors = pricing.add_exports(loaded, [bad, second])

    assert [export.path for export in after] == [first, second]
    assert len(errors) == 1
    assert "notes.txt" in errors[0]


def test_add_exports_rejects_column_mismatch(tmp_path: Path) -> None:
    first = write_csv(tmp_path / "a.csv", [make_row()])
    other = write_csv(tmp_path / "b.csv", [make_row()], header=(*HEADER, "Extra"))
    loaded, _ = pricing.add_exports([], [first])

    after, errors = pricing.add_exports(loaded, [other])

    assert after == loaded
    assert len(errors) == 1
    assert "b.csv has different columns" in errors[0]
