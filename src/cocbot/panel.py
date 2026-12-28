"""The control panel: shows what the bot does and lets the user steer it.

It starts ``cocbot run`` as a process of its own or joins one that already goes on, reads
its log and asks it to pause or stop between two routines (``control``). The enemy page of
the clan war (``panel_clan``) takes the place of its screen while it is open. It never sends
input to the game and does not hold the input lock.

``cocbot panel`` shows it in a window of its own (``app_run``), with ``--terminal`` or
``--plain`` in the terminal (``cmd_panel``).
"""

import argparse
import logging
import math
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

from cocbot.account import load_account
from cocbot.config import Config
from cocbot.control_files import ControlAction, read_state
from cocbot.errors import BotError, InputError
from cocbot.events import error_text, format_event
from cocbot.farm_config import STORAGE_NAMES
from cocbot.log_setup import LOG_FILE_NAME
from cocbot.night_config import night_config
from cocbot.panel_clan import ClanDesk
from cocbot.panel_input import Event, WindowsKeys, open_input
from cocbot.panel_keys import CTRL_C, Ask, Do, Order, press
from cocbot.panel_log import LogTail
from cocbot.panel_run import Earlier, Mode, Runs, RunStatus, RunView
from cocbot.panel_status import Status
from cocbot.panel_view import AnsiPainter, Line, PlainPainter, farewell, render
from cocbot.panel_war import Act, PageOrder
from cocbot.panel_war_text import dropped
from cocbot.proc import Runner
from cocbot.updates import EXIT_UPDATE, Updater, make_updater, take_resume
from cocbot.war_config import war_config
from cocbot.window_game import minimize_lost_window

log = logging.getLogger("cocbot.panel")

REFRESH_S = 1.0
MESSAGE_S = 8.0
NOT_AFTER = "{} startet nicht: Der Bot hat nicht sauber gestoppt. Bitte zuerst ins Spiel schauen."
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
    parser = commands.add_parser("panel", help="control window: shows and steers the bot")
    parser.add_argument(
        "--dry-run", action="store_true", help="runs started here only log their taps"
    )
    parser.add_argument("--terminal", action="store_true", help="in this terminal, no window")
    parser.add_argument(
        "--plain", action="store_true", help="--terminal without colours and redrawing in place"
    )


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
        desk: ClanDesk | None = None,
        updater: Updater | None = None,
        learned: Callable[[], dict[str, int]] = dict,
        status: Status | None = None,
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
        # None: this panel only starts dry runs, and the clan war has none.
        self.desk = desk
        # None: not started by Cocbot.exe, nothing is updated from here.
        self._updater = updater
        # What the bot read about the storages of the account since.
        self._learned = learned
        # Leave with ``EXIT_UPDATE``: the launcher installs a release and comes back.
        self.updating = False
        self._size = size
        self._drawn_size: tuple[int, int] | None = None
        self._clock = clock
        self._now = now
        self._message = _Message()
        self.status = Status() if status is None else status
        self.ask = Ask.NONE
        self.view = RunView(RunStatus.STOPPED)
        self.next_mode: Mode | None = None
        self.leaving = False
        self.done = False

    def refresh(self, *, urgent: bool = False) -> None:
        self.status.feed(self._tail.read())
        self.view = self._runs.look()
        started = False
        if self.view.status is RunStatus.STOPPED:
            if self.leaving:
                self.done = True
            elif self.next_mode is not None:
                mode, self.next_mode = self.next_mode, None
                if self.view.lets_start(mode):
                    self._start(mode)
                    self.view, started = self._runs.look(), True
                else:
                    self.say(NOT_AFTER.format(mode.title), stays=True)
        elif self._message_stays and self.view.status is RunStatus.RUNNING:
            self._message = _Message()  # somebody started a bot: that is settled
        if self.desk is not None:
            urgent = self.desk.tick(self.view) or urgent
        if self.ask is Ask.HARD_STOP and not self.view.overdue:
            self.ask = Ask.NONE  # it reacted after all
        # Not in the round of a start: an update would take the program away under it.
        if self._updater is not None and not started:
            self.updating = self._updater.tick(self.view, busy=self._busy())
            self.done = self.done or self.updating
        self.paint(urgent=urgent)

    def _busy(self) -> bool:
        """The user is in the middle of something an update would take away, or has not seen
        yet that a mode did not start."""
        desk = self.desk is not None and (self.desk.in_use or self.desk.earlier is not None)
        desk = desk or self._message_stays
        return desk or self.leaving or self.ask is not Ask.NONE or self.next_mode is not None

    def paint(self, *, urgent: bool = False) -> None:
        columns, rows = size = tuple(self._size())
        if self._drawn_size not in (None, size):
            self._painter.open()  # the console moved the old lines about: start afresh
        self._drawn_size = size
        if self.desk is not None and self.desk.page is not None:
            self.desk.page.update = bool(self.update_note)
            if self.desk.beside:
                self.desk.page.drops = dropped(self.view, self.next_mode)
            lines = self.desk.lines(self._clock(), self._now(), (columns, rows))
            self._painter.paint(lines, urgent=urgent)
            return
        lines = render(
            self.view, self.status, self._now(), ask=self.ask, message=self.message,
            earlier="" if self.earlier is None else self.earlier.title,
            capacity=self.capacity(), width=columns - 1, height=rows, trial=self.dry_run,
        )  # fmt: skip
        self._painter.paint(lines, urgent=urgent)

    @property
    def dry_run(self) -> bool:
        """Runs started here only log their taps."""
        return self._runs.dry_run

    @property
    def _message_stays(self) -> bool:
        return self._message.until == math.inf

    @property
    def message(self) -> str:
        """The answer to the last order for a while, else what the update has to say."""
        if self._clock() < self._message.until:
            return self._message.text
        return self.update_note

    @property
    def update_note(self) -> str:
        """Not empty while the bot is stopped for an update and started again afterwards."""
        return "" if self._updater is None else self._updater.message

    def capacity(self) -> dict[str, int]:
        """What each storage holds at most; 0 or missing: not known."""
        return {**(self._capacity or {}), **self._learned()}

    def night(self) -> bool:
        """Whether the config allows the night village."""
        return self._night()

    @property
    def earlier(self) -> Earlier | None:
        """The run that was stopped for the clan war and can be started again."""
        return None if self.desk is None else self.desk.earlier

    def event(self, event: Event) -> None:
        """A key, or a click or turn of the wheel, which only the enemy page knows."""
        if self.desk is None or self.desk.page is None:
            if isinstance(event, str):
                self.press(event)
            return
        columns, rows = self._size()
        self._after_war(*self.desk.handle(event, self._clock(), (columns, rows), self.view))

    def war(self, order: PageOrder) -> None:
        """What the user ordered on the enemy page of the window."""
        if self.desk is not None and self.desk.page is not None:
            self._after_war(*self.desk.carry_out(order, self.view))

    def _after_war(self, act: Act, message: str) -> None:
        desk = self.desk
        # Not beside the bot any more: also when the job itself could not be started.
        stops = desk is not None and (desk.at_work or (desk.page is not None and not desk.beside))
        if act is Act.GO_ON or stops:
            self._took_over()
        if act is Act.GO_ON:
            self.say("Der Bot läuft gleich weiter.")
            self._go_on()
        elif self.desk is not None and self.desk.page is None:
            self.say(message)
        self.refresh(urgent=True)

    def _took_over(self) -> None:
        """The war page stops or starts a run: what was to follow, also an update, is dropped.
        The run that was stopped for the update can be taken up again from the page."""
        self.next_mode, self.leaving = None, False
        if self._updater is not None:
            if self.desk is not None and self.desk.earlier is None:
                self.desk.earlier = self._updater.earlier
            self._updater.user_acted()

    def leave(self) -> None:
        """The window was closed: the bot goes on, also when an update had asked it to stop."""
        self._carry_out(Order(Do.LEAVE))

    def press(self, key: str) -> None:
        if self.leaving and self.ask is Ask.NONE and key.lower() in ("q", CTRL_C):
            self.done = True  # the stop is ordered: the bot obeys it without the panel
            return
        order = press(
            key, self.ask, self.view, night=self._night(), earlier=self.earlier is not None
        )
        self.ask = order.ask
        if self._message_stays and order.do is not Do.NOTHING:
            self._message = _Message()
        if order.message:
            self.say(order.message)
        self._carry_out(order)
        if not self.done:
            self.refresh(urgent=True)

    def say(self, text: str, *, stays: bool = False) -> None:
        """``stays``: until the next order, else for ``MESSAGE_S``."""
        self._message = _Message(text, math.inf if stays else self._clock() + MESSAGE_S)

    def _carry_out(self, order: Order) -> None:
        if self._updater is not None and order.do not in (Do.NOTHING, Do.WAR):
            self._updater.user_acted(leaving=order.do is Do.LEAVE)
        if order.do is Do.START and order.mode is not None:
            self._start(order.mode)
        elif order.do is Do.WAR:
            self._open_war()
        elif order.do is Do.GO_ON:
            self._go_on()
        elif order.do is Do.FIX_SCREEN:
            self._launch(self._runs.fix_screen)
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

    def _open_war(self) -> None:
        if self.desk is None:
            self.say("Im Probelauf gibt es den Clankrieg nicht.")
            return
        drops = dropped(self.view, self.next_mode)
        said = self.desk.open(self.view)
        if self.desk.page is not None and self.desk.at_work:
            self.desk.page.drops = drops
        if not self.desk.beside:  # else the bot, its stop and what follows it stay as they are
            self._took_over()
            self.say(said)

    def _go_on(self) -> None:
        """The run of before the clan war; on offer until a bot goes on (``ClanDesk.tick``)."""
        if (earlier := self.earlier) is not None:
            self._launch(lambda: self._runs.start_again(earlier))

    def _start(self, mode: Mode) -> None:
        self._launch(lambda: self._runs.start(mode))

    def _launch(self, start: Callable[[], None]) -> None:
        try:
            start()
        except (BotError, OSError) as exc:
            log.error(format_event("panel_start_failed", error=error_text(exc)))
            self.say("Der Bot konnte nicht gestartet werden (siehe logs/panel.log).")


def run_panel(panel: Panel, painter: Painter, wait: Callable[[float], Event | None]) -> None:
    painter.open()
    event: Event | None = None
    try:
        while not panel.done:
            try:
                # An event has painted already. Waiting at once keeps the time short in which
                # a click can meet other rows than the user saw (``MOVED_GUARD_S``).
                if event is None:
                    panel.refresh()
                event = None if panel.done else wait(REFRESH_S)
            except KeyboardInterrupt:
                event = CTRL_C
            if event is not None:
                panel.event(event)
    finally:
        try:
            if panel.desk is not None:
                panel.desk.close()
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
    except (OSError, ValueError):  # also a file that is no text
        return False


class NightSwitch:
    """Whether the config allows the night village. The window asks every second, so a
    config that cannot be read is written down once."""

    def __init__(self, path: Path | None) -> None:
        self._path = path
        self._said = ""

    def __call__(self) -> bool:
        try:
            allowed, error = night_config(self._path).enabled, ""
        except BotError as exc:
            allowed, error = False, error_text(exc)
        if error and error != self._said:
            log.warning(format_event("panel_night_config", error=error))
        self._said = error
        return allowed


def resume(panel: Panel, runs: Runs, directory: Path) -> None:
    """After an update: the kind of run that was stopped for it goes on by itself, but never
    over a ranked battle that may still go on."""
    earlier = take_resume(directory, time.time())
    view = runs.look()
    if earlier is None or view.status is not RunStatus.STOPPED or view.cut_off:
        return
    try:
        runs.start_again(earlier)
    except (BotError, OSError) as exc:
        log.warning(format_event("update_resume_failed", error=error_text(exc)))
        panel.say("Neue Version. Bitte den Bot noch einmal starten.")
        return
    panel.say("Der Bot ist auf dem neuesten Stand und läuft weiter.")


def build_panel(
    args: argparse.Namespace, config: Config, runner: Runner, painter: Painter,
    mouse: Callable[[bool], bool] = lambda _on: False,
    *, status: Status | None = None, days: int = 0,
    castle: Callable[[], bool | None] = lambda: None,
) -> tuple[Panel, Runs, Updater | None]:  # fmt: skip
    """The panel of this project folder. Raises nothing that a missing file could cause.
    ``days``: the log is read from so many days before today on. ``castle``: see ``Runs``."""
    directory = config.logging.dir
    runs = Runs(
        directory, config.root, runner, config_path=args.config, dry_run=args.dry_run,
        army=_army_enabled(config), castle=castle,
        tidy=lambda: minimize_lost_window(config) if config.bot.backend == "window" else None,
    )  # fmt: skip
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    midnight -= days * 86400
    state = read_state(directory)
    tail = LogTail(
        directory / LOG_FILE_NAME, midnight if state is None else min(midnight, state.since)
    )
    capacity = {name: config.farm.capacity(name) for name in STORAGE_NAMES}

    def learned() -> dict[str, int]:
        if not config.bot.detect_account:
            return {}
        account = load_account(directory)
        return {name: getattr(account, name) for name, size in capacity.items() if not size}

    updater = make_updater(runs, directory, config.root)
    desk = (
        None
        if args.dry_run
        else ClanDesk(
            runs, directory, mouse=mouse, attack=war_config(args.config, root=config.root).attack
        )
    )
    panel = Panel(
        runs, tail, painter, capacity=capacity, night=NightSwitch(args.config),
        desk=desk, updater=updater, learned=learned, status=status,
    )  # fmt: skip
    return panel, runs, updater


def cmd_panel(args: argparse.Namespace, config: Config, runner: Runner) -> int:
    """The panel in the terminal (``--terminal``, ``--plain``)."""
    if sys.platform != "win32" or not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise InputError("cocbot panel --terminal needs a console window of Windows")
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # type: ignore[union-attr]
    plain = args.plain or not _ansi_ready()
    painter: Painter = PlainPainter(sys.stdout) if plain else AnsiPainter(sys.stdout)
    # The only reader of this console: beside another one keys and clicks would get lost.
    source = open_input(sys.stdout, lambda: WindowsKeys().wait)
    # A printed page (plain) moves away under its clicks.
    mouse = (lambda _on: False) if plain else source.mouse
    panel, runs, updater = build_panel(args, config, runner, painter, mouse)
    print("Einen Moment, das Protokoll wird gelesen ...")
    if updater is not None:
        resume(panel, runs, config.logging.dir)
        updater.watch()
    try:
        run_panel(panel, painter, source.wait)
    finally:
        source.close()
    if panel.updating:
        print("Eine neue Version ist da. Einen Moment ...")
        return EXIT_UPDATE
    print(farewell(panel.view, stopped=panel.earlier is not None))
    return 0
