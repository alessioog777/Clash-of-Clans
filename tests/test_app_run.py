"""The window's life: opening, closing, a second start, an update, no console."""

import json
import sys
import threading
import time
import urllib.request
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_panel_clan import Rig

from cocbot import app_run, cli
from cocbot.app_browser import HAND_OVER_S, Browser, arguments, find_programs
from cocbot.app_history import AppStatus
from cocbot.app_presence import BROWSER_GONE_S, BYE_BUSY_S, BYE_S, SILENT_S, Presence
from cocbot.app_run import Address, ask_for_window, read_address, run_window
from cocbot.app_server import HEADER
from cocbot.control_files import ControlAction, Phase, read_request
from cocbot.errors import InputError, ToolNotFoundError
from cocbot.lock import InputLock
from cocbot.panel_run import Mode


def made(folder) -> Rig:
    rig = Rig(folder)
    rig.panel.status = AppStatus()
    return rig


# -- is somebody there? ----------------------------------------------------------------------


def test_a_closed_window_is_noticed_and_a_reload_is_not_one():
    here = Presence()
    assert here.opened(0) == 1 and not here.gone(100, False)
    assert here.seen(1, 5)
    here.bye(1, 6)
    assert not here.gone(6 + BYE_S - 0.1, False)
    assert not here.gone(6 + BYE_BUSY_S - 0.1, True)  # a busy PC loads it slowly
    assert here.seen(1, 6.5)  # loaded again
    assert not here.gone(60, True)
    here.bye(1, 61)
    assert here.gone(61 + BYE_S, False) and here.gone(61 + BYE_BUSY_S, True)


def test_silence_counts_only_without_the_browser():
    def here() -> Presence:
        window = Presence()
        window.opened(0)
        window.seen(1, 0)
        return window

    def lasts(browser) -> int:
        window = here()
        return next(at for at in range(10_000) if window.gone(at, browser))

    assert not here().gone(100_000, True)  # a sleeping window
    assert (lasts(False), lasts(None)) == (BROWSER_GONE_S, SILENT_S)


def test_a_pc_that_slept_gives_the_page_its_time_once_more():
    here = Presence()
    here.opened(0)
    here.seen(1, 10)
    assert not here.gone(11, None)
    assert not here.gone(11 + 3 * SILENT_S, None)
    assert here.seen(1, 12 + 3 * SILENT_S) and not here.gone(13 + 3 * SILENT_S, None)


def test_the_newest_window_counts():
    here = Presence()
    here.opened(0)
    here.seen(1, 0)
    here.opened(1)
    # It stays until the new one is there, and does not count for it.
    assert here.seen(1, 2) and not here.arrived and here.waiting(3) == 2
    assert here.seen(2, 4) and not here.seen(1, 5)
    here.bye(1, 6)
    assert not here.gone(100, True)


def test_the_window_before_stays_when_the_newest_never_comes():
    here = Presence()
    here.opened(0)
    here.seen(1, 0)
    here.opened(10)
    assert not here.keep_older(11)  # nobody has looked since
    assert here.seen(1, 60) and here.keep_older(130)
    assert here.window == 1 and here.seen(1, 131) and here.waiting(131) == 0
    here.opened(140)
    here.seen(1, 141)
    here.bye(1, 142)
    assert not here.keep_older(150)  # that one is closed as well


# -- the browser -----------------------------------------------------------------------------


def test_edge_comes_first_and_gets_a_folder_of_its_own(tmp_path):
    env = {"ProgramFiles": str(tmp_path / "a"), "LOCALAPPDATA": str(tmp_path / "b")}
    assert find_programs(env) == []
    chrome = tmp_path / "b/Google/Chrome/Application/chrome.exe"
    edge = tmp_path / "a/Microsoft/Edge/Application/msedge.exe"
    for path in (chrome, edge):
        path.parent.mkdir(parents=True)
        path.touch()
    assert find_programs(env) == [edge, chrome]
    line = arguments(edge, tmp_path / "p", "http://127.0.0.1:1/t/?w=1")
    assert line[:3] == [
        str(edge), "--app=http://127.0.0.1:1/t/?w=1", f"--user-data-dir={tmp_path / 'p'}",
    ]  # fmt: skip


def test_the_next_browser_when_one_does_not_start(tmp_path):
    started, asked = [], []

    def spawn(argv, _cwd, _output):
        if "edge" in argv[0]:
            raise ToolNotFoundError("gone")
        started.append(argv[0])

    browser = Browser(
        tmp_path, programs=lambda: [Path("edge.exe"), Path("chrome.exe")], spawn=spawn,
        default=lambda url: asked.append(url) or True,
    )  # fmt: skip
    assert browser.open("u") and started == ["chrome.exe"]
    (tmp_path / "chrome" / "lockfile").touch()
    assert browser.running() is True
    assert browser.skip() and browser.open("u") and asked == ["u"]
    assert browser.running() is None and browser.skip() is False


def test_a_browser_that_is_only_slow_counts_as_running(tmp_path):
    """On a busy PC (25.12.) Edge was given up while it was still starting."""
    child, now = SimpleNamespace(poll=lambda: None), [0.0]
    browser = Browser(
        tmp_path, programs=lambda: [Path("edge.exe")], spawn=lambda *_a: child,
        clock=lambda: now[0],
    )  # fmt: skip
    assert browser.open("u") and browser.running() is True
    now[0] = 57
    assert browser.running() is True
    child.poll = lambda: 0  # it starts itself once more; the file is still to come
    now[0] += HAND_OVER_S - 1
    assert browser.running() is True
    now[0] += 1
    assert browser.running() is False  # it only ended
    lock = tmp_path / "edge" / "lockfile"
    assert browser.open("u") and browser.running() is True
    lock.touch()
    assert browser.running() is True
    lock.unlink()
    assert browser.running() is False  # it was there and was closed: no more waiting


# -- the whole panel --------------------------------------------------------------------------


class Page:
    """A browser whose page is this test."""

    def __init__(self) -> None:
        self.urls: list[str] = []
        self.alive = True

    def open(self, url: str) -> bool:
        self.urls.append(url)
        return True

    def take_up(self) -> None: ...

    def skip(self) -> bool:
        return False

    def running(self) -> bool:
        return self.alive

    def ask(self, path: str, order: dict | None = None, *, post: bool = False) -> dict:
        base, _, window = self.urls[-1].partition("?w=")
        data = json.dumps(order).encode() if order is not None else b"" if post else None
        headers = {HEADER: window, "Content-Type": "application/json"}
        request = urllib.request.Request(base + path, data=data, headers=headers)
        with urllib.request.urlopen(request, timeout=20) as answer:
            return json.loads(answer.read())


class Started:
    def __init__(self, tmp_path, before=None, **more) -> None:
        self.rig = made(tmp_path)
        self.page = Page()
        self.folder = tmp_path / "window"
        self.folder.mkdir(exist_ok=True)
        self.code: int | None = None
        self._before = before
        self._more = more
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        self.code = run_window(
            self.rig.panel, self.folder, self.page, before=self._before, **self._more
        )

    def start(self) -> "Started":
        self.thread.start()
        until(lambda: self.page.urls)
        return self

    def ends(self) -> int | None:
        self.thread.join(60)
        assert not self.thread.is_alive()
        return self.code


def until(ready) -> None:
    end = time.monotonic() + 60  # these tests also run beside a bot that needs all of the PC
    while not ready():
        assert time.monotonic() < end
        time.sleep(0.02)


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(app_run, "REFRESH_S", 0.05)
    monkeypatch.setattr(app_run, "FAREWELL_S", 0.3)
    for name in ("BYE_S", "BYE_BUSY_S", "BROWSER_GONE_S"):
        monkeypatch.setattr(f"cocbot.app_presence.{name}", 0.3)


def test_a_click_reaches_the_bot_and_closing_leaves_it_alone(tmp_path, quick):
    started = Started(tmp_path)
    started.rig.bot()
    started.start()
    assert started.page.ask("api/state")["mode"] == "farm"
    state = started.page.ask("api/order", {"do": "pause"})
    assert "takes a break" in state["pending"]
    request = read_request(tmp_path)
    assert request.action is ControlAction.PAUSE
    # What the user wants to see is no order for the bot.
    seen = started.page.ask("api/order", {"do": "view", "name": "tab", "value": "stats"})
    assert seen["view"]["tab"] == "stats" and read_request(tmp_path) == request
    started.page.ask("api/bye", post=True)
    assert started.ends() == 0
    assert read_request(tmp_path) == request
    assert read_address(started.folder) is None


def test_the_panel_ends_with_its_browser(tmp_path, quick):
    started = Started(tmp_path).start()
    started.page.ask("api/state")
    time.sleep(0.6)
    assert started.thread.is_alive()
    started.page.alive = False
    assert started.ends() == 0


def test_a_mode_that_was_chosen_still_starts_after_closing(tmp_path, quick):
    started = Started(tmp_path)
    started.rig.bot()
    started.start()
    started.page.ask("api/state")
    started.page.ask("api/order", {"do": "mode", "mode": "care"})
    started.page.ask("api/bye", post=True)
    time.sleep(0.8)
    assert started.thread.is_alive() and started.rig.started == []
    rig = started.rig
    rig.world.state(Phase.STOPPED, run_id=rig.run.run_id, reason="control",
                    request_id=read_request(tmp_path).id)  # fmt: skip
    assert started.ends() == 0
    assert rig.started == [["run", *Mode.CARE.flags(army=True)]]


def test_a_second_start_gets_a_window_of_the_first(tmp_path, quick, monkeypatch, config):
    started = Started(tmp_path).start()
    started.page.ask("api/state")
    old = started.page.urls[0]
    with InputLock(started.folder, "testing"):
        first = app_run._first_or_ask(started.folder, time.sleep, time.monotonic)
    assert first is True
    monkeypatch.setattr(app_run, "_first_or_ask", lambda *_a: True)
    monkeypatch.delenv("COCBOT_PROOF", raising=False)
    ours = replace(config, logging=replace(config.logging, dir=tmp_path))
    assert app_run._cmd_app(None, ours, None) == 0
    # The exe must not think that a version it has just installed was tried.
    monkeypatch.setenv("COCBOT_PROOF", "x")
    assert app_run._cmd_app(None, ours, None) == 77
    until(lambda: len(started.page.urls) == 2)
    assert started.page.ask("api/state")["status"] == "stopped"
    started.page.urls.append(old)
    assert started.page.ask("api/state") == {"close": True}
    started.page.urls.pop()
    started.page.ask("api/bye", post=True)
    started.ends()
    assert ask_for_window(Address(1, "x", 1)) is False
    assert ask_for_window(Address(1, "a b", 1)) is False


def test_a_first_panel_that_does_not_answer_is_not_waited_for_forever(tmp_path, monkeypatch):
    monkeypatch.setattr(app_run, "ask_for_window", lambda _address: False)

    def patience() -> int:
        clock = Clock()
        with InputLock(tmp_path, "testing"):
            assert app_run._first_or_ask(tmp_path, lambda _s: None, clock) is False
        return round(clock.at)

    # It says nothing yet: a busy PC is slow, and a panel of our own would be a second one.
    assert patience() >= app_run.SECOND_BEGIN_S
    app_run.write_address(tmp_path, Address(1, "x", 1))
    assert app_run.SECOND_S <= patience() < 60
    lock = app_run._first_or_ask(tmp_path, time.sleep, time.monotonic)
    assert isinstance(lock, InputLock)
    lock.__exit__(None, None, None)


def test_an_update_tells_the_page_and_the_window_comes_back(tmp_path, quick, monkeypatch):
    started = Started(tmp_path).start()
    session = started.page.ask("api/state")["session"]
    monkeypatch.setattr(app_run, "FAREWELL_S", 3.0)

    def update(**_urgent):
        started.rig.panel.updating = started.rig.panel.done = True

    started.rig.panel.refresh = update
    until(lambda: started.page.ask("api/state")["updating"])
    assert started.ends() == 75
    before = app_run._before_update(started.folder)
    assert before is not None and before.window == 1

    again = Started(tmp_path, before)
    again.page.urls = started.page.urls[:]
    again.start()
    until(lambda: read_address(again.folder).left_at == 0)
    state = again.page.ask("api/state")
    assert state["session"] != session and not state["updating"]
    time.sleep(0.3)
    assert len(again.page.urls) == 1  # no second window
    again.page.ask("api/bye", post=True)
    assert again.ends() == 0


class Clock:
    """Moves on by itself, so nothing waits."""

    def __init__(self) -> None:
        self.at = 0.0

    def __call__(self) -> float:
        self.at += 0.5
        return self.at


@pytest.mark.parametrize(("alive", "patience"), [(True, 90), (False, 8)])
def test_a_hidden_window_gets_more_time_after_an_update(tmp_path, alive, patience):
    """It may look only once a minute: no second window before that."""
    rig, page, presence, clock = made(tmp_path), Page(), Presence(1), Clock()
    page.alive = alive
    window = app_run.Window(rig.panel, presence, page, clock=clock)

    def open_window(url):
        page.urls.append(url)
        rig.panel.done = True
        return True

    page.open = open_window
    window.run(lambda number: f"?w={number}", reconnect=True)
    assert page.urls == ["?w=2"] and patience <= clock.at < patience + 10


def test_a_second_double_click_while_the_window_is_on_its_way(tmp_path, quick):
    started = Started(tmp_path).start()
    address = read_address(started.folder)
    assert ask_for_window(address)
    time.sleep(0.4)
    assert len(started.page.urls) == 1
    started.page.ask("api/state")
    assert ask_for_window(address)
    until(lambda: len(started.page.urls) == 2)
    started.page.alive = False
    started.page.ask("api/state")
    assert started.ends() == 0


def test_a_second_window_that_never_shows_does_not_end_the_first(tmp_path):
    rig, page, presence, clock = made(tmp_path), Page(), Presence(), Clock()
    window = app_run.Window(rig.panel, presence, page, clock=clock)
    looks = []

    def refresh(**_urgent):
        looks.append(presence.seen(1, clock.at))
        if len(looks) == 5:
            window.answers().show()
        rig.panel.done = presence.arrived and len(page.urls) == 2

    rig.panel.refresh = refresh
    window.run(lambda number: f"?w={number}")
    assert page.urls == ["?w=1", "?w=2"] and all(looks) and presence.window == 1
    assert clock.at >= app_run.OPEN_S


def test_the_exe_hears_when_the_page_works(tmp_path, quick, monkeypatch):
    # A busy PC is slow between two looks.
    monkeypatch.setattr("cocbot.app_presence.BYE_BUSY_S", 3.0)
    proof = tmp_path / "proof.txt"
    proof.touch()
    monkeypatch.setenv("COCBOT_PROOF", str(proof))
    started = Started(tmp_path).start()
    for _ in range(5):  # the page of before an update, which loads the new one
        started.page.ask("api/state")
        started.page.ask("api/bye", post=True)
    time.sleep(0.2)
    assert proof.exists()
    for _ in range(3):
        started.page.ask("api/state")
    until(lambda: not proof.exists())
    started.page.ask("api/bye", post=True)
    assert started.ends() == 0


def test_no_browser_at_all_is_an_error(tmp_path):
    rig = made(tmp_path)
    page = Page()
    page.open = lambda _url: False
    with pytest.raises(app_run.NoWindowError) as caught:
        run_window(rig.panel, tmp_path, page)
    assert caught.value.exit_code == 76


@pytest.mark.skipif(sys.platform != "win32", reason="the panel runs on Windows")
def test_cocbot_panel_needs_no_console(tmp_path, monkeypatch, config):
    ours = replace(config, logging=replace(config.logging, dir=tmp_path))
    monkeypatch.setattr(cli, "load_config", lambda _path: ours)
    shown, consoles = [], []
    monkeypatch.setattr(app_run, "run_window", lambda panel, *a, **k: shown.append(panel) or 0)
    monkeypatch.setattr(app_run.win32_place, "show_console", lambda on: consoles.append(on) or True)
    monkeypatch.delenv("COCBOT_LAUNCHER", raising=False)

    class Broken:
        def write(self, _text):
            raise OSError("no handle")

    for stdin, out in ((None, None), (None, Broken())):
        monkeypatch.setattr(sys, "stdin", stdin)
        monkeypatch.setattr(sys, "stdout", out)
        monkeypatch.setattr(sys, "stderr", out)
        assert cli.main(["panel", "--dry-run"]) == 0
    assert len(shown) == 2 and consoles == []


@pytest.mark.skipif(sys.platform != "win32", reason="the panel runs on Windows")
def test_the_console_of_an_old_exe_is_hidden_and_back_after_an_error(monkeypatch):
    consoles = []
    monkeypatch.setattr(app_run.win32_place, "show_console", lambda on: consoles.append(on) or True)
    monkeypatch.setattr(app_run, "_streams_that_work", lambda: None)
    monkeypatch.setenv("COCBOT_LAUNCHER", "1")
    monkeypatch.delenv("COCBOT_PROOF", raising=False)
    monkeypatch.setattr(app_run, "_cmd_app", lambda *_a: 75)
    assert app_run.cmd_app(None, None, None) == 75
    assert consoles == [False]

    def fail(*_args):
        raise InputError("x")

    monkeypatch.setattr(app_run, "_cmd_app", fail)
    with pytest.raises(InputError):
        app_run.cmd_app(None, None, None)
    assert consoles == [False, False, True]
    # The new exe opens no console: this one is the user's own command window.
    monkeypatch.setenv("COCBOT_PROOF", "x")
    with pytest.raises(InputError):
        app_run.cmd_app(None, None, None)
    assert len(consoles) == 3
