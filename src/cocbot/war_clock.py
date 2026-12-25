"""The time left in the header of the war maps: "23H 56M", red like the phase below it.

Pure. Seen on 24. and 25.12.2026: hours and minutes, with every digit but 0 and 1. The last
hour was never seen; "56M 12S" is read by the same rule, anything else is None. A small
letter closes each number, so a digit that is missing at the end is noticed.
"""

from collections.abc import Sequence
from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import _digits_of, _Glyph, _glyphs, load_digit_templates
from cocbot.geometry import Frame
from cocbot.vision import TEMPLATES_DIR
from cocbot.war_layout import TIME_LEFT
from cocbot.war_names import red_ink

# Brings the digits to the size of the counter templates.
_SCALE = 1.15
# Seen: 0.79 and more, 0.06 and more before the second digit.
_SCORE, _LEAD = 0.74, 0.04
# A letter begins at least so far below the top of the digits, and ends about
_LOWER, _LEVEL = 2, 2
# where they end (a "5" is one pixel longer).
# "M" is 13 wide and more, "H" 11 at most.
_WIDE = 12
_SPECK = 6
# The empty columns inside a number with its letter (seen: 1 to 3) and between the two numbers
# (seen: 8 to 10); more is a digit that was covered.
_GAP, _WORD_GAP = 5, 13
# The text stands in the middle, to a pixel: a first digit that is missing moves it.
_OFF_MIDDLE = 2.0
# No phase of a war is longer than a day.
_MAX_HOURS = 24


@cache
def _digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


def _parts(glyphs: Sequence[_Glyph]) -> list[tuple[str, _Glyph]] | None:
    """Each number with the letter behind it; None when anything else is there."""
    parts: list[tuple[str, _Glyph]] = []
    number: list[_Glyph] = []
    last: _Glyph | None = None
    top = min(glyph.y for glyph in glyphs)
    bottom = glyphs[0].y + glyphs[0].h
    for glyph in glyphs:
        if glyph.edge or abs(glyph.y + glyph.h - bottom) > _LEVEL:
            return None
        if last is not None:
            gap = glyph.x - last.x - last.w
            if gap > (_GAP if number else _WORD_GAP):
                return None
        last = glyph
        if glyph.y - top < _LOWER:
            number.append(glyph)
            continue
        if not 1 <= len(number) <= 2:
            return None
        text = _digits_of(number, _digits(), _SCORE, _LEAD)
        if text is None:
            return None
        parts.append((text, glyph))
        number = []
    return None if number else parts


@scaled.agreed
def _seconds(strip: Frame) -> int | None:
    grey = (255 * red_ink(strip)).astype(np.uint8)
    grey = cv2.resize(grey, None, fx=_SCALE, fy=_SCALE, interpolation=cv2.INTER_CUBIC)
    glyphs = [glyph for glyph in _glyphs(cv2.merge([grey, grey, grey])) if glyph.area >= _SPECK]
    if not glyphs:
        return None
    middle = (glyphs[0].x + glyphs[-1].x + glyphs[-1].w) / 2
    if abs(middle - grey.shape[1] / 2) > _OFF_MIDDLE:
        return None
    parts = _parts(glyphs)
    if parts is None or len(parts) != 2:
        return None
    (first, one), (second, two) = parts
    if int(second) > 59 or (one.w > _WIDE) == (two.w > _WIDE):
        return None
    if two.w > _WIDE:
        return 60 * (60 * int(first) + int(second)) if int(first) <= _MAX_HOURS else None
    return 60 * int(first) + int(second) if int(first) <= 59 else None


def time_left(frame: Frame) -> int | None:
    """Seconds until the phase in the header ends, None when they are not read for certain."""
    return _seconds(TIME_LEFT.crop(frame))
