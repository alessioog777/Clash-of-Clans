"""The only path from the equipment feature to ``device.tap``.

``EquipmentTapper`` sends a tap only when its kind is known, its point lies in the kind's
band (``KINDS``) and in no forbidden area (the grey "Equip" of the dialog), and the kind's
budget and the call's budget allow it. It never swipes. On a dry-run device the first
tap is logged and the call ends (``DryStop``).
"""

import logging
from collections.abc import Callable, Mapping

from cocbot.device import Device, sends_input
from cocbot.equipment_layout import (
    ANVIL_TAB_BAND,
    BUILDERS_TAB_BAND,
    CONFIRM_BAND,
    DIALOG_X_BAND,
    EQUIP_FORBIDDEN,
    FRAME,
    MENU_X_BAND,
    OPEN_BAND,
    ROW_BAND,
)
from cocbot.errors import BotError
from cocbot.geometry import Point, Region
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.equipment")

AFTER_TAP_S = 0.8

KINDS: Mapping[str, Region] = {
    "menu_open": OPEN_BAND,
    "anvil_tab": ANVIL_TAB_BAND,
    "builders_tab": BUILDERS_TAB_BAND,
    "row": ROW_BAND,
    "confirm": CONFIRM_BAND,
    "dialog_x": DIALOG_X_BAND,
    "menu_x": MENU_X_BAND,
}
FORBIDDEN: Mapping[str, Region] = {"equip": EQUIP_FORBIDDEN}


class EquipmentError(BotError):
    """The equipment feature refused an input: an unknown kind, a point outside its band
    or in a forbidden area, or a budget used up."""

    exit_code = 3


class DryStop(Exception):
    """A dry-run device logged the first tap: the call ends there."""


def budgets(upgrades: int) -> dict[str, int]:
    """Taps of each kind in a call that may upgrade ``upgrades`` items."""
    return {
        "menu_open": 1,
        "anvil_tab": 1,
        "builders_tab": 1,
        "row": upgrades,
        "confirm": upgrades,
        "dialog_x": upgrades + 1,
        "menu_x": 1,
    }


def inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def check_point(kind: str, point: Point) -> Point:
    """``point`` when a tap of ``kind`` may go there; else ``EquipmentError``."""
    band = KINDS.get(kind)
    if band is None:
        raise EquipmentError(f"the equipment tapper has no kind {kind!r}")
    where = f"{kind}: point ({point.x}, {point.y})"
    if type(point.x) is not int or type(point.y) is not int:
        raise EquipmentError(f"{where} must have integer coordinates")
    if not inside(point, Region(0, 0, FRAME.width, FRAME.height)):
        raise EquipmentError(f"{where} is outside the {FRAME} frame")
    if not inside(point, band):
        raise EquipmentError(f"{where} is outside the band of {kind}")
    for name, region in FORBIDDEN.items():
        if inside(point, region):
            raise EquipmentError(f"{where} lies in the forbidden area {name}")
    return point


class EquipmentTapper:
    def __init__(
        self,
        device: Device,
        sleep: Callable[[float], None],
        upgrades: int,
        after_tap_s: float = AFTER_TAP_S,
    ) -> None:
        self._device = device
        self._sleep = sleep
        self._after_tap_s = after_tap_s
        self._budgets = budgets(upgrades)
        self.taps: list[str] = []

    def tap(self, kind: str, point: Point) -> None:
        check_point(kind, point)
        used = sum(1 for name in self.taps if name == kind)
        if used >= self._budgets[kind]:
            raise EquipmentError(f"{kind}: its budget of {self._budgets[kind]} tap(s) is used up")
        if len(self.taps) >= sum(self._budgets.values()):
            raise EquipmentError("the call's tap budget is used up")
        self.taps.append(kind)
        log.info(format_event("equipment_tap", kind=kind, x=point.x, y=point.y))
        self._device.tap(point)
        if not sends_input(self._device):
            raise DryStop(kind)
        self._sleep(self._after_tap_s)
