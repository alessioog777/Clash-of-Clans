"""Where the night village stands on screen. Pure: a frame in, places out.

The map has two parts, and buying in the panel jumps to the building and zooms in. Two
landmarks of the first part, the stone gate and the pier, tell where the reference view (the
one on arrival) lies in a frame: measured 0.91 and more on every view of 23.12.2026 that
shows them, 0.57 at most where they are not. Without either nothing on the map is tapped.
"""

from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot.geometry import Frame, Point, Region
from cocbot.night_layout import (
    CART_AT,
    CART_POINT,
    COUNTER_BARS,
    GATE_AT,
    HULL_AT,
    HULL_POINTS,
    PIER_AT,
)
from cocbot.night_tap import allowed
from cocbot.night_vision import night_village_shown, require, template

LANDMARKS = (("gate", GATE_AT), ("pier", PIER_AT))
SCALES = tuple(round(0.9 + 0.025 * step, 3) for step in range(11))
MIN_SCORE = 0.85
# So good that no other scale needs a look.
SURE_SCORE = 0.97
# Both landmarks must place the reference view within this many pixels.
AGREE_PX = 12.0
# The boat and the cart are searched this far around where the view places them.
NEAR_PX = 14
THING_SCORE = 0.75
# The ground of the middle of the screen: grass (green) or the outpost's blue stone.
GROUND = Region(300, 150, 600, 410)
OUTPOST_BLUE = 0.5
OUTPOST_GREEN = 0.1

# The whole frame is searched at half size; what scores this much there is looked at again
# at full size, a few pixels around.
COARSE = 0.5
COARSE_SCORE = 0.6
REFINE_PX = 5

NOT_THE_VILLAGE = "the night village is not shown"
NO_LANDMARK = "neither the gate nor the pier is seen"


@dataclass(frozen=True)
class NightView:
    """A point ``p`` of the reference view is at ``p * scale + (dx, dy)`` in the frame."""

    ok: bool
    scale: float = 1.0
    dx: float = 0.0
    dy: float = 0.0
    reason: str = ""
    # Both landmarks were seen and agree: good enough to tap what cannot be seen itself.
    sure: bool = False

    def map(self, point: Point) -> Point:
        return Point(round(point.x * self.scale + self.dx), round(point.y * self.scale + self.dy))


@cache
def _scaled(name: str, scale: float) -> Frame:
    image = template(name).image
    if scale == 1.0:
        return image
    height, width = image.shape[:2]
    size = (round(width * scale), round(height * scale))
    method = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    return cv2.resize(image, size, interpolation=method)


def _best(frame: Frame, name: str, scale: float) -> tuple[float, int, int]:
    image = _scaled(name, scale)
    if frame.shape[0] < image.shape[0] or frame.shape[1] < image.shape[1]:
        return 0.0, 0, 0
    result = cv2.matchTemplate(frame, image, cv2.TM_CCOEFF_NORMED)
    result = np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)
    _, score, _, (x, y) = cv2.minMaxLoc(result)
    return float(score), int(x), int(y)


def _landmark(frame: Frame, small: Frame, name: str, scale: float) -> tuple[float, int, int]:
    """(score, x, y) of a landmark in the whole ``frame`` (``small``: at half size)."""
    score, x, y = _best(small, name, scale * COARSE)
    if score < COARSE_SCORE:
        return 0.0, 0, 0
    height, width = _scaled(name, scale).shape[:2]
    x0, y0 = max(round(x / COARSE) - REFINE_PX, 0), max(round(y / COARSE) - REFINE_PX, 0)
    area = frame[y0 : y0 + height + 2 * REFINE_PX, x0 : x0 + width + 2 * REFINE_PX]
    score, x, y = _best(area, name, scale)
    return score, x0 + x, y0 + y


def night_view(frame: Frame) -> NightView:
    """The reference view in ``frame``; not ``ok`` when it is not found for certain."""
    if not night_village_shown(require(frame)):
        return NightView(False, reason=NOT_THE_VILLAGE)
    small = cv2.resize(frame, None, fx=COARSE, fy=COARSE, interpolation=cv2.INTER_AREA)
    best: tuple[float, float, list[tuple[float, float]]] | None = None
    for scale in sorted(SCALES, key=lambda scale: abs(scale - 1.0)):
        offsets, scores = [], []
        for name, at in LANDMARKS:
            score, x, y = _landmark(frame, small, name, scale)
            if score >= MIN_SCORE:
                offsets.append((x - at.x * scale, y - at.y * scale))
                scores.append(score)
        total = sum(scores)
        if offsets and (best is None or total > best[0]):
            best = (total, scale, offsets)
        if len(scores) == len(LANDMARKS) and min(scores) >= SURE_SCORE:
            break
    if best is None:
        return NightView(False, reason=NO_LANDMARK)
    _, scale, offsets = best
    spread = max(max(axis) - min(axis) for axis in zip(*offsets, strict=True))
    if spread > AGREE_PX:
        return NightView(False, reason="the gate and the pier do not fit together")
    dx, dy = (sum(axis) / len(offsets) for axis in zip(*offsets, strict=True))
    return NightView(True, scale, dx, dy, sure=len(offsets) == len(LANDMARKS))


def on_counters(point: Point) -> bool:
    """``point`` lies on (or within the frame of) a counter or the "+" that buys gems."""
    return any(
        bar.x <= point.x < bar.x + bar.w and bar.y <= point.y < bar.y + bar.h
        for bar in COUNTER_BARS
    )


def _seen(frame: Frame, view: NightView, name: str, at: Point) -> bool:
    """The thing ``name`` stands where the view places it."""
    image, place = _scaled(name, view.scale), view.map(at)
    height, width = image.shape[:2]
    x0, y0 = max(place.x - NEAR_PX, 0), max(place.y - NEAR_PX, 0)
    area = frame[y0 : place.y + height + NEAR_PX, x0 : place.x + width + NEAR_PX]
    return _best(area, name, view.scale)[0] >= THING_SCORE


def find_boat(frame: Frame, view: NightView | None = None) -> Point | None:
    """A point on the boat that may be tapped (``boat_back``). The hull itself must be
    seen; under the counters it is not, and then both landmarks must have placed it."""
    view = night_view(frame) if view is None else view
    if not view.ok:
        return None
    if not _seen(frame, view, "hull", HULL_AT) and not view.sure:
        return None
    for point in map(view.map, HULL_POINTS):
        if allowed("boat_back", point):
            return point
    return None


def cart_place(view: NightView) -> Point:
    return view.map(CART_POINT)


def find_cart(frame: Frame, view: NightView | None = None) -> Point | None:
    """The elixir cart, where the view places it and when it may be tapped there. A full one
    looks different and has a bubble over it (live 24.12.): then both landmarks must agree."""
    view = night_view(frame) if view is None else view
    if not view.ok:
        return None
    if not _seen(frame, view, "cart", CART_AT) and not view.sure:
        return None
    point = cart_place(view)
    return point if allowed("cart", point) else None


def outpost_shown(frame: Frame) -> bool:
    """The second part of the map (O.T.T.O's Outpost): blue stone instead of grass."""
    if not night_village_shown(require(frame)):
        return False
    pixels = GROUND.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    stone = float(((blue > green + 8) & (blue > red + 15)).mean())
    grass = float(((green > blue + 5) & (green > red + 5)).mean())
    return stone >= OUTPOST_BLUE and grass <= OUTPOST_GREEN and not night_view(frame).ok
