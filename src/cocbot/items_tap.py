"""The only path from the items feature to ``device.tap``.

``ItemsTapper`` sends a tap only when its kind is known, its point lies in the kind's
band (``KINDS``) and in no forbidden area (``FORBIDDEN``: the red "Sell" of an item
dialog, the "Free!" gem offer, the shop, "Battle"), and the kind's budget and the
call's budget allow it. It never swipes. On a dry-run device (``cocbot items --dry-run``)
the first tap is logged and the call ends (``DryStop``): nothing after it could be
checked.
"""

import logging
from collections.abc import Callable, Mapping

from cocbot.device import Device, sends_input
from cocbot.errors import BotError
from cocbot.geometry import Point, Region
from cocbot.items_layout import (
    BACKPACK_BUTTON,
    BAG_X,
    BANNER_SEARCH,
    BATTLE_BUTTON,
    BOX_BUTTON,
    CONFIRM_AREA,
    CONFIRM_X,
    DIALOG_X,
    FRAME,
    FREE_GEMS,
    GRID,
    SELL_FORBIDDEN,
    SHOP_BUTTON,
    USE_AREA,
)
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.items")


class ItemsError(BotError):
    """The items feature refused an input: an unknown kind, a point outside its band or in
    a forbidden area, or a budget used up."""

    exit_code = 3


class DryStop(Exception):
    """A dry-run device logged the first tap: the call ends there."""


KINDS: Mapping[str, Region] = {
    "bag_open": BACKPACK_BUTTON,
    "item_slot": GRID,
    "item_use": USE_AREA,
    "dialog_x": DIALOG_X,
    "bag_x": BAG_X,
    "box": BOX_BUTTON,
    "treat_use": BANNER_SEARCH,
    "confirm_use": CONFIRM_AREA,
    "confirm_x": CONFIRM_X,
}
FORBIDDEN: Mapping[str, Region] = {
    "sell": SELL_FORBIDDEN,
    "free_gems": FREE_GEMS,
    "shop": SHOP_BUTTON,
    "battle": BATTLE_BUTTON,
}
# Taps of each kind per call, and of all kinds together. Code, not config.
BUDGETS: Mapping[str, int] = {
    "bag_open": 1,
    "item_slot": 1,
    "item_use": 1,
    "dialog_x": 2,
    "bag_x": 1,
    "box": 2,
    "treat_use": 1,
    "confirm_use": 1,
    "confirm_x": 1,
}
MAX_INPUTS = 8
AFTER_TAP_S = 0.8


def inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def check_point(kind: str, point: Point) -> Point:
    """``point`` when a tap of ``kind`` may go there; else ``ItemsError``."""
    band = KINDS.get(kind)
    if band is None:
        raise ItemsError(f"the items tapper has no kind {kind!r}")
    where = f"{kind}: point ({point.x}, {point.y})"
    if type(point.x) is not int or type(point.y) is not int:
        raise ItemsError(f"{where} must have integer coordinates")
    if not inside(point, Region(0, 0, FRAME.width, FRAME.height)):
        raise ItemsError(f"{where} is outside the {FRAME} frame")
    if not inside(point, band):
        raise ItemsError(f"{where} is outside the band of {kind}")
    for name, region in FORBIDDEN.items():
        if inside(point, region):
            raise ItemsError(f"{where} lies in the forbidden area {name}")
    return point


class ItemsTapper:
    def __init__(
        self,
        device: Device,
        sleep: Callable[[float], None],
        after_tap_s: float = AFTER_TAP_S,
    ) -> None:
        self._device = device
        self._sleep = sleep
        self._after_tap_s = after_tap_s
        self.taps: list[str] = []

    def tap(self, kind: str, point: Point) -> None:
        check_point(kind, point)
        used = sum(1 for name in self.taps if name == kind)
        if used >= BUDGETS[kind]:
            raise ItemsError(f"{kind}: its budget of {BUDGETS[kind]} tap(s) is used up")
        if len(self.taps) >= MAX_INPUTS:
            raise ItemsError(f"the call's budget of {MAX_INPUTS} taps is used up")
        self.taps.append(kind)
        log.info(format_event("items_tap", kind=kind, x=point.x, y=point.y))
        self._device.tap(point)
        if not sends_input(self._device):
            raise DryStop(kind)
        self._sleep(self._after_tap_s)
