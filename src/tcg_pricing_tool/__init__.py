"""The tcg_pricing_tool package."""


def main() -> None:
    """Open the window."""
    from tcg_pricing_tool import gui  # noqa: PLC0415

    gui.run()
