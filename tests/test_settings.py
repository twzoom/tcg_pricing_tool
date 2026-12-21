"""Tests for the settings file; they only touch a temporary folder."""

from __future__ import annotations

import ast
import json
from decimal import Decimal
from pathlib import Path

import platformdirs
import pytest

from tcg_pricing_tool import settings as settings_module
from tcg_pricing_tool.pricing import Basis, PricingSettings, Size
from tcg_pricing_tool.settings import (
    Settings,
    SettingsError,
    load_settings,
    save_settings,
    settings_path,
)

D = Decimal


def custom() -> Settings:
    pricing = PricingSettings(
        Basis.MARKET,
        D("0.50"),
        {
            Size.SMALL: D(0),
            Size.MEDIUM: D("8.25"),
            Size.LARGE: D("15.00"),
            Size.EXTRA_LARGE: D("30.10"),
        },
    )
    return Settings(pricing, {"20": Size.LARGE, "3": Size.SMALL})


def test_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    save_settings(path, custom())

    loaded = load_settings(path)

    assert loaded.message is None
    assert loaded.writable
    assert loaded.settings == custom()
    assert loaded.settings.pricing.minimum == D("0.50")
    assert loaded.settings.pricing.rates[Size.MEDIUM] == D("8.25")


def test_save_creates_folder(tmp_path: Path) -> None:
    path = tmp_path / "a" / "b" / "settings.json"

    save_settings(path, Settings())

    assert [p.name for p in path.parent.iterdir()] == ["settings.json"]


def test_save_failure_names_file(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    path = blocker / "settings.json"

    with pytest.raises(SettingsError, match=r"settings\.json"):
        save_settings(path, Settings())


def test_missing_file(tmp_path: Path) -> None:
    loaded = load_settings(tmp_path / "settings.json")

    assert loaded.settings == Settings()
    assert loaded.message
    assert loaded.writable


def _json(**changes: object) -> bytes:
    data: dict[str, object] = {
        "version": 1,
        "basis": "low",
        "minimum": "0.25",
        "rates": {"Medium": "9.99"},
        "sizes": {"1": "Large"},
    }
    data.update(changes)
    return json.dumps(data).encode()


@pytest.mark.parametrize(
    "content",
    [
        b"{not json",
        b"[]",
        _json(basis="high"),
        _json(minimum="abc"),
        _json(minimum=1),
        _json(rates={"Medium": "-1"}),
        _json(rates=[]),
        _json(sizes={"1": "Huge"}),
        _json(sizes={" ": "Large"}),
        _json(version=2),
        _json(version=True),
        b'{"minimum": ' + b"1" * 5000 + b"}",
        b"[" * 100000,
        b"\xff\xfe\x00bad",
    ],
)
def test_unreadable_file(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "settings.json"
    path.write_bytes(content)

    loaded = load_settings(path)

    assert loaded.settings == Settings()
    assert str(path) in (loaded.message or "")
    assert not loaded.writable
    assert path.read_bytes() == content


def test_partial_file(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"minimum": "1.00", "mystery": True, "rates": {"Large": "20"}}),
        encoding="utf-8",
    )

    loaded = load_settings(path)

    assert loaded.writable
    assert loaded.message is None
    pricing = loaded.settings.pricing
    assert pricing.minimum == D("1.00")
    assert pricing.basis is Basis.LOW
    assert pricing.rates[Size.LARGE] == D("20")
    assert pricing.rates[Size.MEDIUM] == D("9.99")
    assert loaded.settings.sizes == {}


def test_settings_path() -> None:
    expected = Path(platformdirs.user_config_dir("tcg_pricing_tool"))

    assert settings_path() == expected / "settings.json"


def test_settings_has_no_gui_imports() -> None:
    tree = ast.parse(Path(settings_module.__file__).read_text(encoding="utf-8"))
    imported = {
        name
        for node in ast.walk(tree)
        for name in (
            [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else [node.module or ""]
            if isinstance(node, ast.ImportFrom)
            else []
        )
    }

    assert not {
        name
        for name in imported
        if name.split(".")[0] in {"tkinter", "tkinterdnd2"} or name.endswith(".gui")
    }
