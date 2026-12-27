"""A made-up Seller Portal on localhost, with only what the tool relies on."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Self
from urllib.parse import parse_qs

if TYPE_CHECKING:
    from types import TracebackType

PASSWORD = "made-up-Passw0rd"  # noqa: S105

LOGIN = """<form method="post" action="/oauth/login">
<input name="Email"><input name="Password" type="password"><button>Sign In</button>
</form>"""
# Put together in the page, so a cached page never holds the whole password.
AUTO = """<script>setTimeout(() => {
document.querySelector('[type=password]').value = ['made-up', 'Passw0rd'].join('-');
document.forms[0].submit(); }, 300);</script>"""

PRICING = """<button onclick="location='/admin/pricing/export'">Export From Live</button>
<button id="import">Import To Staged</button>
<button onclick="fetch('/live', {method: 'POST'})">Move to Live</button>
<div role="dialog" id="box" hidden>
  <div id="pick"><input type="file" id="file"><button id="next">Continue</button></div>
  <div id="check" hidden><p>SUMMARY</p><button id="save">Save Updates</button></div>
  <div id="end" hidden><button>Cancel &amp; View Staged Inventory</button>
  <button onclick="fetch('/live', {method: 'POST'})">Move to Live</button></div>
</div>
<script>
const get = id => document.getElementById(id);
const step = (from, to) => { get(from).hidden = true; get(to).hidden = false; };
get('import').onclick = () => { get('box').hidden = false; };
get('next').onclick = async () => {
  await fetch('/check', {method: 'POST', body: get('file').files[0]});
  step('pick', 'check');
};
get('save').onclick = async () => {
  await fetch('/staged', {method: 'POST'}); step('check', 'end');
};
</script>"""


@dataclass
class FakePortal:
    """The server's settings, and what the browser sent to it."""

    signed_in: bool = True
    signs_in: bool = False
    summary: str = "2 products will be updated. 0 errors, 0 duplicates."
    pricing: str = PRICING
    login: str | None = None
    export: bytes = b""
    export_name: str = "pricing.csv"
    checked: list[bytes] = field(default_factory=list)
    posts: list[str] = field(default_factory=list)
    passwords: list[str] = field(default_factory=list)
    url: str = ""

    def __enter__(self) -> Self:  # noqa: C901 - the whole server
        """Start serving."""
        portal = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                """Keep the test output quiet."""

            def _send(self, status: int, body: str | bytes, **headers: str) -> None:
                data = body.encode() if isinstance(body, str) else body
                self.send_response(status)
                headers.setdefault("Content_Type", "text/html; charset=utf-8")
                for name, value in headers.items():
                    self.send_header(name.replace("_", "-"), value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                signed_in = portal.signed_in or "seller=yes" in self.headers.get(
                    "Cookie", ""
                )
                if self.path.startswith("/oauth/login"):
                    if portal.login is None:
                        self._send(200, LOGIN + (AUTO if portal.signs_in else ""))
                    else:
                        auto = str(portal.signs_in).lower()
                        self._send(200, portal.login.replace("AUTO", auto))
                elif not signed_in:
                    self._send(302, "", Location="/oauth/login?returnUrl=/admin")
                elif self.path == "/admin/account/verify":
                    # A question after the sign-in: not the portal yet.
                    self._send(
                        200,
                        "<script>setTimeout(() => {"
                        " location = '/admin/pricing'; }, 600)</script>",
                    )
                elif self.path == "/admin/pricing/export":
                    name = f'attachment; filename="{portal.export_name}"'
                    self._send(
                        200,
                        portal.export,
                        Content_Type="text/csv",
                        Content_Disposition=name,
                    )
                else:
                    self._send(200, portal.pricing.replace("SUMMARY", portal.summary))

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                portal.posts.append(self.path)
                if self.path == "/oauth/login":
                    portal.passwords += parse_qs(body.decode())["Password"]
                    self._send(
                        302,
                        "",
                        Location="/admin/pricing",
                        Set_Cookie="seller=yes; Path=/; HttpOnly",
                    )
                    return
                if self.path == "/check":
                    portal.checked.append(body)
                self._send(200, "")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Stop serving."""
        self._server.shutdown()
        self._server.server_close()
