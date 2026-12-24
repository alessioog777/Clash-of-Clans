"""The only path from the look at the clan war to ``device.tap``.

There are six kinds of tap and no other: the war button of the village, "View Map", the two
arrows between the maps, "Return Home" and the X of the War Details. Each has the band it
must lie in and a budget per visit; ``FORBIDDEN`` holds what gets no tap of any kind, first
of all "Start War!". That the button is really there is the caller's look right before: the
arrows stand where the village has its shop, "Return Home" where it has "Battle". On a
dry-run device the first tap is logged and the visit ends (``DryStop``).
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from cocbot.device import Device, sends_input
from cocbot.errors import BotError
from cocbot.geometry import Point, Region
from cocbot.rewards_tap import DryStop as DryStop
from cocbot.supervisor import format_event
from cocbot.war_layout import FORBIDDEN

log = logging.getLogger("cocbot.war")

AFTER_TAP_S = 0.8


class WarError(BotError):
    """A tap was refused: outside its band or over its budget. A mistake of the routine,
    never a state of the game."""

    exit_code = 3


@dataclass(frozen=True)
class WarKind:
    band: Region
    budget: int


KINDS: Mapping[str, WarKind] = {
    "war_button": WarKind(Region(40, 446, 40, 40), 2),
    "view_map": WarKind(Region(545, 646, 110, 36), 2),
    "to_enemy": WarKind(Region(1090, 345, 54, 66), 2),
    "to_own": WarKind(Region(1090, 345, 54, 66), 2),
    "return_home": WarKind(Region(40, 650, 68, 68), 4),
    "details_x": WarKind(Region(1044, 70, 30, 30), 2),
}


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def check_point(kind: str, point: Point) -> None:
    """``WarError`` unless a tap of ``kind`` may go to ``point``."""
    rule = KINDS.get(kind)
    if rule is None:
        raise WarError(f"the war tapper has no kind {kind!r}")
    where = f"{kind}: point ({point.x}, {point.y})"
    for name, region in FORBIDDEN.items():
        if _inside(point, region):
            raise WarError(f"{where} lies in the forbidden area {name}")
    if not _inside(point, rule.band):
        raise WarError(f"{where} is outside its band")


class WarTapper:
    """One instance per visit; ``sent`` is every tap it sent, in order."""

    def __init__(self, device: Device, sleep: Callable[[float], None]) -> None:
        self._device = device
        self._sleep = sleep
        self.sent: list[str] = []

    def left(self, kind: str) -> int:
        return KINDS[kind].budget - self.sent.count(kind)

    def tap(self, kind: str, point: Point) -> None:
        check_point(kind, point)
        if self.left(kind) <= 0:
            raise WarError(f"{kind}: its budget is used up")
        self.sent.append(kind)
        log.info(format_event("war_tap", kind=kind, x=point.x, y=point.y))
        self._device.tap(point)
        if not sends_input(self._device):
            raise DryStop(kind)
        self._sleep(AFTER_TAP_S)
