"""The window: files, options, preview, summary and save.

This module holds window code only; loading and the preview's logic live in
`pricing.py` and `preview.py`.
"""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont
from typing import TYPE_CHECKING, Any

from tcg_pricing_tool import options, preview, pricing

if TYPE_CHECKING:
    from collections.abc import Sequence
    from decimal import Decimal

TITLE = "TCG Pricing Tool"
DROP_HINT = "Drop exports here, or use Open…"
NO_DROP_HINT = (
    "Drag and drop is not available on this computer. Use Open… to add exports."
)
NO_FILES = "No files loaded"
FILE_TYPES = (
    ("Pricing exports", "*.csv *.xlsx"),
    ("CSV", "*.csv"),
    ("Excel", "*.xlsx"),
    ("All files", "*.*"),
)
FILE_COLUMNS = (
    ("file", "File", 300, False),
    ("rows", "Rows", 80, True),
    ("in_stock", "In stock", 80, True),
    ("sold_out", "Sold out dropped", 120, True),
)
UP_COLOR = "#d6f0d6"
DOWN_COLOR = "#f6d6d6"
NUMERIC_WIDTH = 100
TEXT_WIDTH = 160


def _set_dpi_awareness() -> None:
    """Keep text sharp on high-DPI Windows screens."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return


class App:
    """The window and the state behind it."""

    def __init__(self, root: tk.Tk, *, can_drop: bool) -> None:
        """Build the window; `can_drop` is whether drag and drop loaded."""
        self.root = root
        self.exports: list[pricing.Export] = []
        self.result: pricing.LoadResult | None = None
        self.sort_key: str | None = None
        self.descending = False
        self.last_folder: str | None = None
        self.search = tk.StringVar()
        self.summary = tk.StringVar(value=NO_FILES)
        self.status = tk.StringVar()
        self.priced: tuple[pricing.Priced, ...] = ()
        self.totals: pricing.Summary | None = None
        self.basis = tk.StringVar(value=pricing.Basis.LOW.value)
        self.line = tk.StringVar(value=options.LineFilter.ALL.value)
        self.changed_only = tk.BooleanVar(value=False)
        defaults = pricing.PricingSettings()
        self.minimum = defaults.minimum
        self.rates = dict(defaults.rates)
        self.minimum_text = tk.StringVar(value=options.format_amount(self.minimum))
        self.rate_text = {
            size: tk.StringVar(value=options.format_amount(self.rates[size]))
            for size in options.RATE_LABELS
        }
        root.title(TITLE)
        root.geometry("1100x700")
        root.minsize(800, 500)
        frame = ttk.Frame(root, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)
        self._build_files(frame, can_drop=can_drop)
        self._build_options(frame)
        self._build_preview(frame)
        ttk.Label(frame, textvariable=self.summary, relief=tk.SUNKEN, padding=4).grid(
            row=3,
            column=0,
            sticky="ew",
            pady=(8, 0),
        )
        bottom = ttk.Frame(frame)
        bottom.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        bottom.columnconfigure(0, weight=1)
        ttk.Label(bottom, textvariable=self.status).grid(row=0, column=0, sticky="w")
        self.save_button = ttk.Button(
            bottom,
            text="Save",
            command=self.save,
            state=tk.DISABLED,
        )
        self.save_button.grid(row=0, column=1, sticky="e")
        if can_drop:
            self._register_drop(root)
        self.search.trace_add("write", lambda *_: self._refresh_preview())

    def _build_files(self, parent: ttk.Frame, *, can_drop: bool) -> None:
        box = ttk.LabelFrame(parent, text="Files", padding=6)
        box.grid(row=0, column=0, sticky="ew")
        box.columnconfigure(0, weight=1)
        hint = tk.Label(
            box,
            text=DROP_HINT if can_drop else NO_DROP_HINT,
            relief=tk.GROOVE,
            pady=10,
        )
        hint.grid(row=0, column=0, sticky="ew")
        buttons = ttk.Frame(box)
        buttons.grid(row=0, column=1, padx=(8, 0))
        ttk.Button(buttons, text="Open…", command=self.open_files).pack(
            side=tk.LEFT,
            padx=(0, 6),
        )
        ttk.Button(buttons, text="Clear", command=self.clear).pack(side=tk.LEFT)
        self.files = ttk.Treeview(
            box,
            columns=[key for key, *_ in FILE_COLUMNS],
            show="headings",
            height=3,
            selectmode="none",
        )
        for key, heading, width, numeric in FILE_COLUMNS:
            self.files.heading(key, text=heading)
            self.files.column(
                key,
                width=width,
                anchor=tk.E if numeric else tk.W,
                stretch=key == "file",
            )
        self.files.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))

    def _build_options(self, parent: ttk.Frame) -> None:
        box = ttk.LabelFrame(parent, text="Options", padding=6)
        box.grid(row=1, column=0, sticky="ew", pady=8)
        ttk.Label(box, text="Price basis:").pack(side=tk.LEFT)
        for text, basis in (
            ("TCG Low", pricing.Basis.LOW),
            ("Market", pricing.Basis.MARKET),
        ):
            ttk.Radiobutton(
                box,
                text=text,
                value=basis.value,
                variable=self.basis,
                command=self._reprice,
            ).pack(side=tk.LEFT, padx=(6, 0))
        self._money_entry(box, options.MINIMUM_LABEL, self.minimum_text, None)
        for size, label in options.RATE_LABELS.items():
            self._money_entry(box, label, self.rate_text[size], size)
        ttk.Label(box, text="Product line:").pack(side=tk.LEFT, padx=(16, 0))
        choice = ttk.Combobox(
            box,
            textvariable=self.line,
            values=[line.value for line in options.LineFilter],
            state="readonly",
            width=18,
        )
        choice.pack(side=tk.LEFT, padx=6)
        choice.bind("<<ComboboxSelected>>", lambda _: self._refresh_preview())

    def _money_entry(
        self,
        parent: tk.Misc,
        label: str,
        text: tk.StringVar,
        size: pricing.Size | None,
    ) -> None:
        ttk.Label(parent, text=f"{label.removesuffix(' price')}: $").pack(
            side=tk.LEFT,
            padx=(16, 0),
        )
        entry = ttk.Entry(parent, textvariable=text, width=7)
        entry.pack(side=tk.LEFT)
        text.trace_add("write", lambda *_: self._live_money(label, text, size))
        entry.bind("<Return>", lambda _: self._commit_money(label, text, size))
        entry.bind("<FocusOut>", lambda _: self._commit_money(label, text, size))

    def _current(self, size: pricing.Size | None) -> Decimal:
        return self.minimum if size is None else self.rates[size]

    def _store(self, size: pricing.Size | None, value: Decimal) -> None:
        if size is None:
            self.minimum = value
        else:
            self.rates[size] = value

    def _live_money(
        self,
        label: str,
        text: tk.StringVar,
        size: pricing.Size | None,
    ) -> None:
        """Re-run the rules as the text parses; refuse bad text on commit."""
        value, error = options.update_money(self._current(size), text.get(), label)
        if error is None and value != self._current(size):
            self._store(size, value)
            self.status.set("")
            self._reprice()

    def _commit_all_money(self) -> None:
        """Refuse any bad text still in an entry before the file is written."""
        self._commit_money(options.MINIMUM_LABEL, self.minimum_text, None)
        for size, label in options.RATE_LABELS.items():
            self._commit_money(label, self.rate_text[size], size)

    def _commit_money(
        self,
        label: str,
        text: tk.StringVar,
        size: pricing.Size | None,
    ) -> None:
        """Keep the last good value and say why when the text was refused."""
        value, error = options.update_money(self._current(size), text.get(), label)
        if error:
            self.status.set(error)
            text.set(options.format_amount(value))

    def _build_preview(self, parent: ttk.Frame) -> None:
        box = ttk.LabelFrame(parent, text="Preview", padding=6)
        box.grid(row=2, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(1, weight=1)
        top = ttk.Frame(box)
        top.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        ttk.Label(top, text="Search:").pack(side=tk.LEFT)
        ttk.Entry(top, textvariable=self.search, width=40).pack(side=tk.LEFT, padx=6)
        ttk.Checkbutton(
            top,
            text="Changed only",
            variable=self.changed_only,
            command=self._refresh_preview,
        ).pack(side=tk.LEFT, padx=12)
        self.table = ttk.Treeview(
            box,
            columns=[
                column.key for column in (*preview.COLUMNS, *preview.PRICED_COLUMNS)
            ],
            show="headings",
        )
        self.table.tag_configure("up", background=UP_COLOR)
        self.table.tag_configure("down", background=DOWN_COLOR)
        self.bold = tkfont.nametofont("TkDefaultFont").copy()
        self.bold.configure(weight="bold")
        self.table.tag_configure("flagged", font=self.bold)
        for column in (*preview.COLUMNS, *preview.PRICED_COLUMNS):
            self.table.heading(
                column.key,
                text=column.heading,
                command=lambda key=column.key: self._sort_by(key),
            )
            self.table.column(
                column.key,
                width=NUMERIC_WIDTH if column.numeric else TEXT_WIDTH,
                anchor=tk.E if column.numeric else tk.W,
            )
        vertical = ttk.Scrollbar(box, orient=tk.VERTICAL, command=self.table.yview)
        horizontal = ttk.Scrollbar(box, orient=tk.HORIZONTAL, command=self.table.xview)
        self.table.configure(
            yscrollcommand=vertical.set,
            xscrollcommand=horizontal.set,
        )
        self.table.grid(row=1, column=0, sticky="nsew")
        vertical.grid(row=1, column=1, sticky="ns")
        horizontal.grid(row=2, column=0, sticky="ew")

    def _register_drop(self, root: tk.Tk) -> None:
        from tkinterdnd2 import DND_FILES  # noqa: PLC0415

        stack: list[tk.Misc] = list(root.winfo_children())
        while stack:
            widget = stack.pop()
            widget.drop_target_register(DND_FILES)  # type: ignore[attr-defined]
            widget.dnd_bind("<<Drop>>", self._on_drop)  # type: ignore[attr-defined]
            stack.extend(widget.winfo_children())

    def _on_drop(self, event: Any) -> str:  # noqa: ANN401
        paths = [Path(name) for name in self.root.tk.splitlist(event.data)]
        self.add_files(paths)
        return str(event.action)

    def open_files(self) -> None:
        """Ask for files and add them."""
        names = filedialog.askopenfilenames(
            title="Open pricing exports",
            filetypes=FILE_TYPES,
            initialdir=self.last_folder,
        )
        if not names:
            return
        paths = [Path(name) for name in names]
        self.last_folder = str(paths[0].parent)
        self.add_files(paths)

    def add_files(self, paths: Sequence[Path]) -> None:
        """Add files to what is loaded; show the ones that fail in one box."""
        self.exports, errors = pricing.add_exports(self.exports, paths)
        if errors:
            message = "\n".join(errors)
            if self.exports:
                message += "\n\nEarlier files are still loaded."
            messagebox.showerror(
                "Could not load some files",
                message,
                parent=self.root,
            )
        self._reload()

    def clear(self) -> None:
        """Forget every loaded file."""
        self.exports = []
        self._reload()

    def _reload(self) -> None:
        self.result = pricing.merge_exports(self.exports) if self.exports else None
        self.files.delete(*self.files.get_children())
        if self.result:
            for summary in self.result.files:
                self.files.insert(
                    "",
                    tk.END,
                    values=(
                        summary.path.name,
                        f"{summary.rows:,}",
                        f"{summary.in_stock:,}",
                        f"{summary.sold_out:,}",
                    ),
                )
        self._reprice()

    def _settings(self) -> pricing.PricingSettings:
        return pricing.PricingSettings(
            basis=pricing.Basis(self.basis.get()),
            minimum=self.minimum,
            rates=dict(self.rates),
        )

    def _reprice(self) -> None:
        """Run the rules on every loaded row and refresh the window."""
        if self.result:
            settings = self._settings()
            priced = pricing.price_rows(self.result.rows, settings)
            self.priced = options.rows_to_save(priced)
            self.totals = pricing.summarize(self.result, self.priced, settings)
            self.summary.set(preview.summary_text(self.result, self.totals))
        else:
            self.priced = ()
            self.totals = None
            self.summary.set(NO_FILES)
        self.save_button.configure(state=tk.NORMAL if self.result else tk.DISABLED)
        self._refresh_preview()

    def save(self) -> None:
        """Write every in-stock row, whatever the preview shows."""
        if not self.result:
            return
        self._commit_all_money()
        today = datetime.now().astimezone().date()
        try:
            path = pricing.save_repriced(
                self.result.files[0].path,
                self.result.columns,
                options.rows_to_save(self.priced),
                today,
            )
        except pricing.SaveError as error:
            messagebox.showerror("Could not save", str(error), parent=self.root)
            return
        self.status.set(f"Saved {len(self.priced):,} rows to {path}")

    def _sort_by(self, key: str) -> None:
        self.descending = self.sort_key == key and not self.descending
        self.sort_key = key
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        for column in preview.COLUMNS:
            arrow = ""
            if column.key == self.sort_key:
                arrow = " ▼" if self.descending else " ▲"
            self.table.heading(column.key, text=column.heading + arrow)
        self.table.delete(*self.table.get_children())
        if not self.result:
            return
        shown = options.visible_rows(
            self.priced,
            options.LineFilter(self.line.get()),
            changed_only=self.changed_only.get(),
        )
        by_id = {item.row.tcgplayer_id: item for item in shown}
        rows = preview.filter_rows([item.row for item in shown], self.search.get())
        items = [by_id[row.tcgplayer_id] for row in rows]
        if self.sort_key:
            items = preview.sort_priced(
                items,
                self.sort_key,
                descending=self.descending,
            )
        for item in items:
            row = item.row
            direction = options.change_direction(
                row.price(pricing.MARKETPLACE),
                item.price,
            )
            tags = ([direction.value] if direction else []) + (
                ["flagged"] if item.flags else []
            )
            self.table.insert(
                "",
                tk.END,
                iid=row.tcgplayer_id,
                values=preview.priced_values(item),
                tags=tags,
            )


def run() -> None:
    """Open the window and run it until it is closed."""
    _set_dpi_awareness()
    root = tk.Tk()
    can_drop = True
    try:
        from tkinterdnd2 import TkinterDnD  # noqa: PLC0415

        TkinterDnD.require(root)
    except (ImportError, RuntimeError, tk.TclError):
        can_drop = False
    App(root, can_drop=can_drop)
    root.mainloop()
