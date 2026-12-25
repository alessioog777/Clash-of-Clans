"""``cocbot panel``: the control panel in a window of its own.

The panel (``panel.Panel``) runs in the main thread, as in the terminal. The threads of the web
server (``app_server``) hand the clicks over to it and give the page the last state. The
process ends soon after the window is closed; a bot goes on by itself.

One panel per project folder: a second start only asks the first one for a window. After an
update (exit code ``EXIT_UPDATE``, the launcher starts us again) the same address is used once
more, so the window that is still open comes back by itself.
"""

import argparse
import json
import logging
import os
import queue
import secrets
import sys
import threading
import time
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from http import HTTPStatus
from http.client import HTTPException
from pathlib import Path

from cocbot import win32_place
from cocbot.app_about import About
from cocbot.app_browser import Browser
from cocbot.app_history import FILE as HISTORY_FILE
from cocbot.app_history import AppStatus
from cocbot.app_orders import BadOrder, carry_out
from cocbot.app_presence import Presence
from cocbot.app_server import HEADER, HOST, Answers, AppServer
from cocbot.app_state import snapshot
from cocbot.app_stats import DAYS
from cocbot.app_view import FILE as VIEW_FILE
from cocbot.app_view import ViewChoices
from cocbot.config import Config
from cocbot.control_files import write_json
from cocbot.errors import BotError, InputBusyError, InputError
from cocbot.events import error_text, format_event
from cocbot.lock import InputLock
from cocbot.panel import REFRESH_S, Panel, build_panel, resume
from cocbot.panel_run import HARD_STOP_S
from cocbot.panel_view import Line
from cocbot.proc import Runner
from cocbot.updates import EXIT_UPDATE

log = logging.getLogger("cocbot.panel")

# Below the logs: the lock and the address of the open window, the profile of the browser.
FOLDER = "window"
ADDRESS_FILE = "address.json"
# An order may ask Windows about the process of the bot first (``Runs.hard_stop``).
ORDER_S = 40.0
# No page after so long: another browser is tried. Sooner when the first one has ended; a
# busy PC needs a minute for the first start of one.
OPEN_S, OPEN_DEAD_S = 120.0, 10.0
# After an update the window looks for us every second; Windows takes 2 s to refuse a look.
RECONNECT_S = 8.0
# Its browser still runs: a covered window looks only once a minute. It is not to be covered
# by a new one that nobody asked for.
RECONNECT_HIDDEN_S = 90.0
RECONNECT_MAX_S = 1800.0
# Long enough for every page to hear of the update before the server is gone.
FAREWELL_S = 2.5
# A second start: how long the first one gets to answer or to end, and how long to begin with
# it (on a busy PC reading the log alone may take a minute).
SECOND_S, SECOND_BEGIN_S, SECOND_LOOK_S = 25.0, 180.0, 0.5
_ASK_S = 5.0
_ADDRESS_TRIES = 4


# So many looks in a row without a goodbye: the page works. The first look after an update
# comes from the page of before, which then loads the new one.
_STEADY_LOOKS = 3
# Set by a Cocbot.exe without a console: a file that says this version has not shown its
# window yet. While it exists the exe goes back to the version before after an error.
PROOF = "COCBOT_PROOF"
# For that exe: only a window of the panel that runs already was opened.
EXIT_OTHER_PANEL = 77


class NoWindowError(InputError):
    """No browser shows the page of the panel. The exe knows the code."""

    exit_code = 76


class NoPainter:
    """The window draws itself."""

    def open(self) -> None: ...

    def paint(self, lines: list[Line], *, urgent: bool = False) -> None: ...

    def close(self) -> None: ...


@dataclass
class _Click:
    order: Mapping[str, object]
    done: threading.Event = field(default_factory=threading.Event)
    problem: HTTPStatus | None = HTTPStatus.SERVICE_UNAVAILABLE


class Window:
    """The loop of the panel, and what the page is told."""

    def __init__(
        self,
        panel: Panel,
        presence: Presence,
        browser: Browser,
        *,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = datetime.now,
        works: Callable[[], None] = lambda: None,
        view: ViewChoices | None = None,
        about: Callable[[], dict[str, object]] = dict,
    ) -> None:
        self._panel = panel
        self._presence = presence
        self._browser = browser
        self._clock = clock
        self._now = now
        # Called once, when the page is there and stays.
        self._works = works
        self._view = ViewChoices() if view is None else view
        self._about = about
        self._looks = 0
        self._clicks: queue.Queue[_Click | None] = queue.Queue()
        self._show = threading.Event()
        self._closed = threading.Event()
        # A page that finds another number here was made by the panel of before: it loads anew.
        self._session = secrets.token_hex(8)
        self._state: dict[str, object] = {}
        self._url: Callable[[int], str] = lambda _window: ""
        self._closed_at: float | None = None
        self._reconnect = False

    # -- called from the threads of the server ----------------------------------------------
    def answers(self) -> Answers:
        return Answers(self._page_state, self._order, self._bye, self._one_more)

    def _page_state(self, window: int) -> str:
        if not self._presence.seen(window, self._clock()):
            return json.dumps({"close": True})
        self._looks += 1
        more = {"session": self._session, "view": self._view.values}
        return json.dumps(self._state | more)

    def _order(self, order: Mapping[str, object]) -> HTTPStatus | None:
        if self._closed.is_set():
            return HTTPStatus.SERVICE_UNAVAILABLE
        if order.get("do") == "view":  # nothing for the panel
            return None if self._view.choose(order) else HTTPStatus.BAD_REQUEST
        click = _Click(order)
        self._clicks.put(click)
        click.done.wait(ORDER_S)
        return click.problem

    def _bye(self, window: int) -> None:
        self._looks = 0
        self._presence.bye(window, self._clock())

    def _one_more(self) -> bool:
        if self._closed.is_set():
            return False
        self._show.set()
        self._clicks.put(None)
        return True

    # -- the loop -----------------------------------------------------------------------------
    def run(self, url: Callable[[int], str], *, reconnect: bool = False) -> None:
        """Until the window is closed or an update is to be installed. ``reconnect``: the
        window of before the update is probably still open."""
        self._url = url
        self._look()
        self._reconnect = reconnect
        if reconnect:
            self._browser.take_up()
            self._presence.expected(self._clock())
        else:
            self._open()
        try:
            while not (self._panel.done or self._over()):
                self._wait(self._clock() + REFRESH_S)
                if not self._panel.done:
                    self._look()
        finally:
            self._closed.set()
            self._refuse_rest()
            self._keep(now=True)

    def _look(self) -> None:
        self._panel.refresh()
        self._take()
        self._keep()

    def _take(self) -> None:
        self._state = snapshot(self._panel, self._now()) | {"about": self._about()}

    def _keep(self, *, now: bool = False) -> None:
        """Write the battles down before the bot's log forgets them."""
        if isinstance(self._panel.status, AppStatus):
            self._panel.status.history.save(self._clock(), now=now)

    def _wait(self, until: float) -> None:
        """Carry out the clicks that come in until then."""
        while (left := until - self._clock()) > 0:
            try:
                click = self._clicks.get(timeout=left)
            except queue.Empty:
                return
            if click is None:  # somebody wants another window
                return
            self._carry_out(click)
            if self._panel.done:
                return

    def _carry_out(self, click: _Click) -> None:
        try:
            carry_out(self._panel, click.order)
            click.problem = None
        except BadOrder:
            click.problem = HTTPStatus.BAD_REQUEST
        finally:
            self._take()
            click.done.set()

    def _refuse_rest(self) -> None:
        while True:
            try:
                click = self._clicks.get_nowait()
            except queue.Empty:
                return
            if click is not None:
                click.done.set()

    def _open(self) -> None:
        self._show.clear()
        self._reconnect = False
        self._closed_at = None
        number = self._presence.opened(self._clock())
        if not self._browser.open(self._url(number)):
            raise NoWindowError("no browser could be started for the window of the panel")
        self._presence.expected(self._clock())  # starting it may have taken seconds
        log.info(format_event("window_open", number=number))

    def _over(self) -> bool:
        """Whether the window is closed for good; opens one when it is time for that."""
        at = self._clock()
        if self._looks >= _STEADY_LOOKS:
            works, self._works = self._works, lambda: None
            works()
        if self._show.is_set():
            if self._opening and self._browser.running():
                self._show.clear()  # a second double click: the window is on its way already
            else:
                self._open()
                return False
        if self._presence.gone(at, self._browser.running()):
            return not self._must_stay(at)
        self._closed_at = None
        waiting = self._presence.waiting(at)
        if self._reconnect:
            hidden = self._browser.running() is not False
            if waiting >= (RECONNECT_HIDDEN_S if hidden else RECONNECT_S):
                self._open()
            return False
        dead = waiting >= OPEN_DEAD_S and self._browser.running() is False
        if dead or waiting >= OPEN_S:
            log.warning(format_event("window_not_shown", waited_s=round(waiting)))
            if self._presence.keep_older(at):
                return False
            if not self._browser.skip():
                raise NoWindowError("the window of the panel did not open in any browser")
            self._open()
        return False

    @property
    def _opening(self) -> bool:
        return not (self._reconnect or self._presence.arrived)

    def _must_stay(self, at: float) -> bool:
        """The user has chosen another mode and closed the window: the bot of before still
        finishes, and nobody else would start the new one."""
        if self._closed_at is None:
            self._closed_at = at
            log.info(format_event("window_closed"))
        return self._panel.next_mode is not None and at - self._closed_at < HARD_STOP_S


# -- the address of the open window --------------------------------------------------------


@dataclass(frozen=True)
class Address:
    port: int
    token: str
    window: int
    # When the panel ended for an update; 0 while it runs.
    left_at: float = 0.0


def read_address(folder: Path) -> Address | None:
    try:
        data = json.loads((folder / ADDRESS_FILE).read_text(encoding="utf-8"))
        address = Address(**data)
    except (OSError, ValueError, TypeError, RecursionError):
        return None
    good = type(address.port) is int and 0 < address.port < 65536 and type(address.window) is int
    good = good and isinstance(address.token, str) and address.token.isascii()
    return address if good and type(address.left_at) in (int, float) else None


def _write_address(folder: Path, address: Address) -> None:
    try:
        write_json(folder / ADDRESS_FILE, {**address.__dict__})
    except OSError as exc:
        # Only a second start does not find us then; it opens a panel of its own.
        log.warning(format_event("window_address_failed", error=error_text(exc)))


def ask_for_window(address: Address) -> bool:
    """Ask the panel that runs already to open its window once more."""
    request = urllib.request.Request(
        f"http://{HOST}:{address.port}/{address.token}/api/show",
        data=b"", headers={HEADER: "0"}, method="POST",
    )  # fmt: skip
    # Never through a proxy of this PC.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=_ASK_S):
            return True
    except (OSError, ValueError, HTTPException):  # also another program at this address
        return False


def _first_or_ask(
    folder: Path, sleep: Callable[[float], None], clock: Callable[[], float]
) -> InputLock | bool:
    """The lock when no other panel runs, else True when that one has opened a window."""
    began = since = clock()
    while True:
        lock = InputLock(folder, "opening the panel")
        try:
            return lock.__enter__()
        except InputBusyError:
            address = read_address(folder)
            if address is not None and ask_for_window(address):
                return True
            if address is None or address.left_at:
                since = clock()  # it is just starting: no server yet
        if clock() - since >= SECOND_S or clock() - began >= SECOND_BEGIN_S:
            return False
        sleep(SECOND_LOOK_S)


# -- the command ---------------------------------------------------------------------------


def _streams_that_work() -> None:
    """Started without a console there may be no output, or one that fails at every write."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        try:
            if stream is None:
                raise OSError("no stream")
            stream.write("")
            stream.flush()
            stream.reconfigure(errors="replace")
        except (OSError, ValueError, AttributeError):
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115


def _it_works() -> None:
    """Tell Cocbot.exe that this version is good."""
    path = os.environ.get(PROOF)
    if path:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError as exc:
            log.warning(format_event("window_proof_failed", error=error_text(exc)))


def _server(answers: Answers, before: Address | None, sleep: Callable[[float], None]) -> AppServer:
    """At the address of before the update, once that is free."""
    for _ in range(_ADDRESS_TRIES if before is not None else 0):
        assert before is not None
        try:
            return AppServer(answers, port=before.port, token=before.token)
        except InputError as exc:
            log.warning(format_event("window_address_taken", error=error_text(exc)))
            sleep(1.0)
    return AppServer(answers)


def run_window(
    panel: Panel,
    folder: Path,
    browser: Browser,
    *,
    before: Address | None = None,
    known: bool = True,
    about: Callable[[], dict[str, object]] = dict,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Show ``panel`` until its window is closed; returns the exit code. ``known``: other
    starts may find this one (it holds the lock of ``folder``)."""
    presence = Presence()
    window = Window(
        panel, presence, browser, works=_it_works, view=ViewChoices(folder / VIEW_FILE), about=about
    )
    server = _server(window.answers(), before, sleep)
    back = before is not None and server.token == before.token
    if before is not None and back:
        presence.window = before.window
    server.start()
    if known:
        _write_address(folder, Address(server.port, server.token, 0))
    try:
        try:
            window.run(server.url, reconnect=back)
        except KeyboardInterrupt:
            pass  # Ctrl+C in the terminal of a developer closes the panel, not the bot
        if not panel.updating:
            panel.leave()
            return 0
        if known:
            _write_address(folder, Address(server.port, server.token, presence.window, time.time()))
        sleep(FAREWELL_S)
        return EXIT_UPDATE
    finally:
        try:
            if panel.desk is not None:
                panel.desk.close()
        finally:
            server.stop()
            if known and not panel.updating:
                (folder / ADDRESS_FILE).unlink(missing_ok=True)


def _before_update(folder: Path) -> Address | None:
    address = read_address(folder)
    fresh = address is not None and 0 <= time.time() - address.left_at <= RECONNECT_MAX_S
    return address if fresh else None


def cmd_app(args: argparse.Namespace, config: Config, runner: Runner) -> int:
    if sys.platform != "win32":
        raise InputError("the window of cocbot panel needs Windows; try --terminal")
    _streams_that_work()
    # Cocbot.exe of an older version still starts us in a console window. Any other console
    # is the user's own.
    old_exe = os.environ.get("COCBOT_LAUNCHER") == "1" and PROOF not in os.environ
    hidden = old_exe and win32_place.show_console(False)
    try:
        return _cmd_app(args, config, runner)
    except Exception as exc:
        # Nobody may see what is printed. A ``BotError`` is logged by ``cli.main``.
        if not isinstance(exc, BotError):
            log.exception(format_event("window_crashed", error=error_text(exc)))
        if hidden:
            win32_place.show_console(True)  # it says there what went wrong
        raise


def _cmd_app(args: argparse.Namespace, config: Config, runner: Runner) -> int:
    folder = config.logging.dir / FOLDER
    first = _first_or_ask(folder, time.sleep, time.monotonic)
    if first is True:
        return EXIT_OTHER_PANEL if PROOF in os.environ else 0
    # The other panel neither ends nor answers: a panel of our own, beside it.
    known = isinstance(first, InputLock)
    if not known:
        log.warning(format_event("window_second_panel"))
        folder = folder / "second"
    before = _before_update(folder) if known else None
    if known and before is None:
        (folder / ADDRESS_FILE).unlink(missing_ok=True)  # of a panel that was ended hard
    panel, runs, updater = build_panel(
        args, config, runner, NoPainter(), status=AppStatus(folder / HISTORY_FILE), days=DAYS - 1
    )
    if updater is not None:
        resume(panel, runs, config.logging.dir)
        updater.watch()
    try:
        return run_window(
            panel, folder, Browser(folder), before=before, known=known,
            about=About(config, updater),
        )  # fmt: skip
    finally:
        if isinstance(first, InputLock):
            first.__exit__(None, None, None)
