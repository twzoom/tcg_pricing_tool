"""Structure tests of the window module; no window is opened."""

from __future__ import annotations

import ast
from pathlib import Path

from tcg_pricing_tool import gui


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
