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
    # The bot does not react: end its process?
    HARD_STOP = "hard_stop"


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
_LATER = {"3": "Clankrieg kommt noch."}
_NIGHT_OFF = "Nachtwelt ist in der config ausgeschaltet ([night] enabled = false)."


def press(key: str, ask: Ask, view: RunView, *, night: bool = True) -> Order:
    """The order for ``key`` while ``ask`` is open and ``view`` is what goes on. ``night``:
    the config allows the night village."""
    key = key.lower()
    if ask is Ask.LEAVE:
        return _leaving(key, view)
    if ask is Ask.HARD_STOP:
        if key == "j" and view.overdue:
            return Order(Do.HARD_STOP)
        if key in ("n", ESC, CTRL_C) or not view.overdue:
            return Order(message="Gut, ich warte weiter.")
        return Order(ask=ask)
    if key in ("q", CTRL_C):
        if view.status in (RunStatus.STOPPED, RunStatus.FOREIGN):
            return Order(Do.LEAVE)
        return Order(ask=Ask.LEAVE)
    if key in _LATER:
        return Order(message=_LATER[key])
    for mode in Mode:
        if key == mode.key:
            if mode is Mode.NIGHT and not night:
                return Order(message=_NIGHT_OFF)
            return _mode(mode, view)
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
        return Order(Do.GO_ON_AND_LEAVE if view.controllable and held else Do.LEAVE)
    if key == "n":
        if view.controllable:
            return Order(Do.STOP_AND_LEAVE)
        return Order(message="Der Bot startet noch: bitte gleich noch einmal.")
    return Order() if key == ESC else Order(ask=Ask.LEAVE)


def _mode(mode: Mode, view: RunView) -> Order:
    if view.status is RunStatus.STOPPED:
        return Order(Do.START, mode, message=f"{mode.title} wird gestartet.")
    if view.status is RunStatus.FOREIGN:
        return Order(message=_FOREIGN)
    if not view.controllable:
        return Order(message="Der Bot startet gerade: bitte kurz warten.")
    if view.mode is not mode or view.waiting is ControlAction.STOP:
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
