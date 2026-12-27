"""Drive the owner's Chrome or Edge to TCGplayer's Seller Portal pricing page.

This module has no GUI imports; the window calls into it from a thread. It never
reads, fills or saves a password: the owner signs in by hand in a visible window,
and the browser keeps that sign-in in a profile folder of the tool's own. It
never presses Move to Live.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit

import platformdirs
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import TimeoutError as BrowserTimeout
from playwright.sync_api import sync_playwright

if TYPE_CHECKING:
    from collections.abc import Callable

    from playwright.sync_api import (
        BrowserContext,
        Dialog,
        Download,
        Locator,
        Page,
        Playwright,
        ViewportSize,
    )

APP_NAME = "tcg_pricing_tool"
BASE_URL = "https://store.tcgplayer.com"
PRICING_PATH = "/admin/pricing"
ACCOUNT_PATH = "/admin/account/"
CHANNELS = ("chrome", "msedge")

EXPORT = "Export From Live"
IMPORT = "Import To Staged"
CONTINUE = "Continue"
SAVE_UPDATES = "Save Updates"
VIEW_STAGED = "View Staged Inventory"

SHOW_HINT = 'Tick "Show browser" and try again to watch what happens.'
CHECK_STAGED = "Check Staged Inventory before you try again."
_POLL_MS = 200
# The import summary must read the same this many times in a row to count as final.
_STEADY_READS = 5
_SIGN_IN_SETTLE_S = 2
_CLICK_NOW_MS = 1000
_BUTTONS = "button, input[type=button], input[type=submit], a.btn, [role=button]"
_DIALOGS = "[role=dialog], dialog, .modal"
_VIEWPORT: ViewportSize = {"width": 1600, "height": 1000}
_MAX_BUTTONS = 15
_MAX_TEXT = 600
# Any of these in an import summary stops the upload...
_TROUBLE = re.compile(
    r"error|duplicate|invalid|fail|reject|skip|missing|unable|cannot|\bnot\b|n't\b"
    r"|ignore|unrecogni|unknown|conflict|issue|problem|warning|wrong|unmatched",
    re.IGNORECASE,
)
# ...unless the whole piece of text it stands in says there are none.
_WORD = r"(?:errors?|error\(s\)|duplicates?|invalid|failed|failures?|skipped|rejected)"
_THING = r"(?:rows?|products?|items?|skus?|ids?)"
_NAMED = rf"{_WORD}(?: {_THING})?(?: found)?"
_NONE = re.compile(
    rf"(?:0|no|zero) (?:{_THING} (?:with )?)?{_NAMED}(?: (?:or|and) {_NAMED})?"
    rf"|(?:{_THING} with )?{_NAMED} ?(?:[:=-] ?)?0"
    rf"|(?:{_THING} with )?{_NAMED} ?\( ?0 ?\)"
    rf"|(?:[\d,]+ )?(?:[a-z]+ ){{0,4}}(?:with no|without(?: any)?) {_NAMED}"
    rf"(?: (?:or|and) {_NAMED})?",
    re.IGNORECASE,
)
_LABEL = re.compile(_NAMED, re.IGNORECASE)
_PIECES = re.compile(r"[;,](?!\d)|[.!?](?=\s|$)")


class PortalError(Exception):
    """The work on TCGplayer stopped; the message is shown to the owner as-is."""


@dataclass(frozen=True)
class Timeouts:
    """How long to wait, in seconds."""

    page: float = 30
    work: float = 120
    sign_in: float = 600


def _ignore(_text: str) -> None:
    """Drop a progress line."""


class Job[T]:
    """Work on a thread of its own, for the window to look in on.

    Only the window's thread may touch the window, so the work leaves its
    progress and outcome here. Read `result` only once `finished` without `error`.
    """

    def __init__(self, work: Callable[[Callable[[str], None]], T]) -> None:
        """Start the work; it gets a function that reports its progress."""
        self.status = ""
        self.error: str | None = None
        self._result: T | None = None
        self._work = work
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    @property
    def finished(self) -> bool:
        """Whether the work ended, well or not."""
        return not self._thread.is_alive()

    @property
    def result(self) -> T:
        """What the work returned."""
        return cast("T", self._result)

    def _report(self, text: str) -> None:
        self.status = text

    def _run(self) -> None:
        try:
            self._result = self._work(self._report)
        except PortalError as error:
            self.error = str(error)
        except Exception as error:  # noqa: BLE001 - or the owner never hears of it
            self.error = f"Something unexpected went wrong: {error}"


def profile_folder() -> Path:
    """Return the folder of the tool's own browser profile, which holds the sign-in."""
    return Path(platformdirs.user_data_dir(APP_NAME)) / "browser-profile"


def downloads_folder() -> Path:
    """Return the owner's Downloads folder."""
    return Path(platformdirs.user_downloads_dir())


def _is_zero_label(lines: list[list[str]], at: int) -> bool:
    """Whether a label's own count, beside or below it, is 0 beyond doubt.

    A number above the label may be its count too, so that has to be 0 as well.
    """
    cells = lines[at]
    if len(cells) > 1:
        return [cell for cell in cells if not _LABEL.fullmatch(cell)] == ["0"]
    above = lines[at - 1] if at else [""]
    below = lines[at + 1] if at + 1 < len(lines) else [""]
    return below == ["0"] and (above == ["0"] or not re.search(r"\d", above[-1]))


def has_problems(summary: str) -> bool:
    """Whether an import summary may report errors or duplicates.

    TCGplayer's wording is not known, so any mention counts as a problem unless
    the whole piece of text it stands in is a known way to say there are none.
    """
    text = summary.replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    lines = [
        [" ".join(cell.split()) for cell in line.split("\t") if cell.strip()]
        for line in text.splitlines()
        if line.strip()
    ]
    return any(
        _TROUBLE.search(piece)
        and not _NONE.fullmatch(piece.strip())
        and not (_LABEL.fullmatch(piece.strip()) and _is_zero_label(lines, at))
        for at, cells in enumerate(lines)
        for cell in cells
        for piece in _PIECES.split(cell)
    )


def _reserve(folder: Path, name: str) -> Path:
    """Create an empty file under a name that is not taken, and return it."""
    folder.mkdir(parents=True, exist_ok=True)
    wanted = Path(name)
    counter = 1
    while True:
        suffix = f"_{counter}" if counter > 1 else ""
        path = folder / f"{wanted.stem}{suffix}{wanted.suffix}"
        try:
            path.touch(exist_ok=False)
        except FileExistsError:
            counter += 1
        else:
            return path


def _button(scope: Page | Locator, label: str, *, exact: bool = False) -> Locator:
    text = re.escape(label)
    name = re.compile(rf"^\s*{text}\s*$" if exact else text, re.IGNORECASE)
    either = scope.get_by_role("button", name=name).or_(
        scope.get_by_role("link", name=name)
    )
    return either.filter(visible=True).first


def _import_dialog(page: Page) -> Locator | None:
    """Return the import's own dialog, not a cookie notice or the like."""
    # Whole names, or "Continue Shopping" would make a notice the import's dialog.
    names = re.compile(
        rf"^\s*(?:{CONTINUE}|{SAVE_UPDATES}|.*{VIEW_STAGED})\s*$", re.IGNORECASE
    )
    step = (
        page.locator("input[type=file]")
        .or_(page.get_by_role("button", name=names))
        .or_(page.get_by_role("link", name=names))
    )
    dialogs = page.locator(_DIALOGS).filter(visible=True).filter(has=step)
    return dialogs.last if dialogs.count() else None


def _scope(page: Page) -> Page | Locator:
    """Return the import dialog, or the page when the import has none."""
    return _import_dialog(page) or page


def _dialog_texts(page: Page) -> list[str]:
    dialogs = page.locator(_DIALOGS).filter(visible=True)
    return [text.strip() for text in dialogs.all_inner_texts()]


def _import_text(page: Page, before: list[str]) -> str:
    """Return the import dialog's text, and that of any dialog new since `before`."""
    dialog = _import_dialog(page)
    if dialog is None:
        return page.locator("body").inner_text().strip()
    own = dialog.inner_text().strip()
    others = [text for text in _dialog_texts(page) if text not in (own, *before)]
    return "\n".join([own, *others])


def _buttons_seen(page: Page) -> str:
    labels: list[str] = page.locator(_BUTTONS).evaluate_all(
        "all => all.filter(e => e.offsetParent !== null)"
        ".map(e => (e.innerText || e.value || '').trim().slice(0, 40))"
    )
    named = list(dict.fromkeys(label for label in labels if label))
    return ", ".join(named[:_MAX_BUTTONS]) or "none"


def _missing(page: Page, label: str) -> PortalError:
    msg = (
        f"TCGplayer's page did not show '{label}'. "
        f"Buttons seen: {_buttons_seen(page)}. {SHOW_HINT}"
    )
    return PortalError(msg)


class Portal:
    """The Seller Portal pricing page, reached through a browser.

    Each call opens the browser and closes it again. Cookies are carried over in
    memory between calls, since a browser forgets some of them when it closes.
    """

    def __init__(
        self,
        profile: Path,
        *,
        base_url: str = BASE_URL,
        timeouts: Timeouts | None = None,
    ) -> None:
        """Use the browser profile in `profile`; nothing opens yet."""
        self.profile = profile
        self.base_url = base_url
        self.timeouts = timeouts or Timeouts()
        self._cookies: list = []

    def download_export(
        self,
        folder: Path,
        *,
        show: bool = False,
        report: Callable[[str], None] = _ignore,
    ) -> Path:
        """Download the live pricing export into `folder`; return the new file."""

        def work(page: Page) -> Path:
            report("Downloading the pricing export…")
            return self._download(page, folder)

        return self._run(work, EXPORT, show=show, report=report)

    def upload_import(
        self,
        path: Path,
        *,
        show: bool = False,
        report: Callable[[str], None] = _ignore,
    ) -> str:
        """Import `path` into Staged Inventory; return TCGplayer's summary text."""

        def work(page: Page) -> str:
            report(f"Uploading {path.name} to Staged Inventory…")
            return self._upload(page, path)

        return self._run(work, IMPORT, show=show, report=report)

    def _run[T](
        self,
        work: Callable[[Page], T],
        label: str,
        *,
        show: bool,
        report: Callable[[str], None],
    ) -> T:
        """Open the pricing page, signed in, and do the work on it."""
        report("Opening TCGplayer…")
        try:
            with sync_playwright() as playwright:
                context = self._launch(playwright, visible=show)
                try:
                    if not self._open(context, label):
                        if not show:
                            context.close()
                            context = self._launch(playwright, visible=True)
                        self._sign_in(context, report)
                        if not show:
                            context.close()
                            context = self._launch(playwright, visible=False)
                        if not self._open(context, label):
                            msg = f"TCGplayer asked for a sign-in again. {SHOW_HINT}"
                            raise PortalError(msg)
                    return work(context.pages[0])
                finally:
                    self._close(context)
        except BrowserError as error:
            msg = f"The browser stopped: {error.message.splitlines()[0]}"
            raise PortalError(msg) from error
        except OSError as error:
            msg = f"Could not use the browser or its files: {error}"
            raise PortalError(msg) from error

    def _launch(self, playwright: Playwright, *, visible: bool) -> BrowserContext:
        for channel in CHANNELS:
            try:
                context = playwright.chromium.launch_persistent_context(
                    self.profile / channel,
                    channel=channel,
                    headless=not visible,
                    chromium_sandbox=True,
                    accept_downloads=True,
                    no_viewport=True if visible else None,
                    viewport=None if visible else _VIEWPORT,
                )
            except BrowserError as error:
                if "is not found" in error.message:
                    continue
                raise
            context.set_default_timeout(self.timeouts.page * 1000)
            if self._cookies:
                context.add_cookies(self._cookies)
            return context
        msg = "Neither Chrome nor Edge was found on this computer. Install one of them."
        raise PortalError(msg)

    def _close(self, context: BrowserContext) -> None:
        """Remember the cookies and close; a browser already closed is fine."""
        try:
            self._cookies = context.cookies(self.base_url)
            context.close()
        except BrowserError:
            return

    def _path(self, page: Page) -> str:
        """Return the path of a page on TCGplayer's store site, else nothing."""
        url, base = urlsplit(page.url), urlsplit(self.base_url)
        if (url.scheme, url.netloc) != (base.scheme, base.netloc):
            return ""
        return url.path.lower()

    def _in_portal(self, page: Page) -> bool:
        """Whether the page is past the sign-in and its follow-up questions."""
        path = self._path(page)
        return path.startswith("/admin") and not path.startswith(ACCOUNT_PATH)

    def _open(self, context: BrowserContext, label: str) -> bool:
        """Go to the pricing page; return whether the owner is signed in."""
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(self.base_url + PRICING_PATH, wait_until="domcontentloaded")
        wanted = _button(page, label)
        password = page.locator("input[type=password]").filter(visible=True).first
        start = time.monotonic()
        outside_since: float | None = None
        while time.monotonic() < start + self.timeouts.page:
            if self._in_portal(page):
                outside_since = None
                if wanted.is_visible():
                    return True
            else:
                # A sign-in still valid may only pass through here.
                outside_since = outside_since or time.monotonic()
                waited = time.monotonic() - outside_since
                if password.is_visible() or waited > _SIGN_IN_SETTLE_S:
                    return False
            page.wait_for_timeout(_POLL_MS)
        if self._in_portal(page):
            raise _missing(page, label)
        return False

    def _sign_in(self, context: BrowserContext, report: Callable[[str], None]) -> None:
        """Wait while the owner signs in by hand in the visible window."""
        report("Sign in to TCGplayer in the browser window; it closes by itself.")
        try:
            page = context.pages[0] if context.pages else context.new_page()
            if page.url == "about:blank":
                page.goto(self.base_url + PRICING_PATH, wait_until="domcontentloaded")
            deadline = time.monotonic() + self.timeouts.sign_in
            while time.monotonic() < deadline:
                if self._in_portal(page):
                    self._cookies = context.cookies(self.base_url)
                    return
                page.wait_for_timeout(_POLL_MS)
        except BrowserError as error:
            msg = "The browser window was closed before the sign-in was done."
            raise PortalError(msg) from error
        msg = "Nobody signed in to TCGplayer in time. Try again when you are ready."
        raise PortalError(msg)

    def _press(self, page: Page, label: str, scope: Page | Locator) -> None:
        if not self._in_portal(page):
            msg = f"The browser left the Seller Portal before '{label}'. {SHOW_HINT}"
            raise PortalError(msg)
        button = _button(scope, label)
        try:
            button.wait_for()
        except BrowserTimeout as error:
            raise _missing(page, label) from error
        exact = _button(scope, label, exact=True)
        try:
            (exact if exact.count() else button).click()
        except BrowserTimeout as error:
            msg = f"'{label}' on TCGplayer's page could not be pressed. {SHOW_HINT}"
            raise PortalError(msg) from error

    def _wait(self, page: Page, ready: Callable[[], bool], messages: list[str]) -> bool:
        """Poll until `ready`, a message box from the page, or the time limit."""
        deadline = time.monotonic() + self.timeouts.work
        while time.monotonic() < deadline:
            if messages:
                msg = f"TCGplayer said: {messages[0][:_MAX_TEXT]}"
                raise PortalError(msg)
            if ready():
                return True
            page.wait_for_timeout(_POLL_MS)
        return False

    def _download(self, page: Page, folder: Path) -> Path:
        downloads: list[Download] = []
        messages = _watch_messages(page)
        page.on("download", downloads.append)
        page.context.on("page", lambda tab: tab.on("download", downloads.append))
        self._press(page, EXPORT, page)
        if not self._wait(page, lambda: bool(downloads), messages):
            msg = (
                f"TCGplayer sent no file after '{EXPORT}'. "
                f"Buttons seen: {_buttons_seen(page)}. {SHOW_HINT}"
            )
            raise PortalError(msg)
        download = downloads[0]
        name = Path(download.suggested_filename).name
        if Path(name).suffix.lower() != ".csv":
            msg = f"TCGplayer sent '{name}', which is not a CSV file."
            raise PortalError(msg)
        path = _reserve(folder, name)
        try:
            download.save_as(path)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return path

    def _upload(self, page: Page, path: Path) -> str:
        messages = _watch_messages(page)
        before = _dialog_texts(page)
        self._press(page, IMPORT, page)
        self._choose_file(page, path)
        self._press(page, CONTINUE, _scope(page))
        summary = self._final_summary(page, before, messages)
        if has_problems(summary):
            msg = (
                "Nothing was staged: TCGplayer seems to report problems. It said:\n"
                f"{summary[:_MAX_TEXT]}"
            )
            raise PortalError(msg)
        try:
            # At once or not at all: the summary may change while a click waits.
            _button(_scope(page), SAVE_UPDATES).click(timeout=_CLICK_NOW_MS)
        except BrowserError as error:
            msg = f"'{SAVE_UPDATES}' could not be pressed. {CHECK_STAGED}"
            raise PortalError(msg) from error
        self._confirm(page, messages)
        return summary[:_MAX_TEXT]

    def _final_summary(self, page: Page, before: list[str], messages: list[str]) -> str:
        """Wait until Save Updates can be pressed and the text stopped changing."""
        reads: list[str] = []

        def steady() -> bool:
            save = _button(_scope(page), SAVE_UPDATES)
            if not (save.is_visible() and save.is_enabled(timeout=_CLICK_NOW_MS)):
                reads.clear()
                return False
            reads.append(_import_text(page, before))
            last = reads[-_STEADY_READS:]
            return len(last) == _STEADY_READS and len(set(last)) == 1

        if self._wait(page, steady, messages):
            return reads[-1]
        if _import_dialog(page):
            text = _import_text(page, before)[:_MAX_TEXT]
            msg = f"TCGplayer did not accept the file. It said:\n{text}"
            raise PortalError(msg)
        raise _missing(page, SAVE_UPDATES)

    def _confirm(self, page: Page, messages: list[str]) -> None:
        """Wait for the end of the import; from here on the file may be staged."""

        def done() -> bool:
            scope = _scope(page)
            return (
                not _button(scope, SAVE_UPDATES).is_visible()
                and _button(scope, VIEW_STAGED).is_visible()
            )

        try:
            if self._wait(page, done, messages):
                return
            reason = "TCGplayer did not confirm the import."
        except PortalError as error:
            reason = str(error)
        except BrowserError as error:
            reason = f"The browser stopped: {error.message.splitlines()[0]}"
        msg = f"The file was sent. {reason} {CHECK_STAGED}"
        raise PortalError(msg)

    def _choose_file(self, page: Page, path: Path) -> None:
        inputs = page.locator("input[type=file]")
        try:
            inputs.first.wait_for(state="attached")
        except BrowserTimeout as error:
            raise _missing(page, "Choose File") from error
        found = inputs.filter(visible=True)
        if not found.count():
            found = inputs
        if found.count() != 1:
            msg = f"TCGplayer's page has more than one place for a file. {SHOW_HINT}"
            raise PortalError(msg)
        found.set_input_files(path)


def _watch_messages(page: Page) -> list[str]:
    """Collect the text of the page's message boxes, and dismiss them."""
    messages: list[str] = []

    def closed(dialog: Dialog) -> None:
        messages.append(dialog.message)
        dialog.dismiss()

    page.on("dialog", closed)
    return messages
