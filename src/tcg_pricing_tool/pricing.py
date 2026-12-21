"""Load, merge, price and write TCGplayer Seller Portal pricing exports.

This module has no GUI imports; the window calls into it.
"""

from __future__ import annotations

import csv
import zipfile
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING
from xml.etree.ElementTree import ParseError

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from datetime import date
    from pathlib import Path

ID = "TCGplayer Id"
PRODUCT_LINE = "Product Line"
PRODUCT_NAME = "Product Name"
CONDITION = "Condition"
MARKET = "TCG Market Price"
DIRECT_LOW = "TCG Direct Low"
LOW_WITH_SHIPPING = "TCG Low Price With Shipping"
LOW = "TCG Low Price"
TOTAL_QUANTITY = "Total Quantity"
ADD_QUANTITY = "Add to Quantity"
MARKETPLACE = "TCG Marketplace Price"

REQUIRED_COLUMNS = (
    ID,
    PRODUCT_LINE,
    PRODUCT_NAME,
    CONDITION,
    MARKET,
    LOW,
    TOTAL_QUANTITY,
    ADD_QUANTITY,
    MARKETPLACE,
)
PRICE_COLUMNS = (MARKET, DIRECT_LOW, LOW_WITH_SHIPPING, LOW, MARKETPLACE)


class LoadError(Exception):
    """A file could not be loaded; the message is shown to the owner as-is."""


class SaveError(Exception):
    """The repriced file could not be saved; the message names the file."""


@dataclass(frozen=True)
class Row:
    """One export row.

    `values` holds every column as the text read; `prices` holds each price
    column the file has, `None` when blank. `row` is the spreadsheet row
    number, where the header is row 1.
    """

    values: dict[str, str]
    prices: dict[str, Decimal | None]
    total_quantity: int
    source: Path
    row: int
    conflict: bool = False

    @property
    def tcgplayer_id(self) -> str:
        """The row's key."""
        return self.values[ID].strip()

    def price(self, column: str) -> Decimal | None:
        """Return a price column, `None` when blank or absent."""
        return self.prices.get(column)


@dataclass(frozen=True)
class Export:
    """One loaded file: its columns in order and all its rows."""

    path: Path
    columns: tuple[str, ...]
    rows: tuple[Row, ...]


def _parse_price(text: str, where: str, column: str) -> Decimal | None:
    text = text.strip()
    if not text:
        return None
    try:
        value = None if "_" in text else Decimal(text)
    except InvalidOperation:
        value = None
    if value is None or not value.is_finite() or value < 0:
        msg = f"{where}: '{column}' is '{text}', not a valid price"
        raise LoadError(msg)
    return value


def _parse_quantity(text: str, where: str, column: str) -> int:
    text = text.strip()
    if not (text.isascii() and text.isdigit()):
        msg = f"{where}: '{column}' is '{text}', not a whole number"
        raise LoadError(msg)
    return int(text)


def _clean_header(path: Path, header: Sequence[str]) -> tuple[str, ...]:
    names = list(header)
    while names and not names[-1].strip():
        names.pop()
    if not names:
        msg = f"{path.name}: the file has no header row"
        raise LoadError(msg)
    if not all(name.strip() for name in names):
        msg = f"{path.name}: the header has a blank column name"
        raise LoadError(msg)
    for name in names:
        if names.count(name) > 1:
            msg = f"{path.name}: column '{name}' appears more than once"
            raise LoadError(msg)
    missing = [name for name in REQUIRED_COLUMNS if name not in names]
    if missing:
        listed = ", ".join(f"'{name}'" for name in missing)
        msg = f"{path.name}: missing column {listed}"
        raise LoadError(msg)
    return tuple(names)


def _build_row(
    path: Path,
    columns: tuple[str, ...],
    record: Sequence[str],
    number: int,
) -> Row:
    where = f"{path.name}, row {number}"
    if any(cell.strip() for cell in record[len(columns) :]):
        msg = f"{where}: more fields than the header has columns"
        raise LoadError(msg)
    cells = [*record[: len(columns)], *([""] * (len(columns) - len(record)))]
    values = dict(zip(columns, cells, strict=True))
    if not values[ID].strip():
        msg = f"{where}: '{ID}' is blank"
        raise LoadError(msg)
    prices = {
        column: _parse_price(values[column], where, column)
        for column in PRICE_COLUMNS
        if column in values
    }
    total = _parse_quantity(values[TOTAL_QUANTITY], where, TOTAL_QUANTITY)
    if values[ADD_QUANTITY].strip():
        _parse_quantity(values[ADD_QUANTITY], where, ADD_QUANTITY)
    return Row(values, prices, total, path, number)


def _build_export(
    path: Path,
    header: Sequence[str],
    records: Iterable[Sequence[str]],
) -> Export:
    columns = _clean_header(path, header)
    rows = tuple(
        _build_row(path, columns, record, number)
        for number, record in enumerate(records, start=2)
        if any(cell.strip() for cell in record)
    )
    return Export(path, columns, rows)


def _read_csv(path: Path) -> Export:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        records = list(csv.reader(handle))
    if not records:
        msg = f"{path.name}: the file is empty"
        raise LoadError(msg)
    return _build_export(path, records[0], records[1:])


def _cell_text(value: object) -> str:
    """Return a cell as the text it would have in the CSV."""
    if value is None:
        return ""
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    return str(value)


def _read_xlsx(path: Path) -> Export:
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            if not workbook.worksheets:
                msg = f"{path.name}: the workbook has no worksheet"
                raise LoadError(msg)
            records = [
                [_cell_text(cell) for cell in row]
                for row in workbook.worksheets[0].iter_rows(values_only=True)
            ]
        finally:
            workbook.close()
    except (
        InvalidFileException,
        zipfile.BadZipFile,
        KeyError,
        ParseError,
        ValueError,
        TypeError,
    ) as error:
        msg = f"{path.name}: cannot read the workbook ({error})"
        raise LoadError(msg) from error
    if not records:
        msg = f"{path.name}: the first sheet is empty"
        raise LoadError(msg)
    return _build_export(path, records[0], records[1:])


def read_export(path: Path) -> Export:
    """Read one pricing export, checking its columns and numbers."""
    suffix = path.suffix.lower()
    try:
        if suffix == ".csv":
            return _read_csv(path)
        if suffix == ".xlsx":
            return _read_xlsx(path)
    except UnicodeDecodeError as error:
        msg = f"{path.name}: the file is not UTF-8 text"
        raise LoadError(msg) from error
    except (OSError, csv.Error) as error:
        msg = f"{path.name}: cannot read the file ({error})"
        raise LoadError(msg) from error
    msg = f"{path.name}: unsupported file type '{path.suffix}', use a CSV or xlsx file"
    raise LoadError(msg)


@dataclass(frozen=True)
class FileSummary:
    """Row counts of one file alone, before the merge."""

    path: Path
    rows: int
    in_stock: int
    sold_out: int


@dataclass(frozen=True)
class Conflict:
    """A duplicate Id whose price or quantity differs from the kept row."""

    tcgplayer_id: str
    kept: Path
    kept_row: int
    other: Path
    other_row: int


@dataclass(frozen=True)
class LoadResult:
    """The merged in-stock rows of one or more exports, and what was dropped."""

    columns: tuple[str, ...]
    rows: tuple[Row, ...]
    files: tuple[FileSummary, ...]
    dropped: int
    duplicates: int
    conflicts: tuple[Conflict, ...]

    def report(self) -> list[str]:
        """Return the lines to show the owner about the load."""
        sold = "row" if self.dropped == 1 else "rows"
        lines = [f"Dropped {self.dropped} sold-out {sold} (Total Quantity 0)."]
        if self.duplicates:
            dup = "row" if self.duplicates == 1 else "rows"
            lines.append(f"Removed {self.duplicates} identical duplicate {dup}.")
        lines.extend(
            f"TCGplayer Id {c.tcgplayer_id}: {c.other.name} row {c.other_row} "
            f"differs from {c.kept.name} row {c.kept_row}; kept {c.kept.name}"
            for c in self.conflicts
        )
        return lines


def _add_quantity(row: Row) -> int:
    text = row.values[ADD_QUANTITY].strip()
    return int(text) if text else 0


def _same_data(first: Row, other: Row) -> bool:
    return (
        first.prices == other.prices
        and first.total_quantity == other.total_quantity
        and _add_quantity(first) == _add_quantity(other)
    )


def _check_columns(first: Export, other: Export) -> None:
    if set(other.columns) == set(first.columns):
        return
    missing = sorted(set(first.columns) - set(other.columns))
    extra = sorted(set(other.columns) - set(first.columns))
    details = []
    if missing:
        details.append("missing " + ", ".join(f"'{name}'" for name in missing))
    if extra:
        details.append("extra " + ", ".join(f"'{name}'" for name in extra))
    msg = (
        f"{other.path.name} has different columns than {first.path.name}: "
        + "; ".join(details)
    )
    raise LoadError(msg)


def merge_exports(exports: Sequence[Export]) -> LoadResult:
    """Merge exports by TCGplayer Id, first file first, then drop sold-out rows."""
    if not exports:
        msg = "No files to load"
        raise LoadError(msg)
    first = exports[0]
    kept: dict[str, Row] = {}
    conflicts: list[Conflict] = []
    duplicates = 0
    for export in exports:
        _check_columns(first, export)
        for row in export.rows:
            current = kept.get(row.tcgplayer_id)
            if current is None:
                kept[row.tcgplayer_id] = row
            elif _same_data(current, row):
                duplicates += 1
            else:
                kept[row.tcgplayer_id] = replace(current, conflict=True)
                conflicts.append(
                    Conflict(
                        row.tcgplayer_id,
                        current.source,
                        current.row,
                        row.source,
                        row.row,
                    ),
                )
    in_stock = tuple(row for row in kept.values() if row.total_quantity > 0)
    summaries = tuple(
        FileSummary(
            export.path,
            len(export.rows),
            sum(row.total_quantity > 0 for row in export.rows),
            sum(row.total_quantity == 0 for row in export.rows),
        )
        for export in exports
    )
    return LoadResult(
        first.columns,
        in_stock,
        summaries,
        len(kept) - len(in_stock),
        duplicates,
        tuple(conflicts),
    )


def load_exports(paths: Sequence[Path]) -> LoadResult:
    """Read and merge the given export files."""
    return merge_exports([read_export(path) for path in paths])


def add_exports(
    loaded: Sequence[Export],
    paths: Sequence[Path],
) -> tuple[list[Export], list[str]]:
    """Add each file to the loaded exports, leaving out the ones that fail.

    A file already loaded (same resolved path) is skipped silently. A file that
    cannot be read, or whose columns differ from the first file's, is left out
    with the loader's message; the other files still load.
    """
    kept = list(loaded)
    seen = {export.path.resolve() for export in kept}
    errors: list[str] = []
    for path in paths:
        resolved = path.resolve()
        if resolved in seen:
            continue
        try:
            export = read_export(path)
            merge_exports([*kept, export])
        except LoadError as error:
            errors.append(str(error))
            continue
        kept.append(export)
        seen.add(resolved)
    return kept, errors


class Size(StrEnum):
    """TCGplayer's shipping size of a product."""

    SMALL = "Small"
    MEDIUM = "Medium"
    LARGE = "Large"
    EXTRA_LARGE = "Extra Large"


class Basis(StrEnum):
    """Which price is the base: TCG Low or TCG Market."""

    LOW = "low"
    MARKET = "market"


class Reason(StrEnum):
    """Why a row has its price: the last step that changed it."""

    LOW = "TCG Low"
    MARKET = "market"
    MARKET_FALLBACK = "market fallback"
    LOW_FALLBACK = "TCG Low fallback"
    KEPT = "kept (no price data)"
    MINIMUM = "minimum"
    SHIPPING = "shipping adjusted"


class Flag(StrEnum):
    """Something the owner should look at before saving."""

    UNDER_MARKET = "under half of market"
    SHIPPING_ABOVE_BASE = "shipping above base"
    NO_PRICE_DATA = "no price data"
    CONFLICT = "conflicting duplicate"


DEFAULT_RATES: Mapping[Size, Decimal] = MappingProxyType(
    {
        Size.SMALL: Decimal(0),
        Size.MEDIUM: Decimal("9.99"),
        Size.LARGE: Decimal("14.90"),
        Size.EXTRA_LARGE: Decimal("24.99"),
    },
)
ONE_CENT = Decimal("0.01")
_UNDER_MARKET_GAP = Decimal(1)


@dataclass(frozen=True)
class PricingSettings:
    """The owner's pricing settings. The Small rate is stored but never applied."""

    basis: Basis = Basis.LOW
    minimum: Decimal = Decimal("0.25")
    rates: Mapping[Size, Decimal] = field(default_factory=lambda: DEFAULT_RATES)


@dataclass(frozen=True)
class Priced:
    """A row with its new price.

    `base` is the step 2 price before the shipping adjustment (`None` when the
    row has no price data); `price` is the final price, rounded to the cent.
    """

    row: Row
    size: Size
    base: Decimal | None
    price: Decimal
    reason: Reason
    flags: tuple[Flag, ...]


def _base(row: Row, basis: Basis) -> tuple[Decimal | None, Reason]:
    low, market = row.price(LOW), row.price(MARKET)
    if basis is Basis.MARKET:
        if market is not None:
            return market, Reason.MARKET
        if low is not None:
            return low, Reason.LOW_FALLBACK
    else:
        if low is not None:
            return low, Reason.LOW
        if market is not None:
            return market, Reason.MARKET_FALLBACK
    return None, Reason.KEPT


def _round_cents(value: Decimal) -> Decimal:
    return value.quantize(ONE_CENT, rounding=ROUND_HALF_UP)


def _flags(
    row: Row,
    base: Decimal | None,
    *,
    shipping_above_base: bool,
) -> tuple[Flag, ...]:
    market = row.price(MARKET)
    found = {
        Flag.UNDER_MARKET: (
            base is not None
            and market is not None
            and base < market / 2
            and market - base >= _UNDER_MARKET_GAP
        ),
        Flag.SHIPPING_ABOVE_BASE: shipping_above_base,
        Flag.NO_PRICE_DATA: base is None,
        Flag.CONFLICT: row.conflict,
    }
    return tuple(flag for flag in Flag if found[flag])


def price_row(
    row: Row,
    settings: PricingSettings,
    size: Size = Size.SMALL,
) -> Priced:
    """Price one row: base, shipping adjustment, minimum, rounding, in that order."""
    base, reason = _base(row, settings.basis)
    rate = Decimal(0) if size is Size.SMALL else settings.rates[size]
    if base is None:
        # No price data: keep the current price, with no shipping adjustment.
        value = row.price(MARKETPLACE) or Decimal(0)
        shipping_above_base = False
    else:
        value = base - rate
        shipping_above_base = rate > base
        if rate > 0:
            reason = Reason.SHIPPING
    if value < settings.minimum:
        value, reason = settings.minimum, Reason.MINIMUM
    price = _round_cents(value)
    if price < ONE_CENT:
        price, reason = ONE_CENT, Reason.MINIMUM
    flags = _flags(row, base, shipping_above_base=shipping_above_base)
    return Priced(row, size, base, price, reason, flags)


def price_rows(
    rows: Iterable[Row],
    settings: PricingSettings,
    sizes: Mapping[str, Size] | None = None,
) -> tuple[Priced, ...]:
    """Price rows in order; a row whose Id is not in `sizes` is Small."""
    sizes = sizes or {}
    return tuple(
        price_row(row, settings, sizes.get(row.tcgplayer_id, Size.SMALL))
        for row in rows
    )


UNOPENED = "Unopened"


def default_size(row: Row) -> Size:
    """Return Medium for a row whose Condition is exactly "Unopened", else Small."""
    if row.values.get(CONDITION, "").strip() == UNOPENED:
        return Size.MEDIUM
    return Size.SMALL


def row_sizes(rows: Iterable[Row], saved: Mapping[str, Size]) -> dict[str, Size]:
    """Return each row's size by TCGplayer Id: the saved size, else the default."""
    return {
        row.tcgplayer_id: saved.get(row.tcgplayer_id) or default_size(row)
        for row in rows
    }


@dataclass(frozen=True)
class Summary:
    """Counts and listed values (price times Total Quantity) for the preview."""

    in_stock: int
    dropped: int
    changed: int
    up: int
    down: int
    at_minimum: int
    flagged: int
    value_before: Decimal
    value_after: Decimal


def summarize(
    load: LoadResult,
    priced: Sequence[Priced],
    settings: PricingSettings,
) -> Summary:
    """Summarize repricing; a blank current price counts as 0 in the listed value."""
    minimum = max(_round_cents(settings.minimum), ONE_CENT)
    up = down = 0
    before = after = Decimal(0)
    for item in priced:
        current = item.row.price(MARKETPLACE)
        quantity = item.row.total_quantity
        up += current is None or item.price > current
        down += current is not None and item.price < current
        before += (current or Decimal(0)) * quantity
        after += item.price * quantity
    return Summary(
        in_stock=len(load.rows),
        dropped=load.dropped,
        changed=up + down,
        up=up,
        down=down,
        at_minimum=sum(item.price == minimum for item in priced),
        flagged=sum(bool(item.flags) for item in priced),
        value_before=before,
        value_after=after,
    )


def format_price(price: Decimal) -> str:
    """Return a price as the export writes it, with four decimal places."""
    return f"{price:.4f}"


def write_repriced(
    path: Path, columns: Sequence[str], priced: Iterable[Priced]
) -> None:
    """Write the repriced rows in the export's layout; never overwrites `path`.

    A write that fails partway removes the partial file it created.
    """
    with path.open("x", encoding="utf-8", newline="") as handle:
        try:
            writer = csv.writer(
                handle,
                quoting=csv.QUOTE_ALL,
                lineterminator="\r\n",
            )
            writer.writerow(columns)
            for item in priced:
                values = {
                    **item.row.values,
                    MARKETPLACE: format_price(item.price),
                    ADD_QUANTITY: "0",
                }
                writer.writerow([values[column] for column in columns])
        except BaseException:
            handle.close()
            path.unlink(missing_ok=True)
            raise


def repriced_path(first_input: Path, today: date, counter: int = 1) -> Path:
    """Return `<name>_repriced_<date>.csv` beside the input, `_<n>` from 2 on."""
    suffix = f"_{counter}" if counter > 1 else ""
    name = f"{first_input.stem}_repriced_{today.isoformat()}{suffix}.csv"
    return first_input.with_name(name)


def save_repriced(
    first_input: Path,
    columns: Sequence[str],
    priced: Sequence[Priced],
    today: date,
) -> Path:
    """Save beside the first input under a name that is not taken; return it."""
    counter = 1
    while True:
        path = repriced_path(first_input, today, counter)
        try:
            write_repriced(path, columns, priced)
        except FileExistsError:
            counter += 1
        except OSError as error:
            msg = f"{path.name}: cannot save the file ({error})"
            raise SaveError(msg) from error
        else:
            return path
