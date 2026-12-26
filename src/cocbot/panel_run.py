"""The run behind the panel: which one goes on, starting one, asking it to pause or stop.

The panel never sends anything to the game. A run is a ``cocbot run`` process, or a job of
``cocbot war`` for the enemy page (``panel_clan``); that one is going on is known from the
input lock (it is gone when the process ends, however it ends), who it is from its state file
(``control_files``).
"""

import logging
import os
import signal
import sys
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from cocbot import control_files as files
from cocbot.control_files import (
    FIX_SCREEN,
    ONCE_REASON,
    RUN_SWITCHES,
    WAR_REASON,
    ControlAction,
    Phase,
    RunState,
)
from cocbot.errors import BotError
from cocbot.events import error_text, format_event
from cocbot.lock import is_held
from cocbot.panel_ranked import CLEAN, CUT_OFF, OVER_S, ended, in_battle, is_ranked, status_of
from cocbot.proc import Child, Runner, is_alive, start_detached
from cocbot.ranked_status import RankedStatus

log = logging.getLogger("cocbot.panel")

OUTPUT_FILE = "panel_run.log"  # What a run started here prints, start-up errors above all.
# A stop request without an answer for so long: the user may end the process. Longer than
# the longest round (about 8 minutes) and ``control.GRACE_S`` together.
HARD_STOP_S = 900.0
# The lock without a run's state for so long: it is another command, or an older bot.
FOREIGN_AFTER_S = 5.0
_QUERY_S = 20.0

# How runs end that the window has a banner for (``app_text``).
WRONG_SHAPE = (
    "beendet: Das Bild des Spiels hat nicht das Format 16:10, das der Bot braucht. [F] richtet "
    "das: Das Spiel startet neu und der Bildschirm flackert etwa 20 Sekunden lang, auch wenn der "
    "Bot das Spiel später neu starten muss"
)
NO_MODE = (
    "beendet: Dieser Bildschirm kennt keine Größe im Format 16:10, wie 1920x1200 oder 1680x1050. "
    "Der Bot braucht einen anderen Bildschirm, im Querformat"
)
NOT_FIXED = (
    "beendet: Das Bild des Spiels liess sich nicht auf das Format 16:10 bringen. Bitte den Bot "
    "noch einmal starten"
)
TOO_OFTEN = (
    "beendet: Das Spiel musste zu oft neu gestartet werden, dabei hat jedes Mal der Bildschirm "
    "geflackert. Bitte ins Spiel schauen und den Bot dann neu starten"
)
SCREEN_BUSY = (
    "beendet: Der Bildschirm liess sich nicht umstellen, meist wegen eines Programms im Vollbild. "
    "Bitte dieses Programm schließen, oder die Größe in den Anzeigeeinstellungen von Windows noch "
    "einmal wählen. Dann den Bot neu starten"
)
NOT_BACK = (
    "beendet: Die Größe des Bildschirms liess sich nicht zurückstellen. Bitte in den "
    "Anzeigeeinstellungen von Windows selbst wählen"
)
SHAPE_READY = "fertig: Das Spiel hat jetzt das richtige Format"


class Mode(Enum):
    """The modes of the panel: menu key, title, and whether the home village attacks."""

    CARE = ("1", "Betreuen", False)
    FARM = ("2", "Farmen", True)
    # Care at home, and one trip with battles in the night village after the other.
    NIGHT = ("4", "Nachtwelt", False)
    # Both in one run, which takes the boat in the breaks (``night_pace``).
    BOTH = ("5", "Farmen + Nachtwelt", True)
    # Exactly one attack, then the run ends by itself.
    SINGLE = ("6", "Einzelangriff", True)
    NIGHT_SINGLE = ("7", "Nachtangriff", False)
    # Every ranked attack that is left, or exactly one. One key, which asks first.
    RANKED = ("8", "Gewertet (alle)", True)
    RANKED_ONE = ("8", "Gewertet (nur einer)", True)
    # No ``cocbot run``: the enemy page with its short jobs (``Runs.start_war``).
    WAR = ("3", "Clankrieg", False)

    def __init__(self, key: str, title: str, attack: bool) -> None:
        self.key = key
        self.title = title
        self.attack = attack

    @property
    def night(self) -> bool:
        """Only when the config allows the night village."""
        return self in (Mode.NIGHT, Mode.BOTH, Mode.NIGHT_SINGLE)

    @property
    def ranked(self) -> bool:
        return self in (Mode.RANKED, Mode.RANKED_ONE)

    @classmethod
    def of(cls, flags: Collection[str]) -> "Mode":
        """The mode of a ``cocbot run`` with these arguments, also of one not started here."""
        attack, night = "--attack" in flags, "--night" in flags
        if "--ranked" in flags:
            return cls.RANKED_ONE if "--once" in flags else cls.RANKED
        if "--once" in flags:
            return cls.SINGLE if attack else cls.NIGHT_SINGLE
        if night:
            return cls.BOTH if attack else cls.NIGHT
        return cls.FARM if attack else cls.CARE

    def flags(self, *, army: bool) -> tuple[str, ...]:
        """The arguments of ``cocbot run``. Collecting, obstacles, equipment and the
        apprentice need none: their own ``enabled`` switches them on in every run. The army
        is chosen for attacks only (it opens the attack menu), and only when
        ``config/army.toml`` allows it: ``cocbot run --army`` refuses to start otherwise."""
        if self is Mode.WAR:
            raise ValueError("the clan war is no kind of cocbot run")
        fighters = ("--army",) if army else ()
        if self.ranked:
            return ("--ranked", *(("--once",) if self is Mode.RANKED_ONE else ()), *fighters)
        # A single attack comes first: no upgrades, no research, no potions.
        if self is Mode.SINGLE:
            return ("--attack", "--once", *fighters)
        if self is Mode.NIGHT_SINGLE:
            return ("--night", "--once")
        care = ("--upgrade", "--items", "--research")
        night = ("--night", "--night-farm") if self.night else ()
        if not self.attack:
            return (*care, *night)
        return ("--attack", *care, *fighters, *night)


@dataclass(frozen=True)
class Earlier:
    """The kind of a run that was stopped for the clan war, to start the same again."""

    flags: tuple[str, ...]
    dry_run: bool
    title: str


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
    # Its trips to the night village are those of before ``--night-farm``: ``mode`` says where
    # it plays, but it is not what the card of that mode starts today.
    old_night: bool = False
    # Of a run of ranked battles, also after its end.
    ranked: RankedStatus | None = None

    @property
    def controllable(self) -> bool:
        return self.pid is not None

    @property
    def hard_stop_s(self) -> float:
        # A ranked battle that has begun gets the time it may take.
        return OVER_S if self.ranked is not None and in_battle(self.ranked) else HARD_STOP_S

    @property
    def overdue(self) -> bool:
        return self.waiting is ControlAction.STOP and self.waiting_s >= self.hard_stop_s

    @property
    def wrong_shape(self) -> bool:
        """``Runs.fix_screen`` is what helps now."""
        return self.status is RunStatus.STOPPED and self.ended == WRONG_SHAPE

    @property
    def cut_off(self) -> bool:
        """A ranked battle may still go on."""
        return self.ended in CUT_OFF

    def lets_start(self, mode: Mode) -> bool:
        """Whether ``mode`` may follow by itself on the run that has ended. Nothing does on a
        ranked battle that may still go on, and ranked battles only on an orderly end."""
        return not self.cut_off and (not mode.ranked or self.ended in _ORDERLY)


# Errors a user meets now and then, by the name of their class.
_ERRORS = {
    "WatchdogGaveUp": "aufgegeben: das Spiel kam nicht wieder in Gang, bitte nachsehen",
    "SessionLocked": "beendet, weil Windows gesperrt war",
    "WindowMinimized": "beendet, weil das Spielfenster minimiert war",
    "WrongResolutionError": "beendet: Das Fenster des Spiels hat keine Größe, die der Bot lesen "
    "kann. Bitte das Spiel schließen und neu starten",
    "WrongShapeError": WRONG_SHAPE,
    "NoScreenModeError": NO_MODE,
    "ScreenFixError": NOT_FIXED,
    "ScreenChangesError": TOO_OFTEN,
    "ScreenBusyError": SCREEN_BUSY,
    "ScreenNotRestoredError": NOT_BACK,
}


# How a job of the clan war ended, by its ``WarStatus``.
_WAR_ENDS = {
    "done": "Clankrieg: fertig",
    "no_button": "Clankrieg: im Dorf ist kein Knopf dafür",
    "unreadable": "Clankrieg: Bild nicht sicher erkannt",
    "skipped": "Clankrieg: im Spiel war ein Fenster offen",
    "stopped": "Clankrieg: gestoppt",
    "stuck": "Clankrieg: kein Heimweg gefunden, bitte ins Spiel schauen",
}

# How a run of a single attack ended (``control_files.ONCE_ENDS``).
_ONCE_ENDS = {
    "done": "fertig: Der eine Angriff ist gemacht",
    "no_battle": "beendet: Es kam kein Angriff zustande, es wurde nicht gekämpft",
    "interrupted": "beendet: Der Angriff wurde unterbrochen. Bitte kurz ins Spiel schauen",
    "limit": "beendet: Für heute sind in der Nachtwelt alle erlaubten Angriffe gemacht",
}

_KNOWN_ENDS = {
    "control": "sauber gestoppt",
    "interrupt": "mit Strg+C gestoppt",
    "max_ticks": "fertig (Anzahl Runden erreicht)",
}
_ORDERLY = (
    _KNOWN_ENDS["control"], _KNOWN_ENDS["max_ticks"], _WAR_ENDS["done"], _WAR_ENDS["stopped"],
    _ONCE_ENDS["done"], _ONCE_ENDS["no_battle"], _ONCE_ENDS["limit"], *CLEAN,
)  # fmt: skip


def _ended(state: RunState | None, ranked: RankedStatus | None = None) -> str:
    if state is None:
        return ""
    if words := ended(state, ranked):
        return words
    if state.phase is not Phase.STOPPED:
        return "unerwartet beendet: abgestürzt oder von außen geschlossen"
    if state.war and state.reason.startswith(WAR_REASON):
        end = state.reason.removeprefix(WAR_REASON)
        return _WAR_ENDS.get(end, "Clankrieg: abgebrochen, Näheres steht im Protokoll")
    if state.reason.startswith(ONCE_REASON):
        end = state.reason.removeprefix(ONCE_REASON)
        return _ONCE_ENDS.get(end, _ONCE_ENDS["interrupted"])
    if state.reason in _KNOWN_ENDS:
        return _KNOWN_ENDS[state.reason]
    error = state.reason.partition(":")[0]
    return _ERRORS.get(error, f"mit einem Fehler beendet: {state.reason}")


def _kind(state: RunState) -> set[str]:
    """The switches that make up the mode; an older bot does not write its ``args``."""
    kind = {"--once", "--ranked"} & set((state.args or "").split())
    if state.attack:
        kind.add("--attack")
    if state.night:
        kind.add("--night")
    return kind


def _old_night(flags: Collection[str]) -> bool:
    return "--night" in flags and not {"--night-farm", "--once"} & set(flags)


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
        tidy: Callable[[], None] = lambda: None,
        alive: Callable[[int], bool] = is_alive,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._directory = directory
        self._root = root
        self._run_command = run_command
        self._config_path = config_path
        self.dry_run = dry_run
        self._army = army
        self._spawn = spawn
        self._held = held
        self._end = end
        self._tidy = tidy  # after a hard stop: what the run could not put back itself
        self._alive = alive
        self._clock = clock
        self._child: Child | None = None
        # None: it is no run, it only brings the game into the right shape.
        self._child_mode: Mode | None = None
        # The user has allowed to change the screen for a start of the game (``fix_screen``).
        self._fix = False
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
            return RunView(RunStatus.STARTING, self._child_mode, self.dry_run, self._child_since)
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
        if self._child is not None and self._child_mode is None and not ours:
            return RunView(RunStatus.STOPPED, ended=SHAPE_READY)
        ranked = None if state is None else status_of(self._directory, state)
        return RunView(RunStatus.STOPPED, ended=_ended(state, ranked), ranked=ranked)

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
        mode = Mode.WAR if state.war else Mode.of(_kind(state))
        old = not state.war and _old_night(_kind(state) | set((state.args or "").split()))
        return RunView(status, mode, state.dry_run, state.since, state.pid, waiting, heard, waited,
                       old_night=old, ranked=status_of(self._directory, state))  # fmt: skip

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
        dry = ("--dry-run",) if self.dry_run else ()
        self._launch(mode, ("run", *mode.flags(army=self._army), *dry))

    def start_war(self, *job: str) -> float:
        """Start ``cocbot war`` with ``job``; returns when. Raises like ``start``."""
        self._launch(Mode.WAR, ("war", *job))
        return self._child_since

    def earlier(self) -> Earlier | None:
        """What kind of run goes on now; None when it is none, or a job of the clan war. Also
        None for a single attack and for ranked battles: started again they would attack by
        themselves."""
        state = files.read_state(self._directory)
        if state is None or state.war or not self._goes_on(state):
            return None
        if is_ranked(state) or "--once" in (state.args or "").split():
            return None
        flags = None if state.args is None else tuple(state.args.split())
        if flags is None or not set(flags) <= set(RUN_SWITCHES):
            # An older bot says only this much; the rest as the panel starts its own runs.
            flags = (Mode.FARM if state.attack else Mode.CARE).flags(army=self._army)
            flags += ("--night",) if state.night else ()
        return Earlier(flags, state.dry_run, Mode.of(_kind(state)).title)

    def start_again(self, earlier: Earlier) -> None:
        """Start the run of before; one from before ``--night-farm`` gets that switch, as its
        mode has it today. Raises like ``start``."""
        mode = Mode.of(earlier.flags)
        farm = ("--night-farm",) if _old_night(earlier.flags) else ()
        dry = ("--dry-run",) if earlier.dry_run or self.dry_run else ()
        self._launch(mode, ("run", *earlier.flags, *farm, *dry))

    def fix_screen(self) -> None:
        """The last run ended because of the shape of the game picture: start the same kind
        of run again, and it may change the screen for a moment. After a job of the clan war
        only the game is started anew, and after a single attack or ranked battles too: one may
        have been fought, and the user can start another himself. Raises like ``start``."""
        self._fix = True
        state = files.read_state(self._directory)
        flags = None if state is None or state.args is None else tuple(state.args.split())
        known = flags is not None and set(flags) <= set(RUN_SWITCHES) - {"--once", "--ranked"}
        if state is None or state.war or flags is None or not known:
            self._launch(None, ("start", FIX_SCREEN))
        else:
            self.start_again(Earlier(flags, state.dry_run, ""))

    def _launch(self, mode: Mode | None, command: tuple[str, ...]) -> None:
        if command[0] == "run":
            # Asked once: a game that has to be started anew later gets the same shape.
            self._fix = self._fix or FIX_SCREEN in command
            if self._fix and FIX_SCREEN not in command:
                command += (FIX_SCREEN,)
        # Quiet: its log lines are in the bot's log, which is rotated; its output is not.
        argv = [sys.executable, "-m", "cocbot", "--quiet"]
        if self._config_path is not None:
            argv += ["--config", str(self._config_path.resolve())]
        argv += command
        self._child_since = self._clock()
        self._child = self._spawn(argv, self._root, self._directory / OUTPUT_FILE)
        self._child_mode = mode
        log.info(
            format_event(
                "panel_start",
                mode="none" if mode is None else mode.name.lower(),
                pid=self._child.pid,
                args=argv[3:],
            )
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
        """End the process ``pid`` at once, if it (still) is a run or a job of the clan war.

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
        try:
            self._tidy()
        except BotError as exc:
            log.warning(format_event("panel_tidy_failed", error=error_text(exc)))
        return True

    def _is_run(self, pid: int) -> bool:
        query = f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"
        argv = ["powershell", "-NoProfile", "-NonInteractive", "-Command", query]
        try:
            result = self._run_command(argv, _QUERY_S)
        except BotError:
            return False
        words = result.stdout.decode("utf-8", "replace").replace('"', " ").split()
        job = "war" in words and ("--list" in words or "--target" in words)
        job = job or ("war-plan" in words and "--member" in words and "--enemy" in words)
        return ("run" in words or job) and any("cocbot" in word for word in words)
