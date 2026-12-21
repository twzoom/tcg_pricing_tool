"""Smoke test of the package."""

import tcg_pricing_tool


def test_main() -> None:
    assert callable(tcg_pricing_tool.main)
