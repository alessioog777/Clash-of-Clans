"""The web server behind the window: who gets an answer and who does not."""

import http.client
import json
from http import HTTPStatus
from importlib.resources import files

import pytest

from cocbot.app_server import HEADER, Answers, AppServer


class Page:
    def __init__(self) -> None:
        self.orders: list[object] = []
        self.byes: list[int] = []
        self.problem: HTTPStatus | None = None
        self.shows = True
        answers = Answers(
            lambda window: json.dumps({"window": window}),
            self._order,
            self.byes.append,
            lambda: self.shows,
        )
        self.server = AppServer(answers)
        self.server.start()

    def _order(self, order):
        self.orders.append(order)
        return self.problem

    def ask(self, method, path, body=None, *, token=None, **headers):
        """Header names with ``_``; None leaves one out."""
        headers = {name.replace("_", "-"): value for name, value in headers.items()}
        token = self.server.token if token is None else token
        given = {"Host": self.server.host, HEADER: "1"}
        if method == "POST":
            given["Content-Type"] = "application/json"
            given["Content-Length"] = str(len(body or b""))
        given |= headers
        line = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=10)
        try:
            line.putrequest(method, f"/{token}/{path}", skip_host=True, skip_accept_encoding=True)
            for name, value in given.items():
                if value is not None:
                    line.putheader(name, value)
            line.endheaders(body)
            answer = line.getresponse()
            return answer.status, answer.read(), answer.headers
        finally:
            line.close()


@pytest.fixture
def page():
    made = Page()
    yield made
    made.server.stop()


def test_the_page_and_its_parts_are_there_and_ask_nobody_else(page):
    names = {path.name for path in files("cocbot").joinpath("assets/app").iterdir()}
    assert {"index.html", "app.js", "app.css", "icon.svg"} < names
    for path in ("", "?w=3", *(names - {"index.html"})):
        status, body, headers = page.ask("GET", path, X_Cocbot_Window=None)
        assert status == 200 and body
        assert b"https://" not in body and b"//cdn" not in body
        assert "default-src 'none'" in headers["Content-Security-Policy"]
        assert headers["Cache-Control"] == "no-store"
        assert "Access-Control-Allow-Origin" not in headers


def test_it_listens_on_this_pc_only(page):
    assert page.server.server_address[0] == "127.0.0.1"
    assert len(page.server.token) >= 32
    assert page.server.url(2) == f"http://{page.server.host}/{page.server.token}/?w=2"


@pytest.mark.parametrize("token", ["", "x", "é", "a" * 32])
def test_without_the_secret_there_is_no_answer(page, token):
    token = token.replace("é", "%C3")
    for method, path in (("GET", ""), ("GET", "api/state"), ("POST", "api/order")):
        status, body, _ = page.ask(method, path, b"{}" if method == "POST" else None, token=token)
        assert (status, body) == (403, b"")
    assert page.orders == []


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "evil.example"},
        {"Host": "127.0.0.1"},
        {"Host": "localhost:80"},
        {"Host": None},
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Sec_Fetch_Site": "cross-site"},
        {"X_Cocbot_Window": None},
        {"X_Cocbot_Window": "-1"},
    ],
)
def test_other_pages_and_foreign_names_are_refused(page, headers):
    assert page.ask("POST", "api/order", b'{"do": "stop"}', **headers)[0] == 403
    assert page.ask("GET", "api/state", **headers)[0] == 403
    assert page.orders == []


def test_our_own_page_may_order(page):
    ours = f"http://{page.server.host}"
    status, body, _ = page.ask(
        "POST", "api/order", b'{"do": "stop"}', Origin=ours, Sec_Fetch_Site="same-origin"
    )
    assert (status, json.loads(body)) == (200, {"window": 1})
    assert page.orders == [{"do": "stop"}]
    page.problem = HTTPStatus.BAD_REQUEST
    assert page.ask("POST", "api/order", b"{}")[0] == 400


def test_actions_are_posts_and_nothing_else_is(page):
    for path in ("api/order", "api/bye", "api/show"):
        assert page.ask("GET", path)[0] == 405
    for path in ("", "api/state"):
        assert page.ask("POST", path, b"{}")[0] == 405
    for path in ("api/other", "../app_server.py", "app.py"):
        assert page.ask("GET", path)[0] == 404
        assert page.ask("POST", path, b"{}")[0] == 404
    for method in ("PUT", "DELETE", "OPTIONS"):
        status, _, headers = page.ask(method, "api/order")
        assert status == 501 and "Access-Control-Allow-Methods" not in headers
    assert page.orders == [] and page.byes == []


@pytest.mark.parametrize(
    ("body", "headers", "status"),
    [
        (b"[1]", {}, 400),
        (b"no json", {}, 400),
        (b"[" * 4000, {}, 400),
        (b"{}", {"Content_Type": "text/plain"}, 400),
        (b"", {"Content_Length": "-5"}, 400),
        (b"", {"Content_Length": "999999"}, 413),
    ],
)
def test_a_body_that_is_no_order(page, body, headers, status):
    assert page.ask("POST", "api/order", body, **headers)[0] == status
    assert page.orders == []


def test_goodbye_and_one_more_window(page):
    assert page.ask("POST", "api/bye", b"")[0] == 200
    assert page.byes == [1]
    assert page.ask("POST", "api/show", b"")[0] == 200
    page.shows = False
    assert page.ask("POST", "api/show", b"")[0] == 503


def test_the_address_can_be_used_again_after_an_update(page):
    page.ask("GET", "api/state")
    port, token = page.server.port, page.server.token
    page.server.stop()
    page.server = AppServer(page.server.answers, port=port, token=token)
    page.server.start()
    assert page.ask("GET", "api/state")[0] == 200
