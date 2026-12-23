"""``cocbot panel``: a terminal that shows what the bot does and lets the user steer it.

It starts ``cocbot run`` as a process of its own or joins one that already goes on, reads
its log and asks it to pause or stop between two routines (``control``). It never sends
input to the game and does not hold the input lock.
"""

import argparse
import logging
import os
import shutil
import sys
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from cocbot.config import Config
from cocbot.control_files import ControlAction, read_state
from cocbot.errors import BotError, InputError
from cocbot.events import error_text, format_event
from cocbot.farm_config import STORAGE_NAMES
from cocbot.log_setup import LOG_FILE_NAME
from cocbot.night_config import night_config
from cocbot.panel_keys import CTRL_C, Ask, Do, Order, press
from cocbot.panel_log import LogTail
from cocbot.panel_run import Mode, Runs, RunStatus, RunView
from cocbot.panel_status import Status
from cocbot.panel_view import AnsiPainter, Line, PlainPainter, render
from cocbot.proc import Runner

log = logging.getLogger("cocbot.panel")

REFRESH_S = 1.0
KEY_POLL_S = 0.05
MESSAGE_S = 8.0
# Windows 10 1607: the first console that understands ANSI codes.
_ANSI_BUILD = 14393
_REQUESTS = {
    Do.PAUSE: ControlAction.PAUSE,
    Do.RESUME: ControlAction.RESUME,
    Do.STOP: ControlAction.STOP,
    Do.SWITCH: ControlAction.STOP,
    Do.STOP_AND_LEAVE: ControlAction.STOP,
    Do.GO_ON_AND_LEAVE: ControlAction.RESUME,
}


class Painter(Protocol):
    def open(self) -> None: ...

    def paint(self, lines: list[Line], *, urgent: bool = False) -> None: ...

    def close(self) -> None: ...


def add_parser(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    parser = commands.add_parser(
        "panel", help="control terminal: shows and steers the bot (German, for users)"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="runs started here only log their taps"
    )
    parser.add_argument("--plain", action="store_true", help="no colours, no redrawing in place")


@dataclass
class _Message:
    text: str = ""
    until: float = 0.0


class Panel:
    """One look (``refresh``) about every second, and one order per key (``press``)."""

    def __init__(
        self,
        runs: Runs,
        tail: LogTail,
        painter: Painter,
        *,
        capacity: dict[str, int] | None = None,
        night: Callable[[], bool] = lambda: True,
        size: Callable[[], tuple[int, int]] = shutil.get_terminal_size,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._runs = runs
        self._tail = tail
        self._painter = painter
        self._capacity = capacity
        # Asked at every key press: the config may be changed while the panel is open.
        self._night = night
        self._size = size
        self._drawn_size: tuple[int, int] | None = None
        self._clock = clock
        self._now = now
        self._message = _Message()
        self.status = Status()
        self.ask = Ask.NONE
        self.view = RunView(RunStatus.STOPPED)
        self.next_mode: Mode | None = None
        self.leaving = False
        self.done = False

    def refresh(self, *, urgent: bool = False) -> None:
        self.status.feed(self._tail.read())
        self.view = self._runs.look()
        if self.view.status is RunStatus.STOPPED:
            if self.leaving:
                self.done = True
            elif self.next_mode is not None:
                mode, self.next_mode = self.next_mode, None
                self._start(mode)
        if self.ask is Ask.HARD_STOP and not self.view.overdue:
            self.ask = Ask.NONE  # it reacted after all
        self.paint(urgent=urgent)

    def paint(self, *, urgent: bool = False) -> None:
        columns, rows = size = tuple(self._size())
        if self._drawn_size not in (None, size):
            self._painter.open()  # the console moved the old lines about: start afresh
        self._drawn_size = size
        text = self._message.text if self._clock() < self._message.until else ""
        lines = render(
            self.view, self.status, self._now(), ask=self.ask, message=text,
            capacity=self._capacity, width=columns - 1, height=rows,
        )  # fmt: skip
        self._painter.paint(lines, urgent=urgent)

    def press(self, key: str) -> None:
        if self.leaving and self.ask is Ask.NONE and key.lower() in ("q", CTRL_C):
            self.done = True  # the stop is ordered: the bot obeys it without the panel
            return
        order = press(key, self.ask, self.view, night=self._night())
        self.ask = order.ask
        if order.message:
            self.say(order.message)
        self._carry_out(order)
        if not self.done:
            self.refresh(urgent=True)

    def say(self, text: str) -> None:
        self._message = _Message(text, self._clock() + MESSAGE_S)

    def _carry_out(self, order: Order) -> None:
        if order.do is Do.START and order.mode is not None:
            self._start(order.mode)
        elif order.do is Do.LEAVE:
            self.done = True
        elif order.do is Do.FORGET_SWITCH:
            self.next_mode = None
        elif order.do is Do.HARD_STOP:
            self.next_mode = None
            self.say("Bitte warten, der Bot wird beendet ...")
            self.paint(urgent=True)
            ended = self.view.pid is not None and self._runs.hard_stop(self.view.pid)
            self.say(
                "Der Bot ist beendet. Bitte kurz ins Spiel schauen, ob etwas offen ist."
                if ended
                else "Das hat nicht geklappt. Bitte den Bot im Task-Manager beenden."
            )
        elif order.do in _REQUESTS:
            self._request(order)

    def _request(self, order: Order) -> None:
        waits = self.view.waiting is ControlAction.STOP
        if not (_REQUESTS[order.do] is ControlAction.STOP and waits):
            try:
                sent = self._runs.request(_REQUESTS[order.do])
            except OSError as exc:
                log.warning(format_event("panel_request_failed", error=error_text(exc)))
                self.say("Der Auftrag konnte nicht geschrieben werden. Bitte noch einmal.")
                return
            if not sent and order.do not in (Do.SWITCH, Do.STOP_AND_LEAVE):
                self.say("Der Bot ist inzwischen schon gestoppt.")
        self.next_mode = order.mode if order.do is Do.SWITCH else None
        self.leaving = order.do is Do.STOP_AND_LEAVE
        if order.do is Do.GO_ON_AND_LEAVE:
            self.view = self._runs.look()
            self.done = True
        if self.leaving:
            self.say("Der Bot macht noch fertig, dann schließt sich das Terminal. [Q] sofort weg")

    def _start(self, mode: Mode) -> None:
        try:
            self._runs.start(mode)
        except (BotError, OSError) as exc:
            log.error(format_event("panel_start_failed", error=error_text(exc)))
            self.say("Der Bot konnte nicht gestartet werden (siehe logs/panel.log).")


class WindowsKeys:
    """Key presses of a Windows console, without waiting for Enter."""

    def __init__(
        self,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        import msvcrt

        self._console = msvcrt
        self._sleep = sleep
        self._clock = clock

    def wait(self, seconds: float) -> str | None:
        """The next key within ``seconds``; None when none was pressed. Ctrl+C is a key."""
        until = self._clock() + seconds
        try:
            while not self._console.kbhit():
                if self._clock() >= until:
                    return None
                self._sleep(KEY_POLL_S)
            key = self._console.getwch()
            if key in ("\x00", "\xe0"):  # arrow and function keys come in two parts
                self._console.getwch()
                return None
            return key
        except KeyboardInterrupt:
            return CTRL_C


def run_panel(panel: Panel, painter: Painter, wait: Callable[[float], str | None]) -> None:
    painter.open()
    try:
        while not panel.done:
            try:
                panel.refresh()
                key = None if panel.done else wait(REFRESH_S)
            except KeyboardInterrupt:
                key = CTRL_C
            if key is not None:
                panel.press(key)
    finally:
        painter.close()


def _ansi_ready() -> bool:
    if os.environ.get("TERM") == "dumb":
        return False
    if sys.platform != "win32":
        return True
    os.system("")  # makes an old console window obey ANSI codes
    return sys.getwindowsversion().build >= _ANSI_BUILD


def _army_enabled(config: Config) -> bool:
    try:
        with (config.root / "config" / "army.toml").open("rb") as handle:
            return tomllib.load(handle).get("enabled") is True
    except (OSError, tomllib.TOMLDecodeError):
        return False


def _night_enabled(path: Path | None) -> bool:
    try:
        return night_config(path).enabled
    except BotError as exc:
        log.warning(format_event("panel_night_config", error=error_text(exc)))
        return False


def cmd_panel(args: argparse.Namespace, config: Config, runner: Runner) -> int:
    if sys.platform != "win32" or not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise InputError("cocbot panel needs a console window of Windows")
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # type: ignore[union-attr]
    directory = config.logging.dir
    runs = Runs(
        directory, config.root, runner, config_path=args.config, dry_run=args.dry_run,
        army=_army_enabled(config),
    )  # fmt: skip
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    state = read_state(directory)
    tail = LogTail(
        directory / LOG_FILE_NAME, midnight if state is None else min(midnight, state.since)
    )
    plain = args.plain or not _ansi_ready()
    painter: Painter = PlainPainter(sys.stdout) if plain else AnsiPainter(sys.stdout)
    capacity = {name: config.farm.capacity(name) for name in STORAGE_NAMES}
    panel = Panel(runs, tail, painter, capacity=capacity, night=lambda: _night_enabled(args.config))
    print("Einen Moment, das Protokoll wird gelesen ...")
    run_panel(panel, painter, WindowsKeys().wait)
    if panel.view.status in (RunStatus.STOPPED, RunStatus.FOREIGN):
        print("Terminal verlassen.")
    elif panel.view.waiting is ControlAction.STOP:
        print("Terminal verlassen, der Bot macht noch fertig und stoppt dann.")
    else:
        print("Terminal verlassen, der Bot läuft weiter. Mit 'cocbot panel' geht es zurück.")
    return 0
