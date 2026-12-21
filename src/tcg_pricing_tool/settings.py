"""The settings file: load, check and save `settings.json`.

This module has no GUI imports; the window calls into it.
"""

from __future__ import annotations

import contextlib
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import platformdirs

from tcg_pricing_tool.options import OptionError, format_amount, parse_money
from tcg_pricing_tool.pricing import (
    DEFAULT_RATES,
    Basis,
    PricingSettings,
    Size,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from decimal import Decimal

APP_NAME = "tcg_pricing_tool"
FILE_NAME = "settings.json"
VERSION = 1
_PAID_SIZES = (Size.MEDIUM, Size.LARGE, Size.EXTRA_LARGE)


class SettingsError(Exception):
    """The settings could not be checked or saved; the message says why."""


@dataclass(frozen=True)
class Settings:
    """Everything the file holds: pricing options and sizes by TCGplayer Id."""

    pricing: PricingSettings = field(default_factory=PricingSettings)
    sizes: Mapping[str, Size] = field(default_factory=dict)


@dataclass(frozen=True)
class Loaded:
    """What loading gave: the settings, a message for the owner, and whether saving is safe."""

    settings: Settings
    message: str | None
    writable: bool


def settings_path() -> Path:
    """Return where `settings.json` lives."""
    return Path(platformdirs.user_config_dir(APP_NAME)) / FILE_NAME


def to_json(settings: Settings) -> dict[str, object]:
    """Return the JSON form: amounts as strings, sizes sorted by Id."""
    pricing = settings.pricing
    return {
        "version": VERSION,
        "basis": pricing.basis.value,
        "minimum": format_amount(pricing.minimum),
        "rates": {
            size.value: format_amount(pricing.rates[size]) for size in _PAID_SIZES
        },
        "sizes": {key: settings.sizes[key].value for key in sorted(settings.sizes)},
    }


def _amount(value: object, label: str) -> Decimal:
    if not isinstance(value, str):
        msg = f"{label} is not an amount"
        raise SettingsError(msg)
    try:
        return parse_money(value, label)
    except OptionError as error:
        raise SettingsError(str(error)) from error


def _size(value: object, label: str) -> Size:
    try:
        return Size(value)
    except ValueError as error:
        msg = f"{label} is not a size: {value!r}"
        raise SettingsError(msg) from error


def _section(data: Mapping[str, object], key: str) -> Mapping[str, object]:
    value = data.get(key, {})
    if not isinstance(value, dict):
        msg = f"{key} is not an object"
        raise SettingsError(msg)
    return value


def from_json(data: object) -> Settings:
    """Check parsed JSON and return the settings; a missing key takes its default."""
    if not isinstance(data, dict):
        msg = "the top level is not an object"
        raise SettingsError(msg)
    version = data.get("version", VERSION)
    if type(version) is not int or version != VERSION:
        msg = f"unknown version {version!r}"
        raise SettingsError(msg)
    defaults = PricingSettings()
    basis = defaults.basis
    if "basis" in data:
        try:
            basis = Basis(data["basis"])
        except ValueError as error:
            msg = f"unknown basis {data['basis']!r}"
            raise SettingsError(msg) from error
    minimum = (
        _amount(data["minimum"], "minimum") if "minimum" in data else defaults.minimum
    )
    rates = dict(DEFAULT_RATES)
    saved_rates = _section(data, "rates")
    for size in _PAID_SIZES:
        if size.value in saved_rates:
            rates[size] = _amount(saved_rates[size.value], f"{size.value} rate")
    sizes: dict[str, Size] = {}
    for key, value in _section(data, "sizes").items():
        if not key.strip():
            msg = "a saved size has a blank TCGplayer Id"
            raise SettingsError(msg)
        sizes[key] = _size(value, f"size of {key}")
    return Settings(PricingSettings(basis, minimum, rates), sizes)


def load_settings(path: Path) -> Loaded:
    """Read the file; never raise, and never touch the file."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Loaded(
            Settings(), "No saved settings yet; using the defaults.", writable=True
        )
    except (OSError, UnicodeDecodeError) as error:
        return _unreadable(path, str(error))
    try:
        return Loaded(from_json(json.loads(text)), None, writable=True)
    except (ValueError, RecursionError, SettingsError) as error:
        return _unreadable(path, str(error))


def _unreadable(path: Path, reason: str) -> Loaded:
    message = (
        f"Could not read the settings file {path}: {reason}. "
        "Using the defaults. Changes won't be saved over that file "
        "until it is fixed or removed."
    )
    return Loaded(Settings(), message, writable=False)


def save_settings(path: Path, settings: Settings) -> None:
    """Write the file atomically, or raise `SettingsError` naming the path."""
    temp_name: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f"{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_name = handle.name
            json.dump(to_json(settings), handle, indent=2)
            handle.write("\n")
        Path(temp_name).replace(path)
    except OSError as error:
        if temp_name is not None:
            with contextlib.suppress(OSError):
                Path(temp_name).unlink()
        msg = f"Could not save settings to {path}: {error}"
        raise SettingsError(msg) from error
