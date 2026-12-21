"""The window: files, options, preview, summary and save.

This module holds window code only; loading and the preview's logic live in
`pricing.py` and `preview.py`.
"""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import TYPE_CHECKING, Any

from tcg_pricing_tool import preview, pricing

if TYPE_CHECKING:
    from collections.abc import Sequence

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
        save = ttk.Button(frame, text="Save…", state=tk.DISABLED)
        save.grid(row=4, column=0, sticky="e", pady=(8, 0))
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
        ttk.Label(
            box,
            text="Nothing here yet: price basis, minimum price, shipping and "
            "product line arrive with the pricing issue.",
            foreground="gray40",
        ).pack(anchor=tk.W)

    def _build_preview(self, parent: ttk.Frame) -> None:
        box = ttk.LabelFrame(parent, text="Preview", padding=6)
        box.grid(row=2, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(1, weight=1)
        top = ttk.Frame(box)
        top.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        ttk.Label(top, text="Search:").pack(side=tk.LEFT)
        ttk.Entry(top, textvariable=self.search, width=40).pack(side=tk.LEFT, padx=6)
        self.table = ttk.Treeview(
            box,
            columns=[column.key for column in preview.COLUMNS],
            show="headings",
        )
        for column in preview.COLUMNS:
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
        self.summary.set(preview.summary_text(self.result) if self.result else NO_FILES)
        self._refresh_preview()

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
        rows = preview.filter_rows(self.result.rows, self.search.get())
        if self.sort_key:
            rows = preview.sort_rows(rows, self.sort_key, descending=self.descending)
        for row in rows:
            self.table.insert(
                "",
                tk.END,
                iid=row.tcgplayer_id,
                values=preview.row_values(row),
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
