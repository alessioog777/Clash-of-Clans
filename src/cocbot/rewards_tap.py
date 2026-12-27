"""The only path from the rewards routine to ``device.tap`` and ``device.swipe``.

Every kind of tap has a band it must lie in, the areas of its screen that are never tapped,
and a budget per call (all in code). The band is the button or the row of buttons itself;
that the button is really there is the caller's look right before. Swipes have fixed ends.
On a dry-run device the first input is logged and the call ends (``DryStop``).
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from cocbot.device import Device, sends_input
from cocbot.errors import BotError
from cocbot.geometry import MapPoint, Point, Region
from cocbot.rewards_layout import (
    CART_BUTTON,
    CART_TAP,
    CHEST_AREA,
    CONTINUE,
    FORBIDDEN,
    LIST_SWIPE,
    PASS_BUTTON,
    PASS_CLAIM,
    PASS_CLAIM_MORE,
    PASS_FORBIDDEN,
    PASS_SWIPE,
    PASS_X,
    PROFILE_BUTTON,
    PROFILE_CLAIMS,
    PROFILE_FORBIDDEN,
    PROFILE_X,
    SWIPE_MS,
)
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.rewards")

AFTER_TAP_S = 0.8


class RewardsError(BotError):
    """The rewards routine refused an input: outside its band or over its budget. A
    mistake of the routine, never a state of the game."""

    exit_code = 3


class DryStop(Exception):
    """A dry-run device logged the first input: nothing after it could be checked."""


@dataclass(frozen=True)
class Kind:
    band: Region
    budget: int
    forbidden: Mapping[str, Region] = field(default_factory=dict)


KINDS: Mapping[str, Kind] = {
    "cart": Kind(CART_TAP, 2, FORBIDDEN),
    "cart_collect": Kind(CART_BUTTON, 1, FORBIDDEN),
    # Its point is plain grass the caller found (``upgrade_free_grass``).
    "deselect": Kind(Region(120, 115, 960, 397), 3, FORBIDDEN),
    "pass_open": Kind(PASS_BUTTON, 1, FORBIDDEN),
    "pass_claim": Kind(PASS_CLAIM, 30, PASS_FORBIDDEN),
    # The same row, its right end on 16:9.
    "pass_claim_more": Kind(PASS_CLAIM_MORE, 30, PASS_FORBIDDEN),
    "chest": Kind(CHEST_AREA, 120),
    "continue": Kind(CONTINUE, 60),
    "pass_x": Kind(PASS_X, 2),
    "profile_open": Kind(PROFILE_BUTTON, 1, FORBIDDEN),
    "achievement": Kind(PROFILE_CLAIMS, 30, PROFILE_FORBIDDEN),
    "profile_x": Kind(PROFILE_X, 2),
}
SWIPES: Mapping[str, tuple[tuple[Point, Point], int]] = {
    "pass_scroll": (PASS_SWIPE, 10),
    "list_scroll": (LIST_SWIPE, 20),
}


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def check_point(kind: str, point: Point) -> None:
    """``RewardsError`` unless a tap of ``kind`` may go to ``point``."""
    rule = KINDS.get(kind)
    if rule is None:
        raise RewardsError(f"the rewards tapper has no kind {kind!r}")
    where = f"{kind}: point ({point.x}, {point.y})"
    if not _inside(point, rule.band):
        raise RewardsError(f"{where} is outside its band")
    for name, region in rule.forbidden.items():
        if _inside(point, region):
            raise RewardsError(f"{where} lies in the forbidden area {name}")


class RewardTapper:
    """One instance per call; ``sent`` is every input it sent, in order."""

    def __init__(self, device: Device, sleep: Callable[[float], None]) -> None:
        self._device = device
        self._sleep = sleep
        self.sent: list[str] = []

    def left(self, kind: str) -> int:
        budget = SWIPES[kind][1] if kind in SWIPES else KINDS[kind].budget
        return budget - self.sent.count(kind)

    def _count(self, kind: str) -> None:
        if self.left(kind) <= 0:
            raise RewardsError(f"{kind}: its budget is used up")
        self.sent.append(kind)

    def tap(self, kind: str, point: Point) -> None:
        check_point(kind, point)
        self._count(kind)
        log.info(format_event("rewards_tap", kind=kind, x=point.x, y=point.y))
        self._device.tap(MapPoint.of(point) if kind in ("cart", "deselect") else point)
        self._after(kind)

    def swipe(self, kind: str) -> None:
        (start, end), _ = SWIPES[kind]
        self._count(kind)
        log.info(format_event("rewards_swipe", kind=kind))
        self._device.swipe(start, end, SWIPE_MS)
        self._after(kind)

    def _after(self, kind: str) -> None:
        if not sends_input(self._device):
            raise DryStop(kind)
        self._sleep(AFTER_TAP_S)

    def zoomed(self, turns: int) -> None:
        """Note the wheel turns of the zoom-out among the inputs of the call."""
        self.sent.extend(["zoom"] * turns)
