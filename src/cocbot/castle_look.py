"""The clan castle in the army editor and the window "Request Reinforcements". Pure: no input.

Live 26.12.2026: the green button right of the castle row shows a white bubble with a "+" while
a request is free. After a request the same button shows a price in gems and the time left, and a
tap on it would spend them: only the "+" makes it a button (``request_free``). The window behind
it shows the text of the last request. A tap into the field empties it, and only an empty field
is sent (``text_empty``): the bot writes nothing to the clan.

How full the castle is (``castle_fill``), 27.12.2026: the counters count troops that are only
wished for, too ("55/55"). Their cards are dim. A red "!" always stands behind the counters while
one of them is below its most, and sometimes when cards are only wished for: that it is missing
proves nothing. "Add" is grey when there is nothing to add. That needs no number, so it holds
for every town hall.
"""

from enum import StrEnum
from functools import cache

import numpy as np

from cocbot import scaled
from cocbot.geometry import Frame, Region, Size
from cocbot.vision import TEMPLATES_DIR, Template, difference, load_template, match_in_region

FRAME = Size(1200, 750)
MIN_SCORE, MAX_DIFF = 0.9, 18.0
# On a 16:9 screen the long title lies between two rows of pixels and is softer (live 27.12.2026:
# 0.88 and 20). The word "Send" has to be there as usual.
WIDE_TITLE = 0.8, 24.0
# The bubble of the button, the title of the window and the word on its green button.
BUBBLE = Region(1063, 529, 48, 40)
# While the text field has the focus the window stands up to 20 px higher.
TITLE = Region(372, 66, 456, 70)
SEND = Region(682, 456, 100, 72)
# The inside of the text field, below the top of the title's template. Its caret, at the left
# edge, is the only dark thing in it that is no text.
FIELD = Region(352, 234, 494, 90)
CARET_RIGHT = 364
INK = 170
MAX_INK = 3
# The row of the clan castle: its cards below their "x3", through a window that slides from the
# left by one pixel: many cards overlap, and a dim one between lit ones shows only 25 px or so.
# The bare floor is up to 110 bright, a dim card up to 185, a lit one from 200. The edge of a
# lit card can look dim at one place, but not at two next to each other.
CARDS = Region(535, 572, 360, 50)
STRIP = 20
FLOOR, LIT = 125, 195
# Between the counters and the bin: the "!" is a red box this many pixels high at least.
WARNING = Region(590, 512, 280, 24)
RED = (np.array((60, 60, 200)), np.array((130, 130, 255)))
RED_ROWS = 10
# White while there is something in the castle, else dim.
BIN = Region(878, 514, 18, 20)
BIN_WHITE = 220
# Plain parts of the buttons "Add" and "ask the clan", which are green or grey.
ADD = Region(918, 573, 88, 6)
ASK = Region(1026, 570, 8, 10)
# So much higher at least stands the window once a tap into the field took effect.
RISE = 6


class Fill(StrEnum):
    FULL = "full"
    NOT_FULL = "not_full"
    # Another tab, a window above it, or marks that do not go together.
    UNKNOWN = "unknown"


@cache
def _template(name: str) -> Template:
    return load_template(TEMPLATES_DIR / "castle" / f"{name}.png")


def _find(
    frame: Frame, name: str, region: Region, limits: tuple[float, float] = (MIN_SCORE, MAX_DIFF)
) -> int | None:
    """The top of the template in ``region``, None when it is not there."""
    if frame.shape != (FRAME.height, FRAME.width, 3):
        return None
    template = _template(name)
    match = match_in_region(frame, template, region)
    if match.score < limits[0] or difference(frame, template, match) > limits[1]:
        return None
    return match.location.y


def request_free(frame: Frame) -> bool:
    """The button asks the clan and costs nothing."""
    return _find(frame, "request_plus", BUBBLE) is not None


def request_ready(frame: Frame) -> bool:
    """``request_free``, and the button is lit: a full castle has the same "+" in grey."""
    return request_free(frame) and _colour(frame, ASK) == "green"


def _colour(frame: Frame, region: Region) -> str:
    """ "green" or "grey" of a button, "" for anything else."""
    blue, green, red = (int(n) for n in np.median(region.crop(frame).reshape(-1, 3), axis=0))
    if green >= 180 and green - max(blue, red) >= 40:
        return "green"
    level = max(blue, green, red)
    return "grey" if 140 <= level <= 185 and level - min(blue, green, red) <= 10 else ""


def castle_fill(frame: Frame) -> Fill:
    """Whether the castle holds all it has room for, on the tab "My Army" of the editor (that
    the editor is shown is for the caller to know)."""
    if frame.shape != (FRAME.height, FRAME.width, 3):
        return Fill.UNKNOWN
    add = _colour(frame, ADD)
    if not add:
        return Fill.UNKNOWN
    row = CARDS.crop(frame).max(axis=2)
    strips = np.lib.stride_tricks.sliding_window_view(row, STRIP, axis=1)
    levels = np.percentile(strips, 99, axis=(0, 2))
    dull = (levels > FLOOR) & (levels < LIT)
    dim = bool(np.any(dull[1:] & dull[:-1]))
    crop = WARNING.crop(frame)
    red = np.all((crop >= RED[0]) & (crop <= RED[1]), axis=2).sum(axis=0)
    if levels[0] < LIT or dim or add == "green" or int(red.max()) >= RED_ROWS:
        return Fill.NOT_FULL
    return Fill.FULL if int(BIN.crop(frame).max()) >= BIN_WHITE else Fill.UNKNOWN


def window_top(frame: Frame) -> int | None:
    """The upper edge of the title of the open window."""
    limits = WIDE_TITLE if scaled.wide() else (MIN_SCORE, MAX_DIFF)
    top = _find(frame, "request_title", TITLE, limits)
    return top if top is not None and _find(frame, "request_send", SEND) is not None else None


def request_window(frame: Frame) -> bool:
    return window_top(frame) is not None


def field_taken(frame: Frame, before: int) -> bool:
    """The tap into the field worked: the window rose from ``before``, and no text is left."""
    top = window_top(frame)
    return top is not None and top <= before - RISE and text_empty(frame)


def text_empty(frame: Frame) -> bool:
    """No text in the field of the open window (the caret at its beginning does not count)."""
    top = window_top(frame)
    if top is None:
        return False
    dark = Region(FIELD.x, top + FIELD.y, FIELD.w, FIELD.h).crop(frame).max(axis=2) < INK
    text = dark[:, CARET_RIGHT - FIELD.x :]
    return int(np.count_nonzero(text)) <= MAX_INK
