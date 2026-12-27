"""Structure tests of the window module; no window is opened."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from tcg_pricing_tool import gui, pricing
from tests.exports import make_row, write_csv


def _imports() -> set[str]:
    tree = ast.parse(Path(gui.__file__).read_text(encoding="utf-8"))
    return {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        (node.module or "").split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }


def test_gui_imports_without_window() -> None:
    assert callable(gui.run)
    assert gui.TITLE == "TCG Pricing Tool"


def test_gui_leaves_loading_to_pricing() -> None:
    assert not _imports() & {"csv", "openpyxl", "zipfile"}


def test_gui_leaves_settings_file_to_settings() -> None:
    assert not _imports() & {"json", "platformdirs"}


def test_gui_leaves_browser_to_portal() -> None:
    assert "playwright" not in _imports()


def test_download_replaces_loaded_files(tmp_path: Path) -> None:
    old = write_csv(tmp_path / "old.csv", [make_row()])
    new = write_csv(tmp_path / "new.csv", [make_row()])
    status: list[str] = []
    window = SimpleNamespace(
        exports=[pricing.read_export(old)],
        status=SimpleNamespace(set=status.append),
        _reload=lambda: None,
    )
    gui.App._downloaded(cast("Any", window), new)
    assert [export.path for export in window.exports] == [new]
    assert status == [f"Downloaded {new}"]
