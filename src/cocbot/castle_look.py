"""The clan castle in the army editor and the window "Request Reinforcements". Pure: no input.

Live 26.12.2026: the green button right of the castle row shows a white bubble with a "+" while
a request is free. After a request the same button shows a price in gems and the time left, and a
tap on it would spend them: only the "+" makes it a button (``request_free``). The window behind
it shows the text of the last request. A tap into the field empties it, and only an empty field
is sent (``text_empty``): the bot writes nothing to the clan.
"""

from functools import cache

import numpy as np

from cocbot.geometry import Frame, Region, Size
from cocbot.vision import TEMPLATES_DIR, Template, difference, load_template, match_in_region

FRAME = Size(1200, 750)
MIN_SCORE, MAX_DIFF = 0.9, 18.0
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
# So much higher at least stands the window once a tap into the field took effect.
RISE = 6


@cache
def _template(name: str) -> Template:
    return load_template(TEMPLATES_DIR / "castle" / f"{name}.png")


def _find(frame: Frame, name: str, region: Region) -> int | None:
    """The top of the template in ``region``, None when it is not there."""
    if frame.shape != (FRAME.height, FRAME.width, 3):
        return None
    template = _template(name)
    match = match_in_region(frame, template, region)
    if match.score < MIN_SCORE or difference(frame, template, match) > MAX_DIFF:
        return None
    return match.location.y


def request_free(frame: Frame) -> bool:
    """The button asks the clan and costs nothing."""
    return _find(frame, "request_plus", BUBBLE) is not None


def window_top(frame: Frame) -> int | None:
    """The upper edge of the title of the open window."""
    top = _find(frame, "request_title", TITLE)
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
