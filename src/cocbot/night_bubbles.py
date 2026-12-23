"""The collect bubbles of the night village. Pure: a frame in, places out.

They look like those at home but have other sizes and another body, so they have templates
of their own (cut on 23.12.2026): the shape of the body with its icon, then the colour of the
icon. In the second part of the map the view stands closer and they are 1.35 times as large.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot.geometry import Frame, Point, Region
from cocbot.night_tap import KINDS, allowed
from cocbot.night_view import cart_place, night_view
from cocbot.night_vision import require, template

GOLD, ELIXIR, GEM, CLOCK = "gold", "elixir", "gem", "clock"
# The colour (BGR) of the middle of each icon: lowest and highest median.
ICONS = {
    GOLD: ((0, 170, 215), (120, 255, 255)),
    ELIXIR: ((170, 20, 80), (255, 110, 190)),
    GEM: ((20, 170, 110), (140, 255, 220)),
    CLOCK: ((150, 140, 140), (255, 250, 250)),
}
SCALES = (1.0, 0.95, 1.05, 1.3, 1.35)
# Real bubbles in every view: 0.79 and more; nothing else reached 0.6 with its colour.
MIN_SCORE = 0.72
# The middle of the icon, relative to the template.
PROBE = Region(11, 9, 9, 9)
SAME_PX = 20
# The elixir cart carries a drop above it that is no bubble: nothing this close to it (to
# the sides, above) is one.
CART_CLEAR = (45, 120)


@dataclass(frozen=True)
class NightBubble:
    kind: str
    at: Point
    score: float = 1.0


@cache
def _scaled(kind: str, scale: float) -> Frame:
    image = template(f"bubble_{kind}").image
    method = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=method)


def _icon_fits(area: Frame, x: int, y: int, scale: float, kind: str) -> bool:
    left, top = x + round(PROBE.x * scale), y + round(PROBE.y * scale)
    side = round(PROBE.w * scale)
    middle = np.median(area[top : top + side, left : left + side].reshape(-1, 3), axis=0)
    low, high = ICONS[kind]
    return bool((middle >= low).all() and (middle <= high).all())


def _peaks(area: Frame, kind: str, scale: float) -> list[tuple[float, Point]]:
    image = _scaled(kind, scale)
    height, width = image.shape[:2]
    result = cv2.matchTemplate(area, image, cv2.TM_CCOEFF_NORMED)
    result = np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)
    hits = []
    while True:
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score < MIN_SCORE:
            return hits
        if _icon_fits(area, x, y, scale, kind):
            hits.append((float(score), Point(x + width // 2, y + height // 2)))
        result[max(y - SAME_PX, 0) : y + SAME_PX, max(x - SAME_PX, 0) : x + SAME_PX] = -1.0


def night_bubbles(frame: Frame, kinds: Sequence[str] = tuple(ICONS)) -> list[NightBubble]:
    """Every bubble of ``kinds`` that may be tapped, the best score first."""
    band = KINDS["bubble"].band
    area = band.crop(require(frame))
    found = [
        NightBubble(kind, Point(band.x + at.x, band.y + at.y), score)
        for kind in kinds
        for scale in SCALES
        for score, at in _peaks(area, kind, scale)
    ]
    if not found:
        return []
    view = night_view(frame)
    cart = cart_place(view) if view.ok else None
    kept: list[NightBubble] = []
    for bubble in sorted(found, key=lambda bubble: bubble.score, reverse=True):
        if cart is not None and _on_cart(bubble.at, cart):
            continue
        if any(_same(bubble.at, other.at) for other in kept):
            continue
        if allowed("bubble", bubble.at):
            kept.append(bubble)
    return kept


def _same(a: Point, b: Point) -> bool:
    return abs(a.x - b.x) <= SAME_PX and abs(a.y - b.y) <= SAME_PX


def _on_cart(at: Point, cart: Point) -> bool:
    side, above = CART_CLEAR
    return abs(at.x - cart.x) <= side and -above <= at.y - cart.y <= side
