"""How much is in the loot cart at most: the small numbers over the selected cart. Pure.

The numbers are 7 pixels high, over the map. A digit that is not clear counts as 9, so the
answer is an upper bound; it is only used to ask whether the cart fits into the storages.
A row is read only when its icon is one of the three resources and its digits stand in
groups of three; otherwise the whole cart is "not read".
"""

from functools import cache
from itertools import pairwise

import cv2
import numpy as np

from cocbot.counters import _candidates, _classify, _Glyph, load_glyph_template
from cocbot.geometry import Frame, Point
from cocbot.rewards_layout import (
    CART_ICON_X,
    CART_NUMBER_X,
    CART_REFERENCE,
    CART_ROWS,
    TEMPLATE_DIR,
)
from cocbot.vision import TEMPLATES_DIR

SCALE = 2.5
DIGIT_SCORE, DIGIT_MARGIN = 0.75, 0.05
# The digits seen over a cart so far, enlarged like the strip. A 7 is unclear: it counts as 9.
KNOWN_DIGITS = "012345689"
DIGIT_W, DIGIT_H = (2, 17), (9, 17)
# In enlarged pixels: digits of one group stand closer than this.
GROUP_GAP = 8
MIN_WHITE = 180


@cache
def _small_digits() -> dict[str, np.ndarray]:
    folder = TEMPLATES_DIR / TEMPLATE_DIR
    return {d: load_glyph_template(folder / f"small_{d}.png") for d in KNOWN_DIGITS}


def _spans(glyphs: list[_Glyph]) -> list[tuple[int, int, int, str]]:
    """(left, right, height, digit) of every digit; one that fell into two parts, the
    lower under the upper, is one unclear digit."""
    spans: list[tuple[int, int, int, str]] = []
    for glyph in glyphs:
        left, right = glyph.x, glyph.x + glyph.w
        if spans and left < spans[-1][1] - 1:
            first, last, height, _ = spans[-1]
            spans[-1] = (min(first, left), max(last, right), height + glyph.h, "9")
            continue
        digit = _classify(glyph, _small_digits(), DIGIT_SCORE, DIGIT_MARGIN) or "9"
        spans.append((left, right, glyph.h, digit))
    return spans


def _icon(patch: Frame) -> str | None:
    blue, green, red = (float(value) for value in np.median(patch.reshape(-1, 3), axis=0))
    if red >= 150 and green >= 120 and blue <= 90:
        return "gold"
    if red >= 130 and blue >= 130 and green <= 90:
        return "elixir"
    if max(blue, green, red) <= 110 and blue >= green and red >= green:
        return "dark_elixir"
    return None


def _groups(spans: list[tuple[int, int, int, str]]) -> list[int]:
    sizes = [1]
    for (_, right, _, _), (left, _, _, _) in pairwise(spans):
        if left - right >= GROUP_GAP:
            sizes.append(0)
        sizes[-1] += 1
    return sizes


def enlarged(strip: Frame) -> Frame | None:
    """``strip`` with its white at 255 and big enough for the glyph reader."""
    peak = int(strip.min(axis=2).max())
    if peak < MIN_WHITE:
        return None
    lit = np.clip(strip.astype(np.float32) * (255.0 / peak), 0, 255).astype(np.uint8)
    return cv2.resize(lit, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_CUBIC)


def number_at_most(strip: Frame) -> int | None:
    big = enlarged(strip)
    if big is None:
        return None
    spans = _spans(_candidates(big))
    if not spans or any(
        not (DIGIT_W[0] <= right - left <= DIGIT_W[1] and DIGIT_H[0] <= height <= DIGIT_H[1])
        for left, right, height, _ in spans
    ):
        return None
    sizes = _groups(spans)
    if not 1 <= sizes[0] <= 3 or any(size != 3 for size in sizes[1:]) or len(sizes) > 3:
        return None
    return int("".join(digit for *_, digit in spans))


def cart_amounts(frame: Frame, cart: Point) -> dict[str, int] | None:
    """Upper bounds of what the selected cart at ``cart`` holds; None when not read."""
    dx, dy = cart.x - CART_REFERENCE.x, cart.y - CART_REFERENCE.y
    amounts: dict[str, int] = {}
    for top, bottom in CART_ROWS:
        rows = slice(max(top + dy, 0), bottom + dy)
        icon = slice(max(top + 4 + dy, 0), bottom - 3 + dy)
        kind = _icon(frame[icon, max(CART_ICON_X[0] + dx, 0) : CART_ICON_X[1] + dx])
        value = number_at_most(frame[rows, max(CART_NUMBER_X[0] + dx, 0) : CART_NUMBER_X[1] + dx])
        if kind is None or value is None or kind in amounts:
            return None
        amounts[kind] = value
    return amounts
