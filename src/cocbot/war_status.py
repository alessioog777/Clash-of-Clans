"""Whether there is a clan war and whether this account is in it: the last thing seen.

``cocbot war`` writes ``<logs>/war_status.json`` whenever it has read a war map; the panel
shows it with its age, without opening the war. What was not read is ``unknown`` and is said as
such. "In the war" is never written yet: no picture shows what the map says then.
"""

import json
import logging
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path

from cocbot.control_files import write_json
from cocbot.events import error_text, format_event
from cocbot.war_look import WarLook, WarPhase

log = logging.getLogger("cocbot.war")

STATUS_FILE = "war_status.json"
VERSION = 1
_MAX_BYTES = 4096
# No phase of a war is longer than a day.
MAX_LEFT_S = 86400 + 3600
MAX_ATTACKS = 2
_DAY_S = 86400.0


class WarState(StrEnum):
    # The map says that the war has ended, and no other one has begun.
    NO_WAR = "no_war"
    PREPARATION = "preparation"
    BATTLE = "battle"
    UNKNOWN = "unknown"


class Part(StrEnum):
    # "War Spectator": not in the line-up, no attack is possible in this war.
    WATCHING = "watching"
    IN_WAR = "in_war"
    UNKNOWN = "unknown"


_STATES = {
    WarPhase.ENDED: WarState.NO_WAR,
    WarPhase.PREPARATION: WarState.PREPARATION,
    WarPhase.BATTLE: WarState.BATTLE,
}
GOING_ON = (WarState.PREPARATION, WarState.BATTLE)


@dataclass(frozen=True)
class WarNow:
    # When it was read (seconds since the epoch).
    at: float
    state: WarState = WarState.UNKNOWN
    part: Part = Part.UNKNOWN
    # Of this phase, when it was read.
    left_s: int | None = None
    # None: not shown, or not read. Always None for now.
    attacks_left: int | None = None

    def __post_init__(self) -> None:
        good = (
            type(self.at) in (int, float)
            and 0 < self.at < 1e11
            and isinstance(self.state, WarState)
            and isinstance(self.part, Part)
            and _int_or_none(self.left_s, MAX_LEFT_S)
            and _int_or_none(self.attacks_left, MAX_ATTACKS)
        )
        if not good:
            raise ValueError("war status")

    def left(self, now: float) -> float | None:
        """Seconds until the phase ends, by the clock; 0 when it should be over."""
        return None if self.left_s is None else max(0.0, self.left_s - (now - self.at))

    def watching(self, now: float) -> bool:
        """Whether this account can certainly not attack in the war that goes on right now. The
        line-up is fixed when a war begins, so it holds until the war ends."""
        if self.part is not Part.WATCHING or self.state not in GOING_ON:
            return False
        return self.left_s is not None and self._same_war(now)

    def _same_war(self, now: float) -> bool:
        """Whether the war that was seen can still go on."""
        # No phase is longer than a day, also when its time left was not read.
        left = _DAY_S if self.left_s is None else self.left_s
        # The Battle Day follows the Preparation Day of the same war.
        more = _DAY_S if self.state is WarState.PREPARATION else 0.0
        return 0 <= now - self.at < left + more

    def settled(self, now: float) -> "WarNow":
        """What of it still holds: the part belongs to one war, so it ends with it."""
        if self._same_war(now):
            return self
        return replace(self, part=Part.UNKNOWN, attacks_left=None)


def _int_or_none(value: object, high: int) -> bool:
    return value is None or (type(value) is int and 0 <= value <= high)


def war_now(own: WarLook | None, enemy: WarLook | None, at: float) -> WarNow | None:
    """What the maps of one visit say; None when no map was read."""
    looks = [look for look in (own, enemy) if look is not None and look.phase is not None]
    if not looks:
        return None
    states = {_STATES[look.phase] for look in looks if look.phase in _STATES}
    # Two maps that contradict each other prove nothing.
    state = states.pop() if len(states) == 1 else WarState.UNKNOWN
    if state is WarState.NO_WAR:
        return WarNow(at, state)
    watching = any(look.spectator for look in looks)
    # The later look comes last.
    left = [look.left_s for look in looks if look.left_s is not None]
    part = Part.WATCHING if watching else Part.UNKNOWN
    return WarNow(at, state, part, left[-1] if left else None)


def save_now(directory: Path, own: WarLook | None, enemy: WarLook | None, at: float) -> None:
    """Remember what was read; nothing is written, and the last one stays, when no map was. The
    file is for the eyes only, so a job does not fail over it."""
    seen = war_now(own, enemy, at)
    if seen is None:
        return
    log.info(format_event("war_status", state=seen.state.value, part=seen.part.value,
                          left_s="-" if seen.left_s is None else seen.left_s))  # fmt: skip
    try:
        write_json(directory / STATUS_FILE, {"version": VERSION, **asdict(seen)})
    except OSError as exc:
        log.warning(format_event("war_status_not_saved", error=error_text(exc)))


def read_now(directory: Path) -> WarNow | None:
    """The last status; None when there is none, or the file is not exactly as expected."""
    try:
        with (directory / STATUS_FILE).open("rb") as handle:
            raw = handle.read(_MAX_BYTES + 1)
        data = json.loads(raw.decode("utf-8")) if len(raw) <= _MAX_BYTES else None
        if not isinstance(data, dict) or data.pop("version", None) != VERSION:
            return None
        state, part = WarState(data.pop("state")), Part(data.pop("part"))
        return WarNow(state=state, part=part, **data)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return None


# -- in words --------------------------------------------------------------------------------
NOT_IN_WAR = "You are not in this war."
_PHASE_TEXT = {
    WarState.PREPARATION: ("Preparation day", "The battle day should have begun by now."),
    WarState.BATTLE: ("Battle day", "The war should be over by now."),
}


def span(seconds: float) -> str:
    """12 s, 4 min, 2 h 5 min, 3 days 4 h."""
    minutes = max(0, int(seconds)) // 60
    if not minutes:
        return f"{max(0, int(seconds))} s"
    hours, minutes = divmod(minutes, 60)
    if not hours:
        return f"{minutes} min"
    days, hours_left = divmod(hours, 24)
    if not days:
        return f"{hours} h {minutes} min"
    return f"{days} {'day' if days == 1 else 'days'} {hours_left} h"


def phase_text(war: WarNow, now: float) -> str:
    """ "Battle day, 23 h 12 min left"."""
    if war.state is WarState.NO_WAR:
        return "No war is running."
    if war.state not in _PHASE_TEXT:
        return "The bot could not read the phase of the war."
    name, over = _PHASE_TEXT[war.state]
    left = war.left(now)
    if left is None:
        return f"{name}, time left not read"
    return f"{name}, {span(left)} left" if left > 0 else over


def part_text(war: WarNow) -> str:
    if war.state is WarState.NO_WAR:
        return ""
    if war.part is Part.WATCHING:
        return NOT_IN_WAR
    if war.part is Part.IN_WAR:
        if war.attacks_left is None:
            return "You are in this war."
        return f"You are in this war. Attacks left: {war.attacks_left}"
    return "Not certain if you are in this war."


def status_text(war: WarNow | None, now: float) -> str:
    """Everything in one line, for a card or a menu: what was seen and how long ago."""
    if war is None:
        return "Clan war: not looked at yet."
    words = [phase_text(war, now).rstrip("."), part_text(war).rstrip(".")]
    return f"{'. '.join(word for word in words if word)}. Read {span(now - war.at)} ago."
