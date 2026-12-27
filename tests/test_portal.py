"""Tests of the browser work against a made-up portal; no window is opened."""

from __future__ import annotations

import ast
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright

from tcg_pricing_tool import portal
from tests.fake_portal import PASSWORD, PRICING, FakePortal

if TYPE_CHECKING:
    from collections.abc import Callable

    from playwright.sync_api import BrowserContext, Playwright

# Only reached when something fails, so they are generous: many browsers may run at once.
QUICK = portal.Timeouts(page=30, work=30, sign_in=30)
SHORT = portal.Timeouts(page=8, work=6, sign_in=2)
EXPORT = b'"TCGplayer Id","TCG Marketplace Price"\r\n"1","0.2500"\r\n'


class HiddenPortal(portal.Portal):
    """The real thing, but a visible window is only noted, never opened."""

    launches: list[bool]
    fake: FakePortal
    owner_signs_in = True
    close_window = False

    def _launch(self, playwright: Playwright, *, visible: bool) -> BrowserContext:
        self.launches.append(visible)
        # The made-up owner only ever signs in while the window is open.
        self.fake.signs_in = visible and self.owner_signs_in
        context = super()._launch(playwright, visible=False)
        if visible and self.close_window:
            context.close()
        return context


@pytest.fixture(scope="session")
def browser() -> None:
    """Skip when the computer has neither Chrome nor Edge."""
    with sync_playwright() as playwright:
        for channel in portal.CHANNELS:
            try:
                playwright.chromium.launch(channel=channel).close()
            except BrowserError as error:
                if "is not found" not in error.message:
                    raise
            else:
                return
    pytest.skip("neither Chrome nor Edge is installed")


def _tool(
    fake: FakePortal, tmp_path: Path, timeouts: portal.Timeouts = QUICK
) -> HiddenPortal:
    tool = HiddenPortal(tmp_path / "profile", base_url=fake.url, timeouts=timeouts)
    tool.launches = []
    tool.fake = fake
    return tool


def _repriced(tmp_path: Path) -> Path:
    path = tmp_path / "pricing_repriced.csv"
    path.write_bytes(EXPORT)
    return path


@pytest.mark.usefixtures("browser")
def test_download_saves_export_without_overwriting(tmp_path: Path) -> None:
    folder = tmp_path / "downloads"
    folder.mkdir()
    (folder / "pricing.csv").write_text("mine")
    with FakePortal(export=EXPORT) as fake:
        tool = _tool(fake, tmp_path)
        path = tool.download_export(folder)
    assert path == folder / "pricing_2.csv"
    assert path.read_bytes() == EXPORT
    assert (folder / "pricing.csv").read_text() == "mine"
    assert tool.launches == [False]


@pytest.mark.usefixtures("browser")
def test_download_refuses_other_file_types(tmp_path: Path) -> None:
    with (
        FakePortal(export=b"x", export_name="setup.exe") as fake,
        pytest.raises(portal.PortalError, match="not a CSV"),
    ):
        _tool(fake, tmp_path).download_export(tmp_path / "downloads")
    assert not (tmp_path / "downloads").exists()


@pytest.mark.usefixtures("browser")
def test_upload_stages_the_file_and_never_moves_to_live(tmp_path: Path) -> None:
    with FakePortal() as fake:
        summary = _tool(fake, tmp_path).upload_import(_repriced(tmp_path))
    assert fake.checked == [EXPORT]
    assert fake.posts == ["/check", "/staged"]
    assert "2 products will be updated" in summary


@pytest.mark.usefixtures("browser")
def test_upload_stops_on_problems(tmp_path: Path) -> None:
    with (
        FakePortal(summary="551 products will be updated. 1 error.") as fake,
        pytest.raises(portal.PortalError, match=r"Nothing was staged[\s\S]*1 error"),
    ):
        _tool(fake, tmp_path).upload_import(_repriced(tmp_path))
    assert fake.posts == ["/check"]


@pytest.mark.usefixtures("browser")
def test_upload_waits_for_a_late_summary(tmp_path: Path) -> None:
    page = PRICING.replace("SUMMARY", "Checking your file").replace(
        "step('pick', 'check');",
        """step('pick', 'check'); get('save').disabled = true;
        setTimeout(() => { get('save').disabled = false;
          document.querySelector('#check p').innerText = '3 errors, 2 duplicates.';
        }, 1500);""",
    )
    with (
        FakePortal(pricing=page) as fake,
        pytest.raises(portal.PortalError, match=r"Nothing was staged[\s\S]*3 errors"),
    ):
        _tool(fake, tmp_path).upload_import(_repriced(tmp_path))
    assert fake.posts == ["/check"]


@pytest.mark.usefixtures("browser")
def test_other_dialogs_and_longer_names_do_not_matter(tmp_path: Path) -> None:
    notice = '<div role="dialog">Cookies. <button>Continue Shopping</button></div>'
    page = f'<div role="dialog">Errors: 3</div>{PRICING}{notice}'
    with FakePortal(pricing=page, export=EXPORT) as fake:
        tool = _tool(fake, tmp_path)
        tool.download_export(tmp_path / "downloads")
        tool.upload_import(_repriced(tmp_path))
    assert fake.posts == ["/check", "/staged"]


@pytest.mark.usefixtures("browser")
def test_errors_in_a_second_dialog_stop_the_upload(tmp_path: Path) -> None:
    page = PRICING.replace(
        "step('pick', 'check');",
        """step('pick', 'check'); document.body.insertAdjacentHTML('beforeend',
        '<div role="dialog">3 errors were found</div>');""",
    )
    with (
        FakePortal(pricing=page) as fake,
        pytest.raises(portal.PortalError, match=r"Nothing was staged[\s\S]*3 errors"),
    ):
        _tool(fake, tmp_path).upload_import(_repriced(tmp_path))
    assert fake.posts == ["/check"]


@pytest.mark.usefixtures("browser")
def test_message_after_save_updates_says_to_check(tmp_path: Path) -> None:
    page = PRICING.replace("step('check', 'end')", "alert('Your file was imported')")
    with (
        FakePortal(pricing=page) as fake,
        pytest.raises(portal.PortalError, match=r"was imported.*Check Staged Inv"),
    ):
        _tool(fake, tmp_path).upload_import(_repriced(tmp_path))
    assert fake.posts == ["/check", "/staged"]


@pytest.mark.usefixtures("browser")
def test_sign_in_page_without_password_field(tmp_path: Path) -> None:
    login = """<button>Next</button><script>setTimeout(() => {
    if (AUTO) fetch('/oauth/login', {method: 'POST', body: 'Password=x'})
      .then(() => { location = '/admin/account/verify'; }); }, 300);</script>"""
    with FakePortal(signed_in=False, export=EXPORT, login=login) as fake:
        tool = _tool(fake, tmp_path)
        tool.download_export(tmp_path / "downloads")
        assert tool.launches == [False, True, False]


@pytest.mark.usefixtures("browser")
def test_upload_shows_message_box_text(tmp_path: Path) -> None:
    page = PRICING.replace("step('pick', 'check')", "alert('Wrong headers')")
    with (
        FakePortal(pricing=page) as fake,
        pytest.raises(portal.PortalError, match="Wrong headers"),
    ):
        _tool(fake, tmp_path).upload_import(_repriced(tmp_path))
    assert fake.posts == ["/check"]


@pytest.mark.usefixtures("browser")
def test_upload_without_confirmation_says_so(tmp_path: Path) -> None:
    page = PRICING.replace("step('check', 'end')", "0")
    with (
        FakePortal(pricing=page) as fake,
        pytest.raises(portal.PortalError, match="did not confirm"),
    ):
        _tool(fake, tmp_path, SHORT).upload_import(_repriced(tmp_path))


@pytest.mark.usefixtures("browser")
def test_sign_in_window_then_hidden_work(tmp_path: Path) -> None:
    lines: list[str] = []
    with FakePortal(signed_in=False, export=EXPORT) as fake:
        tool = _tool(fake, tmp_path)
        tool.download_export(tmp_path / "downloads", report=lines.append)
        assert tool.launches == [False, True, False]
        # The made-up cookie ends with the browser: the tool carries it over.
        tool.upload_import(_repriced(tmp_path))
    assert tool.launches == [False, True, False, False]
    assert any("Sign in" in line for line in lines)
    assert fake.passwords == [PASSWORD]
    needles = (PASSWORD.encode(), PASSWORD.encode("utf-16-le"))
    for path in (tmp_path / "profile").rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert not any(needle in data for needle in needles), path


@pytest.mark.usefixtures("browser")
def test_sign_in_shown_browser_keeps_one_window(tmp_path: Path) -> None:
    with FakePortal(signed_in=False, export=EXPORT) as fake:
        tool = _tool(fake, tmp_path)
        tool.download_export(tmp_path / "downloads", show=True)
    assert tool.launches == [True]


@pytest.mark.usefixtures("browser")
def test_sign_in_window_closed(tmp_path: Path) -> None:
    with FakePortal(signed_in=False) as fake:
        tool = _tool(fake, tmp_path)
        tool.close_window = True
        with pytest.raises(portal.PortalError, match="closed before the sign-in"):
            tool.download_export(tmp_path)


@pytest.mark.usefixtures("browser")
def test_sign_in_times_out(tmp_path: Path) -> None:
    with FakePortal(signed_in=False) as fake:
        tool = _tool(fake, tmp_path, SHORT)
        tool.owner_signs_in = False
        with pytest.raises(portal.PortalError, match="Nobody signed in"):
            tool.download_export(tmp_path)


@pytest.mark.usefixtures("browser")
def test_missing_button_names_what_was_seen(tmp_path: Path) -> None:
    page = "<button>Export Everything</button>"
    with (
        FakePortal(pricing=page) as fake,
        pytest.raises(portal.PortalError, match=r"Export From Live.*Export Everything"),
    ):
        _tool(fake, tmp_path, SHORT).download_export(tmp_path)


def test_no_browser_installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(portal, "CHANNELS", ())
    with pytest.raises(portal.PortalError, match="Neither Chrome nor Edge"):
        portal.Portal(tmp_path / "profile").download_export(tmp_path)


def _finish[T](job: portal.Job[T]) -> portal.Job[T]:
    deadline = time.monotonic() + 5
    while not job.finished and time.monotonic() < deadline:
        time.sleep(0.01)
    assert job.finished
    return job


def test_job_gives_result_and_progress() -> None:
    def work(report: Callable[[str], None]) -> int:
        report("halfway")
        return 7

    job = _finish(portal.Job(work))
    assert (job.result, job.error, job.status) == (7, None, "halfway")


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (portal.PortalError("No luck"), "No luck"),
        (ValueError("odd"), "Something unexpected went wrong: odd"),
    ],
)
def test_job_keeps_the_error(error: Exception, expected: str) -> None:
    def work(_report: Callable[[str], None]) -> None:
        raise error

    assert _finish(portal.Job(work)).error == expected


@pytest.mark.parametrize(
    ("summary", "expected"),
    [
        ("552 products updated. 0 errors. 0 duplicates.", False),
        ("Errors: 0\nDuplicates: 0\nTotal: 552", False),
        ("Rows with errors: 0", False),
        ("Ready to save 552 products", False),
        ("1 error", True),
        ("Errors: 12", True),
        ("Duplicates\n3", True),
        ("1,204 rows with errors", True),
        ("2 invalid prices", True),
        ("552 updated without errors", False),
        ("No errors or duplicates found", False),
        ("0 errors 12 products updated", True),
        ("0 rows with errors", False),
        ("Total 552\nErrors 0\nDuplicates 0", False),
        ("Errors (3)", True),
        ("Duplicate SKUs: 3", True),
        ("Error rows: 3", True),
        ("Rows with errors - 3", True),
        ("Errors = 3", True),
        ("3 products could not be updated", True),
        ("Errors\tTotal\n3\t552", True),
        ("Errors 0 Duplicates 3", True),
        ("3 errors 0 rows left", True),
        ("0 errors and duplicates: 3", True),
        ("10 errors", True),
        ("Errors: 0.5%", True),
        ("Error(s): 0\nDuplicate SKUs (0)\nFailed - 0", False),
        ("0 errors and duplicate SKUs", False),
        ("Errors\t0\nDuplicates\t0\nTotal\t552", False),
        ("Errors\n0\nDuplicates\n0", False),
        # A zero that belongs to something else clears nothing.
        ("New\tUpdated\tErrors\n0\t552\t3", True),
        ("Updated\tErrors\n0\t3", True),
        ("552\nUpdated\n3\nErrors\n0\nDuplicates", True),
        ("New 0\tErrors 3", True),
        ("New 0 Errors 3", True),
        ("New: 0 Errors - 3", True),
        ("New: 0 Duplicate SKUs: 3", True),
        ("New: 0 Error rows: 3", True),
        ("3 errors (0 critical)", True),
        ("3 errors: 0 rows imported", True),
        ("5 duplicates found: 0 imported", True),
        ("Error: 0 products updated", True),
        ("3 rows had the following errors\n0 new listings", True),
        ("0 errors, skipped 3 rows", True),
        ("0 errors, failed to update 3 rows", True),
        ("0 errors, duplicates 3", True),
        ("0 errors, duplicates found: 3", True),
        ("0 errors and duplicate SKUs: 3", True),
        ("3 duplicated rows", True),
        ("3 products couldn\N{RIGHT SINGLE QUOTATION MARK}t be updated", True),
        ("3 rows can\N{RIGHT SINGLE QUOTATION MARK}t be read", True),
        ("3 rows will not be updated", True),
        ("3 rows were ignored", True),
        ("3 unrecognized Ids", True),
        ("3 conflicts", True),
        ("3 warnings", True),
        # No count can be tied to the word, so it stops.
        ("Updated Errors Duplicates\n552 0 0", True),
    ],
)
def test_has_problems(summary: str, expected: bool) -> None:  # noqa: FBT001
    assert portal.has_problems(summary) is expected


def test_portal_never_types_or_presses_move_to_live() -> None:
    tree = ast.parse(Path(portal.__file__).read_text(encoding="utf-8"))
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert not called & {"fill", "type", "press_sequentially", "input_value"}
    labels = {portal.EXPORT, portal.IMPORT, portal.CONTINUE, portal.SAVE_UPDATES}
    assert not any("live" in label.lower() for label in labels - {portal.EXPORT})
