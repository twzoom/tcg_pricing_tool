"""Tests for the preview table's columns, search and sort."""

from __future__ import annotations

import ast
from pathlib import Path

from tcg_pricing_tool import preview, pricing
from tests.exports import HEADER, make_row, write_csv


def _rows(tmp_path: Path, rows: list[dict[str, str]]) -> list[pricing.Row]:
    path = write_csv(tmp_path / "a.csv", rows)
    return list(pricing.load_exports([path]).rows)


def _ids(rows: list[pricing.Row]) -> list[str]:
    return [row.tcgplayer_id for row in rows]


def test_columns_match_spec() -> None:
    assert [c.heading for c in preview.COLUMNS] == [
        "Product",
        "Set",
        "Condition",
        "Qty",
        "Market",
        "TCG Low",
        "Direct Low",
        "Low With Shipping",
        "Current price",
    ]


def test_row_values_format(tmp_path: Path) -> None:
    rows = _rows(
        tmp_path,
        [make_row(TCG_Low_Price="0.9900", TCG_Direct_Low="", Total_Quantity="7")],
    )

    values = preview.row_values(rows[0])

    assert values == (
        "Test Card",
        "Test Set",
        "Near Mint",
        "7",
        "$1.25",
        "$0.99",
        "",
        "$1.99",
        "$1.10",
    )
    assert preview.cell(rows[0], "low") == "$0.99"


def test_format_price_shows_fractions_exactly(tmp_path: Path) -> None:
    rows = _rows(tmp_path, [make_row(TCG_Low_Price="0.9950")])

    assert preview.cell(rows[0], "low") == "$0.995"


def test_set_blank_without_column(tmp_path: Path) -> None:
    header = tuple(name for name in HEADER if name != "Set Name")
    path = write_csv(tmp_path / "a.csv", [make_row()], header=header)
    rows = pricing.load_exports([path]).rows

    assert preview.cell(rows[0], "set") == ""


def test_sort_numeric_by_value(tmp_path: Path) -> None:
    rows = _rows(
        tmp_path,
        [
            make_row(TCGplayer_Id="1", Total_Quantity="10"),
            make_row(TCGplayer_Id="2", Total_Quantity="9"),
            make_row(TCGplayer_Id="3", Total_Quantity="100"),
        ],
    )

    assert _ids(preview.sort_rows(rows, "qty")) == ["2", "1", "3"]
    assert _ids(preview.sort_rows(rows, "qty", descending=True)) == ["3", "1", "2"]


def test_sort_price_by_value(tmp_path: Path) -> None:
    rows = _rows(
        tmp_path,
        [
            make_row(TCGplayer_Id="1", TCG_Low_Price="10.0000"),
            make_row(TCGplayer_Id="2", TCG_Low_Price="9.0000"),
            make_row(TCGplayer_Id="3", TCG_Low_Price="9.5000"),
        ],
    )

    assert _ids(preview.sort_rows(rows, "low")) == ["2", "3", "1"]
    assert _ids(preview.sort_rows(rows, "low", descending=True)) == ["1", "3", "2"]


def test_sort_blanks_last(tmp_path: Path) -> None:
    rows = _rows(
        tmp_path,
        [
            make_row(TCGplayer_Id="1", TCG_Direct_Low=""),
            make_row(TCGplayer_Id="2", TCG_Direct_Low="1.50"),
            make_row(TCGplayer_Id="3", TCG_Direct_Low="0.50"),
        ],
    )

    assert _ids(preview.sort_rows(rows, "direct_low")) == ["3", "2", "1"]
    assert _ids(preview.sort_rows(rows, "direct_low", descending=True)) == [
        "2",
        "3",
        "1",
    ]


def test_sort_text_ignores_case_and_is_stable(tmp_path: Path) -> None:
    rows = _rows(
        tmp_path,
        [
            make_row(TCGplayer_Id="1", Product_Name="banana"),
            make_row(TCGplayer_Id="2", Product_Name="Apple"),
            make_row(TCGplayer_Id="3", Product_Name="Banana"),
        ],
    )

    assert _ids(preview.sort_rows(rows, "product")) == ["2", "1", "3"]
    assert _ids(preview.sort_rows(rows, "product", descending=True)) == [
        "1",
        "3",
        "2",
    ]


def test_filter_product_or_set(tmp_path: Path) -> None:
    rows = _rows(
        tmp_path,
        [
            make_row(TCGplayer_Id="1", Product_Name="Dawnblade", Set_Name="Welcome"),
            make_row(TCGplayer_Id="2", Product_Name="Other", Set_Name="Dawn Set"),
            make_row(TCGplayer_Id="3", Product_Name="Third", Set_Name="Nope"),
        ],
    )

    assert _ids(preview.filter_rows(rows, "  DAWN ")) == ["1", "2"]


def test_filter_blank_keeps_all(tmp_path: Path) -> None:
    rows = _rows(
        tmp_path,
        [make_row(TCGplayer_Id="2"), make_row(TCGplayer_Id="1")],
    )

    assert _ids(preview.filter_rows(rows, "   ")) == ["2", "1"]


def test_summary_text(tmp_path: Path) -> None:
    one = write_csv(
        tmp_path / "a.csv",
        [make_row(TCGplayer_Id="1"), make_row(TCGplayer_Id="2", Total_Quantity="0")],
    )

    assert (
        preview.summary_text(pricing.load_exports([one]))
        == "1 in stock · 1 sold-out row dropped"
    )

    two = write_csv(
        tmp_path / "b.csv",
        [make_row(TCGplayer_Id="1"), make_row(TCGplayer_Id="2", Total_Quantity="0")],
    )
    text = preview.summary_text(pricing.load_exports([one, two]))

    assert (
        text == "1 in stock · 1 sold-out row dropped · 2 identical duplicates removed"
    )


def test_summary_text_conflicts_and_separators() -> None:
    row = pricing.Row({}, {}, 1, Path("a.csv"), 2)
    conflict = pricing.Conflict("1", Path("a.csv"), 2, Path("b.csv"), 2)
    result = pricing.LoadResult(
        (),
        (row,) * 1234,
        (),
        1451,
        0,
        (conflict,),
    )

    assert preview.summary_text(result) == (
        "1,234 in stock · 1,451 sold-out rows dropped"
        " · 1 conflicting duplicate (first file's row kept)"
    )


def test_preview_has_no_gui_imports() -> None:
    tree = ast.parse(Path(preview.__file__).read_text(encoding="utf-8"))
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


def test_priced_values_and_summary_text(tmp_path: Path) -> None:
    path = write_csv(
        tmp_path / "a.csv",
        [
            make_row(
                TCGplayer_Id="1", TCG_Low_Price="0.99", TCG_Marketplace_Price="1.10"
            ),
            make_row(
                TCGplayer_Id="2", TCG_Low_Price="0.99", TCG_Marketplace_Price="0.99"
            ),
        ],
    )
    load = pricing.load_exports([path])
    settings = pricing.PricingSettings()
    priced = pricing.price_rows(load.rows, settings)

    moved, kept = (preview.priced_values(item) for item in priced)

    assert moved[len(preview.COLUMNS) :] == (
        "$0.99",
        "-$0.11 (-10.0%)",
        "TCG Low",
        "Small",
        "",
    )
    assert kept[len(preview.COLUMNS) + 1] == ""
    assert preview.summary_text(load, pricing.summarize(load, priced, settings)) == (
        "2 in stock · 0 sold-out rows dropped · 1 changed (1 down, 0 up)"
        " · 0 at the minimum · 0 flagged · listed value $6.27 to $5.94"
    )


def test_sort_priced_by_new_columns(tmp_path: Path) -> None:
    path = write_csv(
        tmp_path / "a.csv",
        [
            make_row(
                TCGplayer_Id="1", TCG_Low_Price="2.00", TCG_Marketplace_Price="2.50"
            ),
            make_row(
                TCGplayer_Id="2", TCG_Low_Price="0.99", TCG_Marketplace_Price="0.50"
            ),
            make_row(
                TCGplayer_Id="3", TCG_Low_Price="5.00", TCG_Marketplace_Price="5.00"
            ),
        ],
    )
    load = pricing.load_exports([path])
    items = pricing.price_rows(load.rows, pricing.PricingSettings())

    def ids(key: str, *, descending: bool = False) -> list[str]:
        sorted_items = preview.sort_priced(items, key, descending=descending)
        return [item.row.tcgplayer_id for item in sorted_items]

    assert ids("new") == ["2", "1", "3"]
    assert ids("change") == ["1", "3", "2"]
    assert ids("change", descending=True) == ["2", "3", "1"]
    assert ids("reason") == ["1", "2", "3"]
    assert ids("product") == ["1", "2", "3"]
