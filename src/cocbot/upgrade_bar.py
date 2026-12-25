"""The hammer icons of a selected building's button bar on the village. Pure, no input.

The "Upgrade" buttons of the bar are found by their hammer (``upgrade/bar_hammer.png``,
cut from the gold button of s5x_10). A button's body is translucent: the map shows
through it, so the whole template scored 0.82 on the elixir button of the live wall bar
of 19.12. (captures/en/wall, "Wall (Level 13)", both prices 1 000 000) and the button
was not found. Only the hammer's own pixels count (``hammer_mask``: not the button's
beige, above the label): 1.0 on the gold button and 0.95 on the elixir one there, as on
every committed bar.
"""

from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.geometry import Frame, Point, Region
from cocbot.vision import TEMPLATES_DIR, Template, load_template

# The beige body of a bar button (BGR), measured on s5x_10 at (652, 640).
BEIGE = (155, 198, 215)
HAMMER = "upgrade/bar_hammer.png"
HAMMER_MIN_SCORE = 0.85
HAMMER_MAX_DIFF = 25.0
# A template pixel this far from BEIGE (in any channel) is the hammer's.
HAMMER_BEIGE_DISTANCE = 40
# The template's rows from this one down hold the top of the label ("Verbessern" where
# it was cut, "Upgrade" in the English game): not the hammer.
HAMMER_ROWS = 34


@cache
def _template() -> Template:
    return load_template(TEMPLATES_DIR / HAMMER)


@cache
def hammer_mask() -> np.ndarray:
    """1 on the hammer's pixels of the template, 0 elsewhere (three channels)."""
    image = _template().image.astype(np.int16)
    mask = np.abs(image - np.array(BEIGE, np.int16)).max(axis=2) > HAMMER_BEIGE_DISTANCE
    mask[HAMMER_ROWS:] = False
    return np.dstack([mask.astype(np.uint8)] * 3)


def hammer_peaks(frame: Frame, row: Region) -> list[Point]:
    """Top-left corners of the hammer icons in ``row``, strongest first."""
    image = _template().image
    mask = hammer_mask()
    result = cv2.matchTemplate(row.crop(frame), image, cv2.TM_CCOEFF_NORMED, mask=mask)
    result = np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)
    height, width = image.shape[:2]
    found: list[Point] = []
    for y, x in sorted(
        zip(*np.nonzero(result >= HAMMER_MIN_SCORE), strict=True), key=lambda p: -result[p]
    ):
        point = Point(row.x + int(x), row.y + int(y))
        if any(abs(point.x - p.x) < width and abs(point.y - p.y) < height for p in found):
            continue
        patch = frame[point.y : point.y + height, point.x : point.x + width]
        if scaled.allowed(float(cv2.absdiff(patch, image)[mask > 0].mean())) <= HAMMER_MAX_DIFF:
            found.append(point)
    return found
