"""The web server behind the window: this PC only, and only with the secret of this start.

It is bound to 127.0.0.1 and every address begins with a random token, so nobody else finds
it. Other web pages in a browser of this PC cannot reach it either: the ``Host`` header has to
be ours (a foreign name that points to 127.0.0.1 is refused), requests from other origins are
refused, orders need a header that a foreign page may not send, and there is no CORS.
"""

import hmac
import json
import logging
import secrets
import socketserver
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cocbot.errors import InputError

log = logging.getLogger("cocbot.panel")

HOST = "127.0.0.1"
PAGE_DIR = Path(__file__).parent / "assets" / "app"
# The page sends it with everything it asks for; its value is the number of the window.
HEADER = "X-Cocbot-Window"
_FILES = {
    "": ("index.html", "text/html; charset=utf-8"),
    **{name: (name, "text/css; charset=utf-8") for name in ("app.css", "views.css")},
    **{
        name: (name, "text/javascript; charset=utf-8")
        for name in ("app.js", "chart.js", "dom.js", "overview.js", "stats.js", "war.js")
    },
    "icon.svg": ("icon.svg", "image/svg+xml"),
}
_POSTS = ("api/order", "api/bye", "api/show")
_MAX_BODY = 4096
_IDLE_S = 30.0
_SAFETY = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


@dataclass(frozen=True)
class Answers:
    """What the panel says to the page. Called from the threads of the server."""

    # The state for the window with this number, as JSON text.
    state: Callable[[int], str]
    # Carry the order out: None, or why not (a status of HTTP).
    order: Callable[[Mapping[str, object]], HTTPStatus | None]
    bye: Callable[[int], None]
    # Open one more window (the exe was started a second time).
    show: Callable[[], bool]


class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let another program take the port as well.
    allow_reuse_address = False
    # So many lines may wait on a busy PC; with the usual 5 Windows refuses the page.
    request_queue_size = 64

    def __init__(self, answers: Answers, *, port: int = 0, token: str = "") -> None:
        self.answers = answers
        self.token = token or secrets.token_urlsafe(24)
        try:
            self.files = {
                name: ((PAGE_DIR / file).read_bytes(), kind)
                for name, (file, kind) in _FILES.items()
            }
            super().__init__((HOST, port), _Handler)
        except OSError as exc:
            raise InputError(f"cannot start the server of the window: {exc}") from exc
        self.port: int = self.server_address[1]
        self.host = f"{HOST}:{self.port}"

    def server_bind(self) -> None:
        # Without the look-up of the computer's name that ``HTTPServer`` does.
        socketserver.TCPServer.server_bind(self)

    def handle_error(self, request: object, client_address: object) -> None:
        """A browser that hangs up in the middle is nothing to report on the console."""
        log.debug("event=window_request status=broken", exc_info=True)

    def url(self, window: int) -> str:
        return f"http://{self.host}/{self.token}/?w={window}"

    def start(self) -> None:
        threading.Thread(
            target=self.serve_forever, kwargs={"poll_interval": 0.2}, name="window", daemon=True
        ).start()

    def stop(self) -> None:
        self.shutdown()
        self.server_close()


class _Handler(BaseHTTPRequestHandler):
    server: AppServer
    protocol_version = "HTTP/1.1"
    server_version = sys_version = ""
    timeout = _IDLE_S

    def log_message(self, format: str, *args: object) -> None:
        """The address holds the token: it stays out of every log."""

    def version_string(self) -> str:
        return "cocbot"

    def do_GET(self) -> None:
        path = self._allowed()
        if path is None:
            return
        if path in self.server.files:
            body, kind = self.server.files[path]
            self._send(HTTPStatus.OK, body, kind)
        elif path == "api/state":
            window = self._window()
            if window is not None:
                self._json(self.server.answers.state(window))
        else:
            known = path in _POSTS
            self._refuse(HTTPStatus.METHOD_NOT_ALLOWED if known else HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        # First of all: Windows drops the answer when something is left unread.
        length = self.headers.get("Content-Length", "")
        self._length = int(length) if length.isascii() and length.isdigit() else None
        fits = self._length is not None and self._length <= _MAX_BODY
        self._data = self.rfile.read(self._length) if fits else b""
        path = self._allowed()
        if path is None:
            return
        if path not in _POSTS:
            known = path in self.server.files or path == "api/state"
            self._refuse(HTTPStatus.METHOD_NOT_ALLOWED if known else HTTPStatus.NOT_FOUND)
            return
        window = self._window()
        if window is None:
            return
        answers = self.server.answers
        if path == "api/bye":
            answers.bye(window)
            self._json("{}")
        elif path == "api/show":
            shown = answers.show()
            self._json("{}") if shown else self._refuse(HTTPStatus.SERVICE_UNAVAILABLE)
        else:
            order = self._body()
            if order is None:
                return
            problem = answers.order(order)
            if problem is None:
                self._json(answers.state(window))
            else:
                self._refuse(problem)

    def _allowed(self) -> str | None:
        """The path behind the token; None when the request was refused."""
        ours = f"http://{self.server.host}"
        if self.headers.get_all("Host") != [self.server.host]:
            return self._refuse(HTTPStatus.FORBIDDEN)
        if self.headers.get("Origin", ours) != ours:
            return self._refuse(HTTPStatus.FORBIDDEN)
        if self.headers.get("Sec-Fetch-Site", "none") not in ("none", "same-origin"):
            return self._refuse(HTTPStatus.FORBIDDEN)
        token, slash, path = self.path.partition("?")[0].removeprefix("/").partition("/")
        good = hmac.compare_digest(token.encode(), self.server.token.encode())
        if not (good and slash):
            return self._refuse(HTTPStatus.FORBIDDEN)
        return path

    def _window(self) -> int | None:
        value = self.headers.get(HEADER, "")
        if value.isascii() and value.isdigit() and len(value) < 10:
            return int(value)
        return self._refuse(HTTPStatus.FORBIDDEN)

    def _body(self) -> Mapping[str, object] | None:
        kind = self.headers.get("Content-Type", "").partition(";")[0].strip()
        if kind != "application/json" or self._length is None:
            return self._refuse(HTTPStatus.BAD_REQUEST)
        if self._length > _MAX_BODY:
            return self._refuse(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        try:
            data = json.loads(self._data)
        except (ValueError, RecursionError):
            data = None
        return data if isinstance(data, dict) else self._refuse(HTTPStatus.BAD_REQUEST)

    def _refuse(self, status: HTTPStatus) -> None:
        self._send(status, b"", "text/plain; charset=utf-8")

    def _json(self, text: str) -> None:
        self._send(HTTPStatus.OK, text.encode("utf-8"), "application/json; charset=utf-8")

    def _send(self, status: HTTPStatus, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for name, value in _SAFETY.items():
            self.send_header(name, value)
        # One request per line, so no open one keeps the port from the panel after an update.
        self.close_connection = True
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
