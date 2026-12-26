"""The names in the panel of the night village, by letter masks (no OCR).

``assets/templates/night/names/<id>.png``: the white letters of a row's name, cut on
23.12.2026. As at home (``upgrade_menu_names``, whose helpers are used) a name counts only
whole: it starts at the names' column, ends where its mask ends, and nothing follows but
"x N" and the time. So "Double Cannon" is never "Cannon". A name without a mask is never
matched: such a row is unknown and left alone (``UNSEEN``).
"""

from dataclasses import dataclass, field
from functools import cache

import cv2
import numpy as np

from cocbot.geometry import Frame, Region
from cocbot.night_config import LAB_NAMES, UPGRADE_NAMES
from cocbot.scaled_lines import read_line
from cocbot.upgrade_menu_layout import NAME_ANCHOR, NAME_BAND, NAME_END_GAP, NAME_X
from cocbot.upgrade_menu_names import (
    END_INK,
    END_SLACK,
    SHIFT,
    _load_mask,
    _mask_score,
    _without_specks,
    letter_mask,
    read_count,
)
from cocbot.vision import TEMPLATES_DIR

WALL, ARMY_CAMP, SHACK = "wall", "army_camp", "botos_shack"
STAR_LABORATORY, BUILDER_HALL = "star_laboratory", "builder_hall"
BATTLE_MACHINE = "battle_machine"
NAMES = (WALL, ARMY_CAMP, SHACK, *UPGRADE_NAMES, *LAB_NAMES)
# Not on any picture so far: no mask, so these rows are read as unknown.
UNSEEN = frozenset({"elixir_storage", "gold_mine", "elixir_collector", "night_witch"})

ANCHOR_PX = 4
MIN_SCORE = 0.82
MIN_MARGIN = 0.05

# The time stands in the last pixels of the name line, this far from what is before it.
TIME_X = 60
TIME_GAP = 25

# The window "Upgrade to level N?" writes the name 1.47 times as large, in cream on white,
# over the top of the building.
DIALOG_NAME = Region(215, 145, 305, 45)
DIALOG_SCALES = (1.45, 1.47, 1.49)
DIALOG_SCORE = 0.7
DIALOG_MARGIN = 0.12
DIALOG_WIDTH_PX = 8


@dataclass(frozen=True)
class NightName:
    name: str | None
    count: int | None = None
    reason: str = ""
    score: float = field(default=0.0, compare=False)


def _time_start(columns: np.ndarray) -> int:
    """Where the time starts at the right end of the name line ("1d 12H" is wide here):
    the first text in its last TIME_X pixels with a wide gap in front of it; else the line's end."""
    ink = np.nonzero(columns)[0]
    for before, start in zip(ink, ink[1:], strict=False):
        if start - before > TIME_GAP and start >= len(columns) - TIME_X:
            return int(start)
    return len(columns)


@cache
def mask(name: str) -> np.ndarray | None:
    return _load_mask(str(TEMPLATES_DIR / "night" / "names" / f"{name}.png"))


def row_name(frame: Frame, top: int, anchor: int = NAME_ANCHOR) -> NightName:
    """The name of the row whose box starts at ``top``; its first letter is at ``anchor``."""
    return read_line(
        frame,
        top,
        anchor,
        NAME_X[1] - TIME_X,
        lambda rows, y: _row_name(rows, y, anchor),
        lambda name: (name.score, name.name and (name.name, name.count)),
        key=("night", TEMPLATES_DIR),
    )


def _row_name(frame: Frame, top: int, anchor: int) -> NightName:
    y0, y1 = top + NAME_BAND[0] - SHIFT, top + NAME_BAND[1] + SHIFT
    left = anchor - ANCHOR_PX
    if y0 < 0 or y1 > frame.shape[0]:
        return NightName(None, reason="outside the frame")
    band = _without_specks(letter_mask(frame[y0:y1, left : NAME_X[1]]))
    columns = band[SHIFT:-SHIFT].any(axis=0)
    if not columns.any():
        return NightName(None, reason="no name")
    first = int(np.argmax(columns))
    if first > 2 * ANCHOR_PX or columns[0]:
        return NightName(None, reason=f"the text starts at x {left + first}")
    hits: list[tuple[float, int, str]] = []
    for name in NAMES:
        letters = mask(name)
        hit = None if letters is None else _mask_score(band, first, letters)
        if hit is not None:
            hits.append((hit[0], hit[1] + letters.shape[1], name))
    hits.sort(reverse=True)
    if not hits or hits[0][0] < MIN_SCORE:
        return NightName(None, reason="no name fits", score=hits[0][0] if hits else 0.0)
    score, end, name = hits[0]
    if len(hits) > 1 and score - hits[1][0] < MIN_MARGIN:
        return NightName(None, reason=f"{name} or {hits[1][2]}")
    ink = np.nonzero(columns[end - END_INK : end + END_SLACK])[0]
    if len(ink) == 0:
        return NightName(None, reason=f"{name} does not end there")
    end = end - END_INK + int(ink[-1]) + 1
    if columns[end : end + NAME_END_GAP].any():
        return NightName(None, reason=f"{name} does not end there")
    limit = left + _time_start(columns)
    if not columns[end + NAME_END_GAP : limit - left].any():
        return NightName(name, 1, score=score)
    found, count = read_count(frame, top, left + end, limit)
    if not found:
        return NightName(None, reason=f"text after {name}")
    return NightName(name, count, score=score)


@cache
def _dialog_mask(name: str, scale: float) -> np.ndarray | None:
    letters = mask(name)
    if letters is None:
        return None
    large = cv2.resize(letters, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    return (large >= 0.5).astype(np.float32)


def dialog_name(frame: Frame) -> str | None:
    """The one name the upgrade window shows; None when unsure."""
    pixels = DIALOG_NAME.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    cream = (red >= 244) & (green >= 240) & (blue >= 170) & (blue <= 240)
    text = _without_specks(cream.astype(np.float32))
    if not text.any():
        return None
    hits = []
    for name in NAMES:
        best = (0.0, 0, 0)
        for scale in DIALOG_SCALES:
            letters = _dialog_mask(name, scale)
            if letters is None or letters.shape[1] > text.shape[1]:
                continue
            result = np.nan_to_num(cv2.matchTemplate(text, letters, cv2.TM_CCOEFF_NORMED))
            _, score, _, (x, _) = cv2.minMaxLoc(result)
            best = max(best, (float(score), int(x), letters.shape[1]))
        hits.append((*best, name))
    hits.sort(reverse=True)
    (score, x, width, name), second = hits[0], hits[1]
    if score < DIALOG_SCORE or score - second[0] < DIALOG_MARGIN:
        return None
    # A longer name that holds this one has letters beside it, on the line of the letters.
    line = text[8:32].any(axis=0)
    beside = (
        line[max(x - 60, 0) : max(x - DIALOG_WIDTH_PX, 0)].any()
        or line[x + width + DIALOG_WIDTH_PX : x + width + 60].any()
    )
    return None if beside else name
