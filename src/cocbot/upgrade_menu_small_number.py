"""The small white numbers on the buttons of a wall bar. Pure, no input.

The game writes a price that is long smaller than "250 000": the total of a whole row of
walls (``upgrade_menu_wall_row``, live 22.12.) and the eight digits of one wall at town
hall 18 and 19 ("10 000 000", live 27.12.). The digits of ``counters`` do not fit those.
"""

from functools import cache

import cv2
import numpy as np

from cocbot.errors import VisionError
from cocbot.geometry import Frame
from cocbot.images import read_image
from cocbot.vision import TEMPLATES_DIR

# The total is written smaller than a single price (digits 6.5 px high, 1 px apart), too
# small for ``counters``: enlarged, cut at several levels of white, each digit compared
# with the game font's digits by its shape.
TOTAL_ZOOM = 6
TOTAL_WHITE = (190, 200, 210, 225, 240)
TOTAL_HEIGHT = (5.0, 10.0)
# A digit is at most about as wide as high; two that touch are twice as wide.
TOTAL_MAX_RATIO = 1.15
TOTAL_LEVEL = 1.2
# Glints on the button, about 1 px wide, are no digit: a "1" is 2.2 px and wider.
TOTAL_MIN_WIDTH = 1.5
TOTAL_GAP, TOTAL_GAP_GROUP = (0.1, 2.6), (2.7, 7.0)
MAX_RIM_OVERLAP = 2.0
SHARPEN = 0.5
SHAPE = (12, 16)
# Live totals: right digits at 0.47 and more, at least 0.16 before the next one.
MIN_SHAPE_SCORE, MIN_SHAPE_MARGIN = 0.45, 0.12


@cache
def _shapes() -> dict[str, tuple[np.ndarray, float]]:
    """Each digit of the game font cut to its ink at SHAPE, and its width by its height."""
    shapes = {}
    for digit in "0123456789":
        image = read_image(TEMPLATES_DIR / "digits" / f"{digit}.png", cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise VisionError(f"cannot read the digit template {digit}")
        ys, xs = np.nonzero(image > 128)
        ink = image[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
        shapes[digit] = (_shape(ink), ink.shape[1] / ink.shape[0])
    return shapes


def _shape(ink: np.ndarray) -> np.ndarray:
    method = cv2.INTER_AREA if ink.shape[0] > SHAPE[1] else cv2.INTER_CUBIC
    return cv2.resize(ink.astype(np.float32), SHAPE, interpolation=method).ravel()


def _shape_digit(ink: np.ndarray) -> str | None:
    seen, ratio = _shape(ink), ink.shape[1] / ink.shape[0]
    scores = sorted(
        (
            (float(np.corrcoef(seen, known)[0, 1]) - abs(ratio - width) / 2, digit)
            for digit, (known, width) in _shapes().items()
        ),
        reverse=True,
    )
    if scores[0][0] < MIN_SHAPE_SCORE or scores[0][0] - scores[1][0] < MIN_SHAPE_MARGIN:
        return None
    return scores[0][1]


def _read_total(label: np.ndarray, white: int) -> int | None:
    """The one number on ``label`` (its darkest channel, enlarged) at a white level."""
    count, _, stats, _ = cv2.connectedComponentsWithStats(
        (label >= white).astype(np.uint8), connectivity=4
    )
    parts = sorted(
        tuple(int(v) / TOTAL_ZOOM for v in stats[i][:4])
        for i in range(1, count)
        if stats[i][cv2.CC_STAT_HEIGHT] >= TOTAL_HEIGHT[0] * TOTAL_ZOOM
    )
    high, wide = label.shape[0] / TOTAL_ZOOM, label.shape[1] / TOTAL_ZOOM
    # The button's pale rim runs along the label's border; a digit cut by it is refused.
    # A glint clear of that border is dropped (live 23.12.: right of "1 250 000").
    parts = [
        (x, y, w, h)
        for x, y, w, h in parts
        if w >= TOTAL_MIN_WIDTH or x <= 0 or y <= 0 or x + w >= wide
    ]
    inner = [(x, y, w, h) for x, y, w, h in parts if x > 0 and y > 0 and x + w < wide]
    if not inner:
        return None
    rows = (min(p[1] for p in inner), max(p[1] + p[3] for p in inner))
    for x, y, w, h in parts:
        cut = (x, y, w, h) not in inner
        if cut and w <= TOTAL_HEIGHT[1] and min(y + h, rows[1]) - max(y, rows[0]) > MAX_RIM_OVERLAP:
            return None
    text = ""
    for index, (x, y, w, h) in enumerate(inner):
        if h > TOTAL_HEIGHT[1] or w > TOTAL_MAX_RATIO * h or y + h >= high:
            return None  # two digits that touch, or no digit
        if rows[1] - (y + h) > TOTAL_LEVEL or y - rows[0] > TOTAL_LEVEL:
            return None
        if index:
            gap = x - (inner[index - 1][0] + inner[index - 1][2])
            split = (len(inner) - index) % 3 == 0
            low, most = TOTAL_GAP_GROUP if split else TOTAL_GAP
            if not low <= gap <= most:
                return None
        box = [round(v * TOTAL_ZOOM) for v in (x, y, w, h)]
        digit = _shape_digit(label[box[1] : box[1] + box[3], box[0] : box[0] + box[2]])
        if digit is None:
            return None
        text += digit
    return None if text[0] == "0" else int(text)


def read_small_number(label: Frame) -> int | None:
    """The number on ``label``, the price label of a button: read alike at two white levels
    at least, and never otherwise at another."""
    label = label.min(axis=2)
    # Sharpened: the dark seam between two digits is one soft pixel.
    label = cv2.addWeighted(label, 1 + SHARPEN, cv2.GaussianBlur(label, (0, 0), 1.0), -SHARPEN, 0)
    label = cv2.resize(label, None, fx=TOTAL_ZOOM, fy=TOTAL_ZOOM, interpolation=cv2.INTER_CUBIC)
    found = [value for w in TOTAL_WHITE if (value := _read_total(label, w)) is not None]
    return found[0] if len(found) >= 2 and len(set(found)) == 1 else None
