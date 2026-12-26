"""What a key does in the panel. Pure: the panel carries out the returned order."""

from dataclasses import dataclass
from enum import Enum

from cocbot.control_files import ControlAction
from cocbot.panel_run import Mode, RunStatus, RunView

ESC = "\x1b"
CTRL_C = "\x03"


class Ask(Enum):
    """The question the panel waits for an answer to."""

    NONE = "none"
    # Leave the panel: does the bot go on?
    LEAVE = "leave"
    # Leave the panel while a job of the clan war still goes home?
    LEAVE_WAR = "leave_war"
    # The bot does not react: end its process?
    HARD_STOP = "hard_stop"
    # Real ranked battles: all that are left, or one?
    RANKED = "ranked"


class Do(Enum):
    NOTHING = "nothing"
    START = "start"
    # Stop cleanly, then start the other mode.
    SWITCH = "switch"
    PAUSE = "pause"
    RESUME = "resume"
    STOP = "stop"
    LEAVE = "leave"
    STOP_AND_LEAVE = "stop_and_leave"
    # Leave, and the bot goes on: a pause or a stop that was ordered is taken back.
    GO_ON_AND_LEAVE = "go_on_and_leave"
    # Do not start the mode that was to follow a stop.
    FORGET_SWITCH = "forget_switch"
    HARD_STOP = "hard_stop"
    # Open the enemy page of the clan war; it stops a run itself.
    WAR = "war"
    # Start the run again that was stopped for the clan war.
    GO_ON = "go_on"
    # Start the game anew in the shape the bot reads, then the same kind of run again.
    FIX_SCREEN = "fix_screen"


@dataclass(frozen=True)
class Order:
    do: Do = Do.NOTHING
    mode: Mode | None = None
    ask: Ask = Ask.NONE
    message: str = ""


_FOREIGN = (
    "Ein anderer cocbot-Befehl oder ein Bot ohne Steuerung benutzt das Spiel. "
    "Bitte zuerst dort mit Strg+C stoppen."
)
# The answers to ``Ask.RANKED``.
RANKED_ANSWERS = {"a": Mode.RANKED, "e": Mode.RANKED_ONE}
_IN_WAR = "Der Clankrieg ist noch offen: bitte zuerst dort aufhören."
_NIGHT_OFF = "Nachtwelt ist in der config ausgeschaltet ([night] enabled = false)."


def press(key: str, ask: Ask, view: RunView, *, night: bool = True, earlier: bool = False) -> Order:
    """The order for ``key`` while ``ask`` is open and ``view`` is what goes on. ``night``:
    the config allows the night village. ``earlier``: a run was stopped for the clan war."""
    key = key.lower()
    if ask is Ask.LEAVE:
        return _leaving(key, view)
    if ask is Ask.LEAVE_WAR:
        if key in ("j", CTRL_C):
            return Order(Do.LEAVE)
        return Order() if key in ("n", ESC) else Order(ask=ask)
    if ask is Ask.HARD_STOP:
        if key == "j" and view.overdue:
            return Order(Do.HARD_STOP)
        if key in ("n", ESC, CTRL_C) or not view.overdue:
            return Order(message="Gut, ich warte weiter.")
        return Order(ask=ask)
    if ask is Ask.RANKED:
        if key in RANKED_ANSWERS:
            return _mode(RANKED_ANSWERS[key], view)
        return Order() if key in ("n", ESC, CTRL_C) else Order(ask=ask)
    if key in ("q", CTRL_C):
        if view.status in (RunStatus.STOPPED, RunStatus.FOREIGN):
            return Order(Do.LEAVE)
        # There is no bot to go on: the job was asked to stop, or ends by itself.
        return Order(ask=Ask.LEAVE_WAR if view.mode is Mode.WAR else Ask.LEAVE)
    if key == "w" and earlier and view.status is RunStatus.STOPPED:
        return Order(Do.GO_ON, message="Der Bot läuft gleich weiter.")
    if key == "f" and view.wrong_shape:
        return Order(
            Do.FIX_SCREEN,
            message="Das Spiel startet neu, der Bildschirm flackert etwa 20 Sekunden lang.",
        )
    for mode in Mode:
        if key == mode.key:
            if mode.night and not night:
                return Order(message=_NIGHT_OFF)
            if mode is Mode.WAR:
                return _war(view)
            order = _mode(mode, view)
            if mode.ranked and order.do in (Do.START, Do.SWITCH):
                return Order(ask=Ask.RANKED)  # they count for the league: never by one key
            return order
    if key == "p":
        return _pause(view)
    if key == "s":
        return _stop(view)
    if key == "h" and view.overdue:
        return Order(ask=Ask.HARD_STOP)
    return Order()


def _leaving(key: str, view: RunView) -> Order:
    if key == CTRL_C:
        return Order(Do.LEAVE)
    if key == "j":
        held = view.status is RunStatus.PAUSED or view.waiting is not None
        # A job of the clan war is never told to go on: it was asked to go home.
        resume = view.controllable and held and view.mode is not Mode.WAR
        return Order(Do.GO_ON_AND_LEAVE if resume else Do.LEAVE)
    if key == "n":
        if view.controllable:
            return Order(Do.STOP_AND_LEAVE)
        return Order(message="Der Bot startet noch: bitte gleich noch einmal.")
    return Order() if key == ESC else Order(ask=Ask.LEAVE)


def _war(view: RunView) -> Order:
    if view.status is RunStatus.FOREIGN:
        return Order(message=_FOREIGN)
    if view.mode is Mode.WAR:
        return Order(message="Der Clankrieg hört gerade auf: bitte kurz warten.")
    if view.status is not RunStatus.STOPPED and not view.controllable:
        return Order(message="Der Bot startet gerade: bitte kurz warten.")
    return Order(Do.WAR)


def _mode(mode: Mode, view: RunView) -> Order:
    if view.status is RunStatus.STOPPED:
        return Order(Do.START, mode, message=f"{mode.title} wird gestartet.")
    if view.status is RunStatus.FOREIGN:
        return Order(message=_FOREIGN)
    if not view.controllable:
        return Order(message="Der Bot startet gerade: bitte kurz warten.")
    if view.mode is Mode.WAR and view.waiting is not ControlAction.STOP:
        return Order(message=_IN_WAR)  # never beside it; one that is ending is waited for
    # One ranked run is not changed into the other: the attacks of both would add up.
    same = view.mode is mode or (mode.ranked and view.mode is not None and view.mode.ranked)
    if not same or view.old_night or view.waiting is ControlAction.STOP:
        return Order(
            Do.SWITCH, mode, message=f"Der Bot macht noch fertig, dann startet {mode.title}."
        )
    if view.status is RunStatus.PAUSED or view.waiting is ControlAction.PAUSE:
        return Order(Do.RESUME, message="Weiter geht's.")
    return Order(message=f"{mode.title} läuft schon.")


def _pause(view: RunView) -> Order:
    if view.status is RunStatus.FOREIGN:
        return Order(message=_FOREIGN)
    if not view.controllable:
        return Order(message="Es läuft kein Bot, den man anhalten kann.")
    if view.mode is Mode.WAR:
        return Order(message="Beim Clankrieg gibt es keine Pause, nur [S] stoppen.")
    if view.waiting is ControlAction.STOP:
        return Order(Do.RESUME, message="Der Stopp ist zurückgenommen.")
    paused = view.status is RunStatus.PAUSED and view.waiting is not ControlAction.RESUME
    if paused or view.waiting is ControlAction.PAUSE:
        return Order(Do.RESUME, message="Weiter geht's.")
    return Order(Do.PAUSE, message="Der Bot macht noch fertig, dann ist Pause.")


def _stop(view: RunView) -> Order:
    if view.status is RunStatus.FOREIGN:
        return Order(message=_FOREIGN)
    if not view.controllable:
        return Order(Do.FORGET_SWITCH, message="Es läuft kein Bot, den man stoppen kann.")
    return Order(Do.STOP, message="Der Bot macht noch fertig, dann stoppt er.")
