"""The title of an upgrade dialog: "<Name> auf Level <N> verbessern?". Pure, no input.

The game shrinks the whole title to fit its bar, so nothing is compared at the size it
is drawn: the yellow word "Level" gives the scale (its width over REF_LEVEL_W, the
width in the widest captured title, s5x_12), and every part is compared at the reference
scale (``normalize``). Measured on three captured titles (s5x_12 "Mauer", s5x_17
"Bogenschützenturm", c5_hero_queen "Bogenschützen-Königin"): scales 1.0, 0.92, 0.87.

* "Level" and the number are the only yellow words of the title (yellow: red 200+,
  green 150+, blue 120 or less; the digits are 51,204,255 BGR).
* The number is read by the counters' digit reader: yellow kept, scaled to white, the
  strip shrunk to the counters' size (0.6 reads all three captured sizes; each factor of
  DIGIT_SCALES is tried and every number read must be the same one).
* The name: the soft white-letter mask of "<Name> auf" (``menu/title_<id>.png``, cut at
  the reference scale) must end NAME_GAP_REF (+-SHIFT) columns left of "Level" and fit
  with a correlation of at least the spec's minimum. No letter may lie left of it (the
  name starts the title; LEFT_SLACK columns for the scale's rounding):
  "Multi-Bogenschützenturm" is no "Bogenschützenturm".
* "verbessern?" (``menu/title_suffix_de.png``) follows the number, and nothing after it.

A missing mask gives the score 0.0: a name never captured never passes.
"""

from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot.counters import load_digit_templates, read_left_number
from cocbot.errors import VisionError
from cocbot.geometry import Frame
from cocbot.upgrade_layout import TITLE_BAND
from cocbot.vision import TEMPLATES_DIR

REF_LEVEL_W = 86
# "Level" is this wide in a frame (the game draws it 75..86 px wide in the captures).
LEVEL_W = (60, 100)
# Columns of one word are at most WORD_GAP apart; words are further apart.
WORD_GAP = 5
# Rows of the compared band around "Level", at the reference scale.
BAND_ABOVE, BAND_BELOW = 8, 8
# Normalized columns between the end of "auf" and "Level" (12.6, 12.0, 13 measured).
NAME_GAP_REF = 13
SHIFT = 5
LEFT_SLACK = 6
# Soft letter value: min channel scaled from SOFT_LOW..255 to 0..1; ink from INK on.
SOFT_LOW = 100
INK = 0.5
DIGIT_SCALES = (0.55, 0.6, 0.65)
DIGIT_MARGIN = 6
DIGIT_MAX_BLUE = 150
DIGIT_TINT = (204, 204, 204)
# The suffix starts this many normalized columns after the number (16, 14, 16 measured).
SUFFIX_GAP_REF = (8, 26)
# "Level" (a hard mask) and "verbessern?" are compared after scaling: 0.82..1.0 on
# the three titles.
MIN_SHAPE_SCORE = 0.75
MAX_LEVEL = 120


@dataclass(frozen=True)
class Title:
    """What the title says around its name: the scale, the level, and the normalized
    white band left of "Level" (``name_band``), where the name is compared."""

    scale: float
    level: int | None
    name_band: np.ndarray
    reason: str = ""


def soft_white(image: Frame) -> np.ndarray:
    low = image.min(axis=2).astype(np.float32)
    return np.clip((low - SOFT_LOW) / (255 - SOFT_LOW), 0, 1)


def yellow(image: Frame) -> np.ndarray:
    pixels = image.astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    return (red >= 200) & (green >= 150) & (blue <= 120)


def words(columns: np.ndarray) -> list[tuple[int, int]]:
    """Runs of True columns as (start, end) words; runs at most WORD_GAP apart join."""
    found: list[tuple[int, int]] = []
    start = None
    for x, on in enumerate([*columns.tolist(), False]):
        if on and start is None:
            start = x
        if not on and start is not None:
            if found and start - found[-1][1] <= WORD_GAP:
                found[-1] = (found[-1][0], x)
            else:
                found.append((start, x))
            start = None
    return found


def normalize(image: np.ndarray, scale: float) -> np.ndarray:
    """``image`` (float) brought from ``scale`` to the reference scale."""
    if abs(scale - 1.0) < 1e-3:
        return image.astype(np.float32)
    return cv2.resize(
        image.astype(np.float32), None, fx=1 / scale, fy=1 / scale, interpolation=cv2.INTER_AREA
    )


@cache
def _load_mask(path: str) -> np.ndarray | None:
    image = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    if image is None:
        return None
    return image.astype(np.float32) / 255


def mask(name: str) -> np.ndarray | None:
    # TEMPLATES_DIR is looked up at each call (tests point it at a copy).
    return _load_mask(str(TEMPLATES_DIR / "menu" / f"{name}.png"))


@cache
def _digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


def best_fit(band: np.ndarray, tpl: np.ndarray) -> tuple[float, int]:
    """The best correlation of ``tpl`` anywhere in ``band`` and its column."""
    if tpl.shape[0] > band.shape[0] or tpl.shape[1] > band.shape[1] or band.std() == 0:
        return 0.0, 0
    result = np.nan_to_num(cv2.matchTemplate(band, tpl, cv2.TM_CCOEFF_NORMED))
    _, score, _, location = cv2.minMaxLoc(result)
    return float(score), int(location[0])


def _read_level(band: Frame, start: int, end: int) -> int | None:
    """The yellow number between ``start`` and ``end``: read at each of DIGIT_SCALES;
    the reads that give a number must all give the same one."""
    x0, x1 = max(start - DIGIT_MARGIN, 0), min(end + DIGIT_MARGIN, band.shape[1])
    strip = band[:, x0:x1]
    # White letters (blue 150+) go; the yellow digits and their dark outline stay.
    kept = np.where(strip[:, :, 0] <= DIGIT_MAX_BLUE, strip[:, :, 1], 0).astype(np.uint8)
    grey = np.dstack([kept, kept, kept])
    reads = set()
    for factor in DIGIT_SCALES:
        small = cv2.resize(grey, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
        level = read_left_number(np.ascontiguousarray(small), _digits(), tint=DIGIT_TINT)
        if level is not None:
            reads.add(level)
    if len(reads) != 1:
        return None
    level = reads.pop()
    return level if 1 <= level <= MAX_LEVEL else None


def _fail(reason: str) -> Title:
    return Title(1.0, None, np.zeros((1, 1), np.float32), reason)


def read_title(frame: Frame) -> Title:
    """The scale, the level and the name band of the dialog title; ``reason`` says why
    not when the title does not have the shape "<...> Level <N> verbessern?"."""
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.dtype != np.uint8:
        raise VisionError("a dialog frame must be a uint8 BGR image")
    band = TITLE_BAND.crop(frame)
    gold = yellow(band)
    found = words(gold.any(axis=0))
    if len(found) != 2:
        return _fail(f"{len(found)} yellow words in the title")
    (lx0, lx1), (dx0, dx1) = found
    if not LEVEL_W[0] <= lx1 - lx0 <= LEVEL_W[1]:
        return _fail("no Level word")
    scale = (lx1 - lx0) / REF_LEVEL_W
    rows = np.nonzero(gold[:, lx0:lx1].any(axis=1))[0]
    top = max(int(round(rows[0] - BAND_ABOVE * scale)), 0)
    bottom = min(int(round(rows[-1] + 1 + BAND_BELOW * scale)), band.shape[0])
    white = soft_white(band[top:bottom])
    level_tpl = mask("title_level_de")
    word = normalize(gold[top:bottom, max(lx0 - 2, 0) : lx1 + 2].astype(np.float32), scale)
    if level_tpl is None or best_fit(word, level_tpl)[0] < MIN_SHAPE_SCORE:
        return _fail("no Level word")
    level = _read_level(band[top:bottom], dx0, dx1)
    after = normalize(white[:, dx1:], scale)
    suffix = mask("title_suffix_de")
    columns = (after >= INK).any(axis=0)
    rest = words(columns)
    if suffix is None or len(rest) != 1:
        return _fail("no verbessern? after the level")
    start, end = rest[0]
    if not SUFFIX_GAP_REF[0] <= start <= SUFFIX_GAP_REF[1]:
        return _fail("no verbessern? after the level")
    score, _ = best_fit(after[:, max(start - SHIFT, 0) : end + SHIFT], suffix)
    if score < MIN_SHAPE_SCORE:
        return _fail("no verbessern? after the level")
    name_band = normalize(white[:, :lx0], scale)
    reason = "" if level is not None else "level not read"
    return Title(scale, level, name_band, reason)


def name_score(title: Title, name_id: str) -> float:
    """How well the title's name is the name of ``name_id``; 0.0 when its mask is
    missing, when it is not where the name must end, or when letters lie left of it."""
    tpl = mask(f"title_{name_id}")
    band = title.name_band
    if tpl is None or tpl.shape[0] > band.shape[0]:
        return 0.0
    right = band.shape[1] - NAME_GAP_REF
    left = right - tpl.shape[1] - SHIFT
    if left < 0:
        return 0.0
    window = band[:, left : right + SHIFT]
    score, column = best_fit(window, tpl)
    start = left + column
    if (band[:, : max(start - LEFT_SLACK, 0)] >= INK).any():
        return 0.0
    return score
