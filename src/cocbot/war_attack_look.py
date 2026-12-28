"""The lit "Attack!" of the panel of an enemy base. Pure: no input.

On the Battle Day the button was seen grey only, by a "War Spectator". A lit one is taken for
one when the word stands there in the same white letters and what is behind them has a colour.
Which colour does not matter, nor the size of the word within ``SCALES``: the other lit
"Attack!" of the game is 1.4 times as big. Anything else is no button.
"""

from functools import cache

import cv2
import numpy as np

from cocbot.geometry import Frame, Point, Region
from cocbot.vision import TEMPLATES_DIR, load_template
from cocbot.war_layout import FRAME
from cocbot.war_names import white_ink

# The middle of the panel between its arrows, above the button "Scout".
SEARCH = Region(560, 562, 262, 84)
SCALES = tuple(round(0.9 + 0.05 * n, 2) for n in range(12))
# The word against itself on another button and in another size: 0.88 and more; another word
# in white: 0.54.
MIN_WORD = 0.85
# White that covers so much more or less than the word is something else.
INK_SHARE = (0.75, 1.3)
# The fill of the button: neither its letters nor their black outline. Grey has no colour.
FILL_LIGHT = 90
MIN_FILL, MIN_COLOR = 0.2, 0.35


@cache
def _words() -> tuple[np.ndarray, ...]:
    word = white_ink(load_template(TEMPLATES_DIR / "war" / "attack_grey_day.png").image)
    return tuple(
        cv2.resize(
            word, None, fx=scale, fy=scale,
            interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC,
        )
        for scale in SCALES
    )  # fmt: skip


def _colored(crop: Frame) -> bool:
    most, least = crop.max(axis=2).astype(int), crop.min(axis=2).astype(int)
    fill = (most >= FILL_LIGHT) & (least < 200)
    if fill.mean() < MIN_FILL:
        return False
    return float(np.median((most[fill] - least[fill]) / most[fill])) >= MIN_COLOR


def attack_button(frame: Frame) -> Point | None:
    """The middle of the word "Attack!" on a lit button; None when it is not there for certain.
    That a panel is open, and which one, is the caller's look."""
    if frame.shape != (FRAME.height, FRAME.width, 3):
        return None
    crop = np.ascontiguousarray(SEARCH.crop(frame))
    ink = white_ink(crop)
    best, found = MIN_WORD, None
    for word in _words():
        height, width = word.shape
        scores = cv2.matchTemplate(ink, word, cv2.TM_CCOEFF_NORMED)
        # Without this a place with nothing on it scores anything.
        there = cv2.boxFilter(ink, -1, (width, height), anchor=(0, 0), normalize=False)
        there = there[: scores.shape[0], : scores.shape[1]] / float(word.sum())
        scores = np.where((there >= INK_SHARE[0]) & (there <= INK_SHARE[1]), scores, 0)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score >= best:
            best, found = score, Region(x, y, width, height)
    if found is None or not _colored(found.crop(crop)):
        return None
    return Point(SEARCH.x + found.x + found.w // 2, SEARCH.y + found.y + found.h // 2)
