"""Takes a filter off the builder menu.

The game remembers it for good: with "Cost Min" or a type chosen the button at the top left
of the panel is gold, rows are missing or in another order, and the menu is not recognised.
The bot reads the whole list, so everything that is chosen is switched off again. Only the
buttons of this window are tapped, and only while they are lit.
"""

import logging
from collections.abc import Callable

from cocbot.device import Device
from cocbot.events import format_event
from cocbot.geometry import Frame, Point
from cocbot.upgrade_menu_screens import menu_x

log = logging.getLogger("cocbot.upgrade")

Colour = tuple[int, int, int]

BUTTON = Point(848, 26)
_BUTTON_EDGE = Point(820, 20)
# BGR, measured on 25.12.: the button gold, and gold under the window's shade.
_GOLD: Colour = (39, 171, 237)
_GOLD_SHADED: Colour = (20, 86, 119)
_GREY_SHADED: Colour = (58, 63, 68)
_GROUND: Colour = (62, 92, 127)
_LIT: Colour = (35, 166, 234)
_TOLERANCE = 14
# Points of the window's own ground, between and beside the buttons.
_GROUNDS = (Point(640, 85), Point(872, 300), Point(388, 250), Point(640, 452))
# The top left of each button, beside its text.
_CHOICES = tuple(
    Point(x, y)
    for x, y in (
        *((x, y) for y in (140, 240, 300) for x in (410, 570, 730)),
        (410, 397),
        (570, 397),
    )
)
# From that corner to the middle of the button.
_TO_MIDDLE = (60, 14)
# Beside every button, on the shaded village: closes the window only.
_BESIDE = Point(600, 560)
_WAIT_S = 1.0


def _is(frame: Frame, at: Point, colour: Colour) -> bool:
    pixel = frame[at.y, at.x]
    return all(abs(int(p) - c) <= _TOLERANCE for p, c in zip(pixel, colour, strict=True))


def filter_on(frame: Frame) -> bool:
    """The builder menu is open and lit, and its filter button is gold."""
    return _is(frame, _BUTTON_EDGE, _GOLD) and menu_x(frame) is not None


def window_open(frame: Frame) -> bool:
    shaded = _is(frame, _BUTTON_EDGE, _GOLD_SHADED) or _is(frame, _BUTTON_EDGE, _GREY_SHADED)
    return shaded and all(_is(frame, at, _GROUND) for at in _GROUNDS)


def chosen(frame: Frame) -> list[Point]:
    """The middle of every lit button of the open window."""
    dx, dy = _TO_MIDDLE
    return [Point(at.x + dx, at.y + dy) for at in _CHOICES if _is(frame, at, _LIT)]


def clear_filter(device: Device, sleep: Callable[[float], None]) -> bool:
    """True when a filter was on and is off now; the menu is closed again then."""
    if not filter_on(device.screenshot()):
        return False
    device.tap(BUTTON)
    sleep(_WAIT_S)
    for _ in _CHOICES:
        frame = device.screenshot()
        if not window_open(frame):
            break
        lit = chosen(frame)
        if not lit:
            device.tap(_BESIDE)
            sleep(_WAIT_S)
            break
        device.tap(lit[0])
        sleep(_WAIT_S)
    frame = device.screenshot()
    x = menu_x(frame)
    cleared = x is not None and not filter_on(frame) and not window_open(frame)
    log.info(format_event("menu_filter", cleared=cleared))
    if cleared and x is not None:
        device.tap(x)
        sleep(_WAIT_S)
    return cleared
