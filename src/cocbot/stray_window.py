"""A window nobody has opened on purpose: the profile, a clan, the settings, an item.

On 27.12. the profile lay over the village after a tap on "Battle", the screen was
"unknown", and nothing ever closed it. ``StrayWindow`` is the handler of the unknown screen:
once it has stayed for ``STAY_S`` and shows the village dimmed at both edges, the red X of a
window at a place where windows have it is tapped, never anything else. The village behind it
proves that no battle and no search is running, and an X only ever leaves things as they were.
A window under another one is dimmed itself: its X is not taken for one.

A window that stays after ``MAX_TAPS`` taps gets the game restarted by the main loop like any
dialog that stays (``dialog_restart``, with its cap per hour); one whose X is not found is left
to the watchdog (``watchdog.unknown_screen_s``).
"""

import logging
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.events import format_event
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.vision import TEMPLATES_DIR, Template, difference, load_template, match_in_region

log = logging.getLogger("cocbot.supervisor")

FRAME = Size(1200, 750)
# A routine or the user may be busy with the window for a moment.
STAY_S = 10.0
MAX_TAPS = 3
# How far apart the X may be on the two looks before a tap.
MOVED = 4


@dataclass(frozen=True)
class Place:
    """Where one kind of window has its X, and how the X looks there."""

    kind: str
    template: str
    region: Region
    score: float = 0.85
    max_diff: float = 25.0


# The window on top comes first.
PLACES = (
    Place("question", "items/confirm_x.png", Region(796, 222, 64, 60)),
    Place("item", "items/close_x.png", Region(882, 114, 44, 44)),
    # The profile and the tabs beside it: clan, clans, social, inbox, settings.
    Place("profile", "war_scout/profile_x.png", Region(1034, 60, 50, 50)),
    Place("bag", "items/close_x.png", Region(1112, 114, 44, 44)),
    Place("upgrade", "upgrade/dialog_close_x.png", Region(1075, 22, 72, 72)),
    Place("equipment", "equipment/dialog_x.png", Region(1070, 22, 80, 75)),
    Place("helper", "apprentice/dialog_x.png", Region(1075, 25, 70, 65)),
    Place("helper", "apprentice/popup_x.png", Region(860, 110, 80, 80)),
    Place("locked", "menu/th_blocked_x.png", Region(915, 60, 95, 80)),
    Place("army", "attack/army_close_x.png", Region(1084, 105, 44, 44)),
    Place("pass", "rewards/close_x.png", Region(1130, 17, 56, 56)),
    Place("notifications", "rewards/close_x.png", Region(838, 172, 60, 60)),
    # "Crafted Defense Phase Ended!" (31.12.2026), a brown window with one green button.
    Place("notice", "popup/notice_x.png", Region(898, 125, 80, 84)),
    # "January Season is HERE!", the offer of the Gold Pass at the first start of a month.
    Place("season", "popup/season_x.png", Region(1066, 58, 62, 58)),
    # Offers and news: the places of the screen "popup" (config/screens.toml).
    Place("offer", "popup/close_x.png", Region(640, 40, 500, 320), 0.9, 12.0),
)
# At 16:9 the game draws some windows larger, around the middle of the picture. Which it does
# with one that no picture shows is not known: each size measured so far is tried.
WIDE_SIZES = (1.0, 1.051, 1.1075)

# The buttons at the lower corners as a window dims them: "Battle" (a sword, or a chest or
# cards during an event) and "Build". Of each only the part beside the widest window.
_SWORDS = (
    "popup/attack_sword_dim.png",
    "popup/attack_chest_dim.png",
    "popup/attack_cards_dim.png",
)
# The word under the picture, the same for every event.
_WORD, _WORD_AREA = "popup/battle_word_dim_en.png", Region(30, 704, 90, 36)
_HAMMER = "popup/build_hammer_dim.png"
_SWORD_AREA, _HAMMER_AREA = Region(26, 628, 79, 90), Region(1099, 626, 80, 92)
_SWORD_WIDTH, _HAMMER_WIDTH = 66, 66
_DIM_SCORE, _DIM_DIFF = 0.85, 10.0
# The window of a league at the end of a tournament hangs lower and covers the upper edge of
# both buttons (28.12.2026: 0.80, the bot stood there for four minutes). So the part below
# this share of their height counts as well.
_BELOW = 0.4


@cache
def _template(name: str) -> Template:
    return load_template(TEMPLATES_DIR / name)


@cache
def _part(name: str, left: bool, below: float = 0.0) -> Template:
    image = _template(name).image
    part = image[:, :_SWORD_WIDTH] if left else image[:, -_HAMMER_WIDTH:]
    return Template(name, np.ascontiguousarray(part[round(len(part) * below) :]))


def _dim(frame: Frame, template: Template, region: Region) -> bool:
    match = match_in_region(frame, template, region)
    return match.score >= _DIM_SCORE and difference(frame, template, match) <= _DIM_DIFF


# What the device saw in 16:9 pictures, whose frames may lack the corners: by the id of the
# frame, for as long as it lives (as in ``dimming``).
_told: dict[int, tuple[weakref.ref[Frame], bool]] = {}


def tell(frame: Frame, village: bool) -> None:
    """``frame`` was drawn from a wider picture that shows the dimmed village, or does not."""
    key = id(frame)
    _told[key] = (weakref.ref(frame, lambda _: _told.pop(key, None)), village)


def village_behind(frame: Frame) -> bool:
    """Whether the home village lies dimmed behind whatever the frame shows."""
    told = _told.get(id(frame))
    if told is not None and told[0]() is frame:
        return told[1]
    if scaled.wide() or frame.shape != (FRAME.height, FRAME.width, 3):
        return False
    word = _dim(frame, _template(_WORD), _WORD_AREA)
    return any(
        _dim(frame, _part(_HAMMER, False, below), _HAMMER_AREA)
        and (word or any(_dim(frame, _part(name, True, below), _SWORD_AREA) for name in _SWORDS))
        for below in (0.0, _BELOW)
    )


@cache
def _sized(name: str, size: float) -> Template:
    template = _template(name)
    if size == 1.0:
        return template
    image = cv2.resize(template.image, None, fx=size, fy=size, interpolation=cv2.INTER_CUBIC)
    return Template(name, image)


def _grown(region: Region, size: float) -> Region:
    """``region`` in a picture drawn ``size`` times as large around its middle."""
    if size == 1.0:
        return region
    x = round(600 + (region.x - 600) * size) - 2
    y = round(375 + (region.y - 375) * size) - 2
    right = min(x + round(region.w * size) + 4, FRAME.width)
    bottom = min(y + round(region.h * size) + 4, FRAME.height)
    x, y = max(x, 0), max(y, 0)
    return Region(x, y, right - x, bottom - y)


def window_x(frame: Frame) -> tuple[str, Point] | None:
    """(kind of window, the middle of its X) of a window over the dimmed village."""
    if not village_behind(frame):
        return None
    for place in PLACES:
        for size in WIDE_SIZES if scaled.wide() else (1.0,):
            template, region = _sized(place.template, size), _grown(place.region, size)
            height, width = template.image.shape[:2]
            if width > region.w or height > region.h:
                continue  # cut off at the edge of the frame
            match = match_in_region(frame, template, region)
            if match.score < place.score or difference(frame, template, match) > place.max_diff:
                continue
            x, y = match.location.x + width // 2, match.location.y + height // 2
            return place.kind, Point(x, y)
    return None


class StrayWindow:
    """The handler of the unknown screen; ``former`` is asked first."""

    def __init__(self, former: Callable, interval_s: float) -> None:
        self._former = former
        self._interval_s = interval_s
        self._last: float | None = None

    def handle(self, ctx) -> None:
        """``ctx``: the ``supervisor.TickContext`` (that module comes after this one)."""
        self._former(ctx)
        state = ctx.state
        if state.screen_age(ctx.now) < STAY_S or state.dialog_taps >= MAX_TAPS:
            return
        if self._last is not None and ctx.now - self._last < self._interval_s:
            return
        first = window_x(ctx.frame)
        second = None if first is None else window_x(ctx.device.screenshot())
        if first is None or second is None or first[0] != second[0]:
            return
        kind, point = second
        if max(abs(point.x - first[1].x), abs(point.y - first[1].y)) > MOVED:
            return  # it is still opening
        self._last = ctx.now
        count = f"{state.dialog_taps + 1}/{MAX_TAPS}"
        log.warning(format_event("window_x_tap", kind=kind, x=point.x, y=point.y, tap=count))
        ctx.device.tap(point)
        state.note_dialog_tap(ctx.now)  # a window that stays gets the game restarted
