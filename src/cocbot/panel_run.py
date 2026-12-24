"""The run behind the panel: which one goes on, starting one, asking it to pause or stop.

The panel never sends anything to the game. A run is a ``cocbot run`` process; that one is
going on is known from the input lock (it is gone when the process ends, however it ends),
who it is from the run's state file (``control_files``).
"""

import logging
import os
import signal
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from cocbot import control_files as files
from cocbot.control_files import ControlAction, Phase, RunState
from cocbot.errors import BotError
from cocbot.events import error_text, format_event
from cocbot.lock import is_held
from cocbot.proc import Child, Runner, is_alive, start_detached

log = logging.getLogger("cocbot.panel")

# What a run started here prints (its start-up errors, above all).
OUTPUT_FILE = "panel_run.log"
# A stop request without an answer for so long: the user may end the process. Longer than
# the longest round (about 8 minutes) and ``control.GRACE_S`` together.
HARD_STOP_S = 900.0
# The lock without a run's state for so long: it is another command, or an older bot.
FOREIGN_AFTER_S = 5.0
_QUERY_S = 20.0


class Mode(Enum):
    """The modes of the panel: menu key, title, and whether the home village attacks."""

    CARE = ("1", "Betreuen", False)
    FARM = ("2", "Farmen", True)
    # Care at home, and the trips to the night village with their own battles.
    NIGHT = ("4", "Nachtwelt", False)

    def __init__(self, key: str, title: str, attack: bool) -> None:
        self.key = key
        self.title = title
        self.attack = attack

    def flags(self, *, army: bool) -> tuple[str, ...]:
        """The arguments of ``cocbot run``. Collecting, obstacles, equipment and the
        apprentice need none: their own ``enabled`` switches them on in every run. The army
        is chosen for attacks only (it opens the attack menu), and only when
        ``config/army.toml`` allows it: ``cocbot run --army`` refuses to start otherwise."""
        care = ("--upgrade", "--items", "--research")
        if self is Mode.NIGHT:
            return (*care, "--night")
        if not self.attack:
            return care
        return ("--attack", *care, *(("--army",) if army else ()))


class RunStatus(Enum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    PAUSED = "paused"
    # Another cocbot command, or a run of a version without this control, has the game.
    FOREIGN = "foreign"


@dataclass(frozen=True)
class RunView:
    """What the panel shows and decides by. Times are seconds since the epoch."""

    status: RunStatus
    # None: unknown or no run.
    mode: Mode | None = None
    dry_run: bool = False
    since: float | None = None
    pid: int | None = None
    # The request the run has not carried out yet, and whether it has read it.
    waiting: ControlAction | None = None
    heard: bool = False
    waiting_s: float = 0.0
    # Why the last run ended, for the user ("" when nothing is known).
    ended: str = ""

    @property
    def controllable(self) -> bool:
        return self.pid is not None

    @property
    def overdue(self) -> bool:
        return self.waiting is ControlAction.STOP and self.waiting_s >= HARD_STOP_S


# Errors a user meets now and then, by the name of their class.
_ERRORS = {
    "WatchdogGaveUp": "aufgegeben: das Spiel kam nicht wieder in Gang, bitte nachsehen",
    "SessionLocked": "beendet, weil Windows gesperrt war",
    "WindowMinimized": "beendet, weil das Spielfenster minimiert war",
}


def _ended(state: RunState | None) -> str:
    if state is None:
        return ""
    if state.phase is not Phase.STOPPED:
        return "unerwartet beendet: abgestürzt oder von außen geschlossen"
    known = {
        "control": "sauber gestoppt",
        "interrupt": "mit Strg+C gestoppt",
        "max_ticks": "fertig (Anzahl Runden erreicht)",
    }
    if state.reason in known:
        return known[state.reason]
    error = state.reason.partition(":")[0]
    return _ERRORS.get(error, f"mit einem Fehler beendet: {state.reason}")


class Runs:
    """Looks at, starts and controls the run of one project folder."""

    def __init__(
        self,
        directory: Path,
        root: Path,
        run_command: Runner,
        *,
        config_path: Path | None = None,
        dry_run: bool = False,
        army: bool = False,
        spawn: Callable[[list[str], Path, Path], Child] = start_detached,
        held: Callable[[Path], bool] = is_held,
        end: Callable[[int, int], None] = os.kill,
        alive: Callable[[int], bool] = is_alive,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._directory = directory
        self._root = root
        self._run_command = run_command
        self._config_path = config_path
        self._dry_run = dry_run
        self._army = army
        self._spawn = spawn
        self._held = held
        self._end = end
        self._alive = alive
        self._clock = clock
        self._child: Child | None = None
        self._child_mode: Mode | None = None
        self._child_since = 0.0
        self._foreign_since: float | None = None

    def look(self) -> RunView:
        now = self._clock()
        # The lock first: a run writes its last state before it gives the lock back.
        held = self._held(self._directory)
        state = files.read_state(self._directory)
        exit_code = None if self._child is None else self._child.poll()
        ours = state is not None and state.since >= self._child_since
        # Before the state: a run that was killed left its last one behind.
        if self._child is not None and exit_code is None and not ours:
            return RunView(RunStatus.STARTING, self._child_mode, self._dry_run, self._child_since)
        if held and state is not None and self._goes_on(state):
            self._foreign_since = None
            return self._own(state, now)
        if held:
            if self._foreign_since is None:
                self._foreign_since = now
            if now - self._foreign_since >= FOREIGN_AFTER_S:
                return RunView(RunStatus.FOREIGN)
            return RunView(RunStatus.STARTING)
        self._foreign_since = None
        if self._child is not None and exit_code and not ours:
            return RunView(RunStatus.STOPPED, ended=f"Start fehlgeschlagen: {self._last_output()}")
        return RunView(RunStatus.STOPPED, ended=_ended(state))

    def _goes_on(self, state: RunState) -> bool:
        """False for the state of a run that has ended, also of one that could not say so:
        the lock may be held by another command by now."""
        return state.phase is not Phase.STOPPED and self._alive(state.pid)

    def _own(self, state: RunState, now: float) -> RunView:
        status = {
            Phase.STARTING: RunStatus.STARTING,
            Phase.PAUSED: RunStatus.PAUSED,
        }.get(state.phase, RunStatus.RUNNING)
        waiting, heard, waited = None, False, 0.0
        request = files.read_request(self._directory)
        if request is not None and request.run_id == state.run_id:
            heard = request.id == state.request_id
            if not (heard and state.request_done):
                waiting, waited = request.action, max(0.0, now - request.at)
        mode = Mode.FARM if state.attack else Mode.CARE
        if state.night:
            mode = Mode.NIGHT
        return RunView(status, mode, state.dry_run, state.since, state.pid, waiting, heard, waited)

    def _last_output(self) -> str:
        """The error line of a run that did not get far."""
        try:
            raw = (self._directory / OUTPUT_FILE).read_bytes()[-4000:]
        except OSError:
            return "kein Grund bekannt"
        lines = [line.strip() for line in raw.decode("utf-8", "replace").splitlines()]
        lines = [line for line in lines if line]
        errors = [line for line in lines if line.startswith("error: ")]
        return (errors or lines or ["kein Grund bekannt"])[-1].removeprefix("error: ")

    def start(self, mode: Mode) -> None:
        """Start ``cocbot run`` in ``mode``. Raises ``BotError`` or ``OSError``."""
        # Quiet: its log lines are in the bot's log, which is rotated; its output is not.
        argv = [sys.executable, "-m", "cocbot", "--quiet"]
        if self._config_path is not None:
            argv += ["--config", str(self._config_path.resolve())]
        argv += ["run", *mode.flags(army=self._army)]
        if self._dry_run:
            argv.append("--dry-run")
        self._child_since = self._clock()
        self._child = self._spawn(argv, self._root, self._directory / OUTPUT_FILE)
        self._child_mode = mode
        log.info(
            format_event("panel_start", mode=mode.name.lower(), pid=self._child.pid, args=argv[3:])
        )

    def request(self, action: ControlAction) -> bool:
        """Ask the run that goes on now for ``action``; False when there is none."""
        state = files.read_state(self._directory)
        if state is None or not self._goes_on(state):
            return False
        request = files.write_request(self._directory, state.run_id, action, self._clock())
        log.info(format_event("panel_request", action=action.value, id=request.id))
        return True

    def hard_stop(self, pid: int) -> bool:
        """End the process ``pid`` at once, if it (still) is a ``cocbot run``.

        A process id is used again by Windows after its process has ended, so its command
        line is asked for first.
        """
        view = self.look()
        if view.pid != pid or not self._is_run(pid):
            log.warning(format_event("panel_hard_stop_refused", pid=pid))
            return False
        try:
            self._end(pid, signal.SIGTERM)
        except OSError as exc:
            log.warning(format_event("panel_hard_stop_failed", pid=pid, error=error_text(exc)))
            return False
        log.warning(format_event("panel_hard_stop", pid=pid))
        return True

    def _is_run(self, pid: int) -> bool:
        query = f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"
        argv = ["powershell", "-NoProfile", "-NonInteractive", "-Command", query]
        try:
            result = self._run_command(argv, _QUERY_S)
        except BotError:
            return False
        words = result.stdout.decode("utf-8", "replace").replace('"', " ").split()
        return "run" in words and any("cocbot" in word for word in words)
