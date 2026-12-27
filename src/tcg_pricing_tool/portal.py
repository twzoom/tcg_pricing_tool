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
SIGN_IN_PATHS = ("/admin/account/logon", "/oauth/login")
CHANNELS = ("chrome", "msedge")

EXPORT = "Export From Live"
IMPORT = "Import To Staged"
CONTINUE = "Continue"
SAVE_UPDATES = "Save Updates"
VIEW_STAGED = "View Staged Inventory"

SHOW_HINT = 'Tick "Show browser" and try again to watch what happens.'
_POLL_MS = 200
_SETTLE_MS = 500
_BUTTONS = "button, input[type=button], input[type=submit], a.btn, [role=button]"
_DIALOGS = "[role=dialog], dialog, .modal"
_VIEWPORT: ViewportSize = {"width": 1600, "height": 1000}
_MAX_BUTTONS = 15
_MAX_TEXT = 600
_TROUBLE = r"(?:errors?|duplicates?|invalid|failed)\b"
_PROBLEM = re.compile(
    rf"\b[1-9][\d,]*\s+(?:[a-z]+\s+){{0,2}}{_TROUBLE}(?!\s*:)"
    rf"|\b{_TROUBLE}[\s:]*[1-9]",
    re.IGNORECASE,
)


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


def has_problems(summary: str) -> bool:
    """Whether an import summary counts at least one error or duplicate."""
    return bool(_PROBLEM.search(summary))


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


def _button(scope: Page | Locator, label: str) -> Locator:
    name = re.compile(re.escape(label), re.IGNORECASE)
    either = scope.get_by_role("button", name=name).or_(
        scope.get_by_role("link", name=name)
    )
    return either.filter(visible=True).first


def _dialog(page: Page) -> Locator | None:
    dialogs = page.locator(_DIALOGS).filter(visible=True)
    return dialogs.last if dialogs.count() else None


def _scope(page: Page) -> Page | Locator:
    """Return the open dialog, or the page when none is open."""
    return _dialog(page) or page


def _dialog_text(page: Page) -> str:
    dialog = _dialog(page)
    return dialog.inner_text().strip() if dialog else ""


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

    def _path(self, page: Page) -> str | None:
        """Return the path of a page on TCGplayer's store site, else `None`."""
        url, base = urlsplit(page.url), urlsplit(self.base_url)
        if (url.scheme, url.netloc) != (base.scheme, base.netloc):
            return None
        return url.path.lower()

    def _open(self, context: BrowserContext, label: str) -> bool:
        """Go to the pricing page; return whether the owner is signed in."""
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(self.base_url + PRICING_PATH, wait_until="domcontentloaded")
        wanted = _button(page, label)
        password = page.locator("input[type=password]").filter(visible=True).first
        try:
            wanted.or_(password).first.wait_for()
        except BrowserTimeout as error:
            raise _missing(page, label) from error
        return (self._path(page) or "").startswith(PRICING_PATH) and wanted.is_visible()

    def _sign_in(self, context: BrowserContext, report: Callable[[str], None]) -> None:
        """Wait while the owner signs in by hand in the visible window."""
        report("Sign in to TCGplayer in the browser window; it closes by itself.")
        try:
            page = context.pages[0] if context.pages else context.new_page()
            if (self._path(page) or "") not in SIGN_IN_PATHS:
                page.goto(self.base_url + PRICING_PATH, wait_until="domcontentloaded")
            deadline = time.monotonic() + self.timeouts.sign_in
            while time.monotonic() < deadline:
                path = self._path(page) or ""
                if path.startswith("/admin") and path not in SIGN_IN_PATHS:
                    self._cookies = context.cookies(self.base_url)
                    return
                page.wait_for_timeout(_POLL_MS)
        except BrowserError as error:
            msg = "The browser window was closed before the sign-in was done."
            raise PortalError(msg) from error
        msg = "Nobody signed in to TCGplayer in time. Try again when you are ready."
        raise PortalError(msg)

    def _press(self, page: Page, label: str) -> None:
        if not (self._path(page) or "").startswith("/admin"):
            msg = f"The browser left the Seller Portal before '{label}'. {SHOW_HINT}"
            raise PortalError(msg)
        try:
            _button(_scope(page), label).click()
        except BrowserTimeout as error:
            raise _missing(page, label) from error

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
        self._press(page, EXPORT)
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
        self._press(page, IMPORT)
        self._choose_file(page, path)
        self._press(page, CONTINUE)

        def checked() -> bool:
            self._refuse_problems(page)
            return _button(_scope(page), SAVE_UPDATES).is_visible()

        if not self._wait(page, checked, messages):
            text = _dialog_text(page)
            if text:
                msg = f"TCGplayer did not accept the file. It said:\n{text[:_MAX_TEXT]}"
                raise PortalError(msg)
            raise _missing(page, SAVE_UPDATES)
        page.wait_for_timeout(_SETTLE_MS)
        self._refuse_problems(page)
        summary = _dialog_text(page)[:_MAX_TEXT]
        self._press(page, SAVE_UPDATES)

        def done() -> bool:
            scope = _scope(page)
            return (
                not _button(scope, SAVE_UPDATES).is_visible()
                and _button(scope, VIEW_STAGED).is_visible()
            )

        if not self._wait(page, done, messages):
            msg = (
                "The file was sent, but TCGplayer did not confirm it. Check Staged "
                "Inventory before you try again."
            )
            raise PortalError(msg)
        return summary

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

    def _refuse_problems(self, page: Page) -> None:
        """Stop when the import summary counts errors or duplicates."""
        text = _dialog_text(page) or page.locator("body").inner_text()
        found = _PROBLEM.search(text)
        if found:
            said = _dialog_text(page) or found.group()
            msg = f"Nothing was staged: TCGplayer found problems. It said:\n{said[:_MAX_TEXT]}"
            raise PortalError(msg)


def _watch_messages(page: Page) -> list[str]:
    """Collect the text of the page's message boxes, and dismiss them."""
    messages: list[str] = []

    def closed(dialog: Dialog) -> None:
        messages.append(dialog.message)
        dialog.dismiss()

    page.on("dialog", closed)
    return messages
