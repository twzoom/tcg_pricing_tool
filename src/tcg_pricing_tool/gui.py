"""The window: files, options, preview, summary and save.

This module holds window code only; loading and the preview's logic live in
`pricing.py` and `preview.py`, and the browser work in `portal.py`.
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

from tcg_pricing_tool import options, portal, preview, pricing, settings

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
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
POLL_MS = 100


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

    def __init__(
        self,
        root: tk.Tk,
        *,
        can_drop: bool,
        settings_path: Path | None = None,
        loaded: settings.Loaded | None = None,
    ) -> None:
        """Build the window; `can_drop` is whether drag and drop loaded.

        `loaded` holds the saved settings read from `settings_path`; without
        them the window starts from the defaults and saves nothing.
        """
        self.root = root
        self.settings_path = settings_path
        loaded = loaded or settings.Loaded(settings.Settings(), None, writable=False)
        self.writable = loaded.writable and settings_path is not None
        self.editor: ttk.Combobox | None = None
        self.exports: list[pricing.Export] = []
        self.result: pricing.LoadResult | None = None
        self.sort_key: str | None = None
        self.descending = False
        self.last_folder: str | None = None
        self.portal = portal.Portal(portal.profile_folder())
        self.busy = False
        self.show_browser = tk.BooleanVar(value=False)
        self.search = tk.StringVar()
        self.summary = tk.StringVar(value=NO_FILES)
        self.status = tk.StringVar()
        self.priced: tuple[pricing.Priced, ...] = ()
        self.totals: pricing.Summary | None = None
        saved = loaded.settings
        self.saved_sizes: dict[str, pricing.Size] = dict(saved.sizes)
        self.basis = tk.StringVar(value=saved.pricing.basis.value)
        self.line = tk.StringVar(value=options.LineFilter.ALL.value)
        self.changed_only = tk.BooleanVar(value=False)
        self.minimum = saved.pricing.minimum
        self.rates = dict(saved.pricing.rates)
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
        self._build_bottom(frame)
        if can_drop:
            self._register_drop(root)
        self.search.trace_add("write", lambda *_: self._refresh_preview())
        self._announce(loaded)

    def _build_bottom(self, parent: ttk.Frame) -> None:
        bottom = ttk.Frame(parent)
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
        self.upload_button = ttk.Button(
            bottom,
            text="Save and upload",
            command=self.upload,
            state=tk.DISABLED,
        )
        self.upload_button.grid(row=0, column=2, sticky="e", padx=(6, 0))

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
        self.download_button = ttk.Button(
            buttons,
            text="Download",
            command=self.download,
        )
        self.download_button.pack(side=tk.LEFT, padx=(16, 6))
        ttk.Checkbutton(
            buttons,
            text="Show browser",
            variable=self.show_browser,
        ).pack(side=tk.LEFT)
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
                command=self._options_changed,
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
            self._options_changed()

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
            yscrollcommand=lambda *args: self._scrolled(vertical, *args),
            xscrollcommand=lambda *args: self._scrolled(horizontal, *args),
        )
        self.table.bind("<Button-1>", self._on_table_click, add="+")
        self.table.grid(row=1, column=0, sticky="nsew")
        vertical.grid(row=1, column=1, sticky="ns")
        horizontal.grid(row=2, column=0, sticky="ew")

    def _announce(self, loaded: settings.Loaded) -> None:
        """Say once what loading the settings did: a status line or a warning box."""
        message = loaded.message
        if not message:
            return
        if loaded.writable:
            self.status.set(message)
        else:
            self.root.after_idle(
                lambda: messagebox.showwarning(
                    "Settings not loaded", message, parent=self.root
                )
            )

    def _scrolled(
        self, bar: ttk.Scrollbar, first: float | str, last: float | str
    ) -> None:
        """Move a scrollbar and close the size editor, which would be misplaced."""
        bar.set(first, last)
        self._close_editor()

    def _close_editor(self) -> None:
        if self.editor is not None:
            editor, self.editor = self.editor, None
            editor.destroy()

    def _on_table_click(self, event: tk.Event) -> str | None:
        self._close_editor()
        if (
            self.table.identify_region(event.x, event.y) != "cell"
            or self.table.identify_column(event.x) != self._size_column()
        ):
            return None
        iid = self.table.identify_row(event.y)
        box = self.table.bbox(iid, "size") if iid else None
        if not box:
            return None
        x, y, width, height = box
        current = next(
            (item.size for item in self.priced if item.row.tcgplayer_id == iid),
            pricing.Size.SMALL,
        )
        editor = ttk.Combobox(
            self.table,
            values=[size.value for size in pricing.Size],
            state="readonly",
        )
        editor.set(current.value)
        editor.place(x=x, y=y, width=width, height=height)
        editor.focus_set()
        editor.bind("<<ComboboxSelected>>", lambda _: self._size_chosen(iid, editor))
        editor.bind("<Escape>", lambda _: self._close_editor())
        editor.bind("<FocusOut>", lambda _: editor.after_idle(self._focus_left, editor))
        self.editor = editor
        self.table.selection_set(iid)
        editor.after_idle(lambda: editor.event_generate("<Button-1>"))
        return "break"

    def _focus_left(self, editor: ttk.Combobox) -> None:
        """Close the editor when focus went anywhere but its own drop-down list."""
        if self.editor is not editor:
            return
        focus = str(self.root.tk.call("focus"))
        if not focus.startswith(str(editor)):
            self._close_editor()

    def _size_column(self) -> str:
        keys = [column.key for column in (*preview.COLUMNS, *preview.PRICED_COLUMNS)]
        return f"#{keys.index('size') + 1}"

    def _size_chosen(self, iid: str, editor: ttk.Combobox) -> None:
        size = pricing.Size(editor.get())
        self._close_editor()
        self.saved_sizes[iid] = size
        self._options_changed(select=iid)

    def _save_settings(self) -> None:
        """Write the settings file; a failure is reported, never raised."""
        if not self.writable or self.settings_path is None:
            return
        try:
            settings.save_settings(
                self.settings_path,
                settings.Settings(self._pricing_settings(), dict(self.saved_sizes)),
            )
        except settings.SettingsError as error:
            self.status.set(str(error))

    def _options_changed(self, *, select: str | None = None) -> None:
        """Save the settings, then run the rules again."""
        self._save_settings()
        self._reprice(select=select)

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

    def _pricing_settings(self) -> pricing.PricingSettings:
        return pricing.PricingSettings(
            basis=pricing.Basis(self.basis.get()),
            minimum=self.minimum,
            rates=dict(self.rates),
        )

    def _reprice(self, *, select: str | None = None) -> None:
        """Run the rules on every loaded row and refresh the window."""
        if self.result:
            pricing_settings = self._pricing_settings()
            sizes = pricing.row_sizes(self.result.rows, self.saved_sizes)
            priced = pricing.price_rows(self.result.rows, pricing_settings, sizes)
            self.priced = options.rows_to_save(priced)
            self.totals = pricing.summarize(self.result, self.priced, pricing_settings)
            self.summary.set(preview.summary_text(self.result, self.totals))
        else:
            self.priced = ()
            self.totals = None
            self.summary.set(NO_FILES)
        self._refresh_buttons()
        self._refresh_preview(select=select)

    def _refresh_buttons(self) -> None:
        """Enable what can be pressed now; one browser job runs at a time."""
        ready = bool(self.priced) and not self.busy
        self.save_button.configure(state=tk.NORMAL if self.result else tk.DISABLED)
        self.upload_button.configure(state=tk.NORMAL if ready else tk.DISABLED)
        self.download_button.configure(state=tk.DISABLED if self.busy else tk.NORMAL)

    def _in_background[T](
        self,
        title: str,
        work: Callable[[Callable[[str], None]], T],
        done: Callable[[T], None],
        *,
        note: str = "",
    ) -> None:
        """Run browser work on a thread, then `done` with its result here.

        `note` follows the message when the work fails.
        """
        if self.busy:
            return
        self.busy = True
        self._refresh_buttons()
        job = portal.Job(work)
        shown = ""

        def poll() -> None:
            # Only a new step takes the status line: Save writes there meanwhile.
            nonlocal shown
            finished, step = job.finished, job.status
            if step != shown:
                shown = step
                self.status.set(step)
            if not finished:
                self.root.after(POLL_MS, poll)
                return
            self.busy = False
            if self.status.get() == shown:
                self.status.set("")
            self._refresh_buttons()
            if job.error is not None:
                messagebox.showerror(title, job.error + note, parent=self.root)
            else:
                done(job.result)

        poll()

    def download(self) -> None:
        """Fetch the current export from TCGplayer and load it."""
        show = self.show_browser.get()
        self._in_background(
            "Could not download the export",
            lambda report: self.portal.download_export(
                portal.downloads_folder(), show=show, report=report
            ),
            self._downloaded,
        )

    def _downloaded(self, path: Path) -> None:
        """Replace the loaded files, whose older prices would win a merge."""
        exports, errors = pricing.add_exports([], [path])
        if errors:
            messagebox.showerror(
                "Could not load the download",
                f"{errors[0]}\n\nThe file is {path}.",
                parent=self.root,
            )
            return
        self.exports = exports
        self._reload()
        self.status.set(f"Downloaded {path}")

    def upload(self) -> None:
        """Save the repriced file and send it to Staged Inventory."""
        path = self.save()
        if path is None:
            return
        count = len(self.priced)
        show = self.show_browser.get()
        self._in_background(
            "Could not upload the file",
            lambda report: self.portal.upload_import(path, show=show, report=report),
            lambda summary: self._uploaded(count, summary),
            note=f"\n\nThe repriced file is saved as {path}.",
        )

    def _uploaded(self, count: int, summary: str) -> None:
        self.status.set(f"Sent {count:,} rows to Staged Inventory")
        message = (
            f"Sent {count:,} rows to Staged Inventory. Nothing is live yet: check "
            "them on TCGplayer, then press Move to Live there."
        )
        if summary:
            message += f"\n\nTCGplayer's summary:\n{summary}"
        messagebox.showinfo("Uploaded", message, parent=self.root)

    def save(self) -> Path | None:
        """Write every in-stock row, whatever the preview shows; return the file."""
        if not self.result:
            return None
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
            return None
        self.status.set(f"Saved {len(self.priced):,} rows to {path}")
        return path

    def _sort_by(self, key: str) -> None:
        self.descending = self.sort_key == key and not self.descending
        self.sort_key = key
        self._refresh_preview()

    def _refresh_preview(self, *, select: str | None = None) -> None:
        self._close_editor()
        top = self.table.yview()[0]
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
        self.table.yview_moveto(top)
        if select is not None and self.table.exists(select):
            self.table.selection_set(select)
            self.table.see(select)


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
    path = settings.settings_path()
    App(
        root,
        can_drop=can_drop,
        settings_path=path,
        loaded=settings.load_settings(path),
    )
    root.mainloop()
