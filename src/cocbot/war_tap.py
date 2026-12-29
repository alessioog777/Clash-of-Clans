"""The only path from the clan war to ``device.tap`` and ``device.swipe``.

``KINDS`` holds every kind of tap there is, each with the band it must lie in and a budget per
visit; ``NO_TAP`` holds what gets no tap of any kind: "Start War!", "Attack!", "Scout",
"Replay", "War Results", "War Log", the chat and the buttons of the clan. Two of its areas
hold a button that may be used, and only the kinds of that button (``exempt``) get into them.
That the button is really there is the caller's look right before: the arrows stand where the
village has its shop, "Return Home" where it has "Battle". The one swipe has fixed ends. On a
dry-run device the first input is logged and the visit ends (``DryStop``).
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from cocbot.device import Device, sends_input
from cocbot.errors import BotError
from cocbot.geometry import Point, Region
from cocbot.rewards_tap import DryStop as DryStop
from cocbot.supervisor import format_event
from cocbot.war_layout import (
    BASE_TAPS,
    DETAILS_FORBIDDEN,
    FORBIDDEN,
    MAP_SWIPE,
    PANEL_FORBIDDEN,
    TEAM_SWIPE,
)

log = logging.getLogger("cocbot.war")

AFTER_TAP_S = 0.8
# A list of 50 enemies takes 13 swipes.
SWIPES = 20
SWIPE = "team_swipe"
# From the last of 50 bases to the first; one drag passes four to five of them.
MAP_SWIPES = 14
TO_TOP = "map_swipe"
NO_TAP: Mapping[str, Region] = {**FORBIDDEN, **DETAILS_FORBIDDEN, **PANEL_FORBIDDEN}


class WarError(BotError):
    """A tap was refused: outside its band or over its budget. A mistake of the routine,
    never a state of the game."""

    exit_code = 3


@dataclass(frozen=True)
class WarKind:
    band: Region
    budget: int
    # The areas of ``NO_TAP`` this button stands in.
    exempt: frozenset[str] = frozenset()


def _around(point: Point, half: int) -> Region:
    return Region(point.x - half, point.y - half, 2 * half, 2 * half)


_PANEL = frozenset({"base panel"})
KINDS: Mapping[str, WarKind] = {
    "war_button": WarKind(Region(40, 446, 40, 40), 2),
    "view_map": WarKind(Region(545, 646, 110, 36), 2),
    "to_enemy": WarKind(Region(1090, 345, 54, 66), 2),
    "to_own": WarKind(Region(1090, 345, 54, 66), 2),
    "return_home": WarKind(Region(40, 650, 68, 68), 4),
    # Once to go on, once on the way home, and each may be swallowed.
    "details_x": WarKind(Region(1044, 70, 30, 30), 4),
    # The way to the list of the enemies.
    "war_details": WarKind(Region(1106, 660, 44, 46), 2, frozenset({"War Details"})),
    "enemy_team": WarKind(Region(808, 76, 40, 24), 2),
    "defenses": WarKind(Region(818, 142, 40, 24), 2),
    # The way to the panel of one base. The arrows: one tap per enemy (``WarTapper.limit``).
    **{f"base_{n}": WarKind(_around(point, 6), 2) for n, point in BASE_TAPS.items()},
    "panel_left": WarKind(Region(316, 612, 24, 13), 50, _PANEL),
    "panel_right": WarKind(Region(860, 612, 24, 13), 50, _PANEL),
}


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def check_point(kind: str, point: Point) -> None:
    """``WarError`` unless a tap of ``kind`` may go to ``point``."""
    rule = KINDS.get(kind)
    if rule is None:
        raise WarError(f"the war tapper has no kind {kind!r}")
    where = f"{kind}: point ({point.x}, {point.y})"
    for name, region in NO_TAP.items():
        if name not in rule.exempt and _inside(point, region):
            raise WarError(f"{where} lies in the forbidden area {name}")
    if not _inside(point, rule.band):
        raise WarError(f"{where} is outside its band")


class WarTapper:
    """One instance per visit; ``sent`` is every input it sent, in order."""

    def __init__(self, device: Device, sleep: Callable[[float], None]) -> None:
        self._device = device
        self._sleep = sleep
        self._budgets = {SWIPE: SWIPES, TO_TOP: MAP_SWIPES}
        self._budgets |= {name: kind.budget for name, kind in KINDS.items()}
        self.sent: list[str] = []

    def left(self, kind: str) -> int:
        return self._budgets[kind] - self.sent.count(kind)

    def limit(self, kind: str, budget: int) -> None:
        """A smaller budget for this visit; never a larger one."""
        self._budgets[kind] = min(self._budgets[kind], budget)

    def _spend(self, kind: str) -> None:
        if self.left(kind) <= 0:
            raise WarError(f"{kind}: its budget is used up")
        self.sent.append(kind)

    def tap(self, kind: str, point: Point) -> None:
        check_point(kind, point)
        self._spend(kind)
        log.info(format_event("war_tap", kind=kind, x=point.x, y=point.y))
        self._device.tap(point)
        self._after(kind)

    def swipe_team(self) -> None:
        """One swipe up the list of the enemies. That it is shown is the caller's look."""
        self._spend(SWIPE)
        start, end = TEAM_SWIPE
        log.info(format_event("war_swipe", x=start.x, y=start.y, to=end.y))
        self._device.swipe(start, end)
        self._after(SWIPE)

    def swipe_map(self) -> None:
        """One drag of the enemy map towards its top. That it is shown is the caller's look."""
        self._spend(TO_TOP)
        start, end = MAP_SWIPE
        log.info(format_event("war_swipe", x=start.x, y=start.y, to=end.y))
        self._device.swipe(start, end)
        self._after(TO_TOP)

    def _after(self, kind: str) -> None:
        if not sends_input(self._device):
            raise DryStop(kind)
        self._sleep(AFTER_TAP_S)
