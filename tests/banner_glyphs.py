"""Selection banners of other buildings, set from the real letters of recorded banners.

The letters are cut from the cream letter mask of three committed bar crops ("Mauer (Level
13)", "Mauer (Level 12)", "Bogenschützenturm (Level 14)"), with their own colours, and set
with the spacing those banners show: the gap of each letter pair the recordings show (1 to
4 pixels, 11 before "("), else 2 pixels, and 12 before the level number. The text is
centred where the game centres it (x 600). Letters that no recording shows are stood in
for by a real letter of similar shape: E is the L with its foot copied up as top and middle
bar, i the l, x the z, d the o, G and A the B, 6 the 3.
"""

from collections.abc import Sequence
from functools import cache

import numpy as np
from frames import data

from cocbot.geometry import Frame
from cocbot.upgrade_vision import _text_mask

# The rows of a bar crop that hold the banner's letters (the crop is pasted at y 515).
FIRST_ROW, LAST_ROW = 4, 34
TOP = 515 + FIRST_ROW
CENTRE_X = 600
LETTER_GAP = 2
BRACKET_GAP = 11
NUMBER_GAP = 12
# Gaps between letter pairs as "Mauer (Level 13)" shows them (the other banners differ by
# a pixel at most).
PAIR_GAPS = {"Ma": 2, "au": 3, "ue": 2, "er": 2, "(L": 4, "Le": 2, "ev": 2, "ve": 1, "el": 3}

# Glyph -> (bar crop, first column, width), measured on the crops' letter masks.
_CUTS = {
    "M": ("bar_s5x10", 197, 24),
    "a": ("bar_s5x10", 223, 16),
    "u": ("bar_s5x10", 242, 15),
    "e": ("bar_s5x10", 259, 17),
    "r": ("bar_s5x10", 278, 16),
    "(": ("bar_s5x10", 305, 8),
    "L": ("bar_s5x10", 317, 13),
    "v": ("bar_s5x10", 350, 16),
    "l": ("bar_s5x10", 387, 5),
    "1": ("bar_s5x10", 404, 7),
    "3": ("bar_s5x10", 414, 18),
    ")": ("bar_s5x10", 435, 8),
    "2": ("bar_live12", 416, 14),
    "B": ("bar_s5x18", 54, 20),
    "o": ("bar_s5x18", 75, 16),
    "g": ("bar_s5x18", 93, 16),
    "n": ("bar_s5x18", 131, 17),
    "z": ("bar_s5x18", 235, 12),
    "m": ("bar_s5x18", 342, 21),
}
_STAND_INS = {"i": "l", "x": "z", "d": "o", "G": "B", "A": "B", "6": "3"}


@cache
def _glyph(char: str) -> tuple[Frame, np.ndarray]:
    """The colours and the letter mask (bool) of ``char``, the banner's rows high."""
    if char == "E":
        image, mask = (part.copy() for part in _glyph("L"))
        foot = np.flatnonzero(mask.all(axis=1))[:4]
        top = np.flatnonzero(mask.any(axis=1))[0]
        middle = (top + foot[0]) // 2 - 1
        for start, length in ((top, mask.shape[1]), (middle, mask.shape[1] - 2)):
            image[start : start + 4, :length] = image[foot, :length]
            mask[start : start + 4, :length] = mask[foot, :length]
        return image, mask
    name, x, width = _CUTS[_STAND_INS.get(char, char)]
    image = data(f"upgrade/{name}.png")[FIRST_ROW:LAST_ROW, x : x + width]
    return image, _text_mask(image) > 0


def _gap(previous: str, char: str) -> int:
    if previous == " ":
        return 0
    if char == " ":
        return NUMBER_GAP
    if char == "(":
        return BRACKET_GAP
    return PAIR_GAPS.get(previous + char, LETTER_GAP)


def put_banner(frame: Frame, text: str, jitter: Sequence[int] = ()) -> Frame:
    """``frame`` with the cream letters of ``text`` (only letters, the map stays between
    them) where the game draws a selection's banner. Spaces other than the one before
    the level number are not supported: the "(" brings its own gap. ``jitter`` is added
    to the gaps in turn (the game's spacing varies by a pixel)."""
    parts: list[tuple[int, str]] = []
    x, previous = 0, " "
    for index, char in enumerate(text.replace(" (", "(")):
        x += _gap(previous, char) + (jitter[index - 1] if 0 < index <= len(jitter) else 0)
        if char != " ":
            parts.append((x, char))
            x += _glyph(char)[1].shape[1]
        previous = char
    left = CENTRE_X - x // 2
    for offset, char in parts:
        image, mask = _glyph(char)
        area = frame[TOP : TOP + mask.shape[0], left + offset : left + offset + mask.shape[1]]
        area[mask] = image[mask]
    return frame
