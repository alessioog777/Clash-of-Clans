"""The title of an upgrade dialog: "Upgrade <Name> to Level <N>?". Pure, no input.

The game runs in English. The game shrinks the whole title to fit its bar, so nothing
is compared at the size it is drawn: the yellow word "Level" gives the scale (its width
over REF_LEVEL_W, measured on the three captured English titles, e03 "Archer Tower",
e05 "Barbarian King", e08 "Wall": 87, 87 and 88 px), and every part is compared at the
reference scale (``normalize``).

* "Level" and "<N>?" are the only yellow words of the title (yellow: red 200+, green
  150+, blue 120 or less). The question mark is the last run of yellow columns of the
  number word (a gap of two columns before it on every capture) and must fit
  ``menu/title_question_en.png``; the digits are the columns before it.
* The number is read by the counters' digit reader: yellow kept, scaled to white, the
  strip shrunk to the counters' size (each factor of DIGIT_SCALES is tried and every
  number read must be the same one).
* The name: the soft white-letter mask of "Upgrade <Name> to" (``menu/title_<id>.png``,
  cut at the reference scale) must end NAME_GAP_REF (+-SHIFT) columns left of "Level"
  and fit with a correlation of at least the spec's minimum. The title's first letter
  must start where the mask starts (LEFT_SLACK columns for the scale's rounding), so a
  name of another width never fits: "Upgrade Multi-Archer Tower to" is no "Upgrade
  Archer Tower to", "Upgrade Bomb to" no "Upgrade Air Bomb to" and the reverse.
  Masks are cut from the English captures (18.12.): archer_tower, barbarian_king,
  minion_prince, grand_warden, cannon, seeking_air_mine, skeleton_trap, spring_trap,
  giant_bomb, air_bomb, bomb; archer_queen (22.12.); every other one from the windows of
  a town hall 19 account (25.12.). A Spell Tower is named after its spell: only "Rage
  Spell Tower" was captured, one with another spell does not pass.
* Nothing white follows the question mark.
* "Supercharge <Name> to Charge <N>?" (a building at its last level) and "<Name> (Locked)"
  have no yellow words: they are no upgrade and never pass.

A missing mask gives the score 0.0: a name never captured never passes.
"""

import os
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import load_digit_templates, read_left_number
from cocbot.errors import VisionError
from cocbot.geometry import Frame
from cocbot.images import read_image
from cocbot.upgrade_layout import TITLE_BAND
from cocbot.vision import TEMPLATES_DIR

REF_LEVEL_W = 87
# "Level" is this wide in a frame (87..88 px in the English captures; a long name shrinks it).
LEVEL_W = (60, 100)
# Columns of one word are at most WORD_GAP apart; words are further apart.
WORD_GAP = 5
# Rows of the compared band around "Level", at the reference scale.
BAND_ABOVE, BAND_BELOW = 8, 8
# So many more in a scaled picture: the outermost yellow rows come and go with a part of a
# pixel there, and a band lower than the templates (39 rows) fits none of them.
SCALED_MARGIN = 3
# Normalized columns between the end of "to" and "Level" (13, 13, 12 measured).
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
# The question mark: its width (15..17 normalized columns measured).
QUESTION_W = (10, 22)
# "Level" and "?" (hard masks) are compared after scaling.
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


def title_scale(level_width: int) -> float:
    """The scale of a title whose word "Level" is ``level_width`` columns wide. One column
    more or less than REF_LEVEL_W is only where the word lies between two pixels: all 44
    titles of 25.12. (86..88) were drawn at one size, and 1/87 of a name of 550 columns
    would put its first letter 6 columns off."""
    return 1.0 if abs(level_width - REF_LEVEL_W) <= 1 else level_width / REF_LEVEL_W


@cache
def _load_mask(path: str) -> np.ndarray | None:
    if not os.path.isfile(path):
        return None
    image = read_image(path, cv2.IMREAD_GRAYSCALE)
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


def band_rows(level: np.ndarray, scale: float) -> tuple[int, int]:
    """The rows (first, end) of the compared band around the yellow word ``level`` (its
    columns, True where yellow, in all rows of the title band)."""
    margin = SCALED_MARGIN if scaled.active() else 0
    rows = np.nonzero(level.any(axis=1))[0]
    top = max(int(round(rows[0] - (BAND_ABOVE + margin) * scale)), 0)
    bottom = int(round(rows[-1] + 1 + (BAND_BELOW + margin) * scale))
    return top, min(bottom, level.shape[0])


def _read_level(band: Frame, start: int, end: int) -> int | None:
    """The yellow number between ``start`` and ``end`` (the question mark excluded): read
    at each of DIGIT_SCALES; the reads that give a number must all give the same one."""
    x0, x1 = max(start - DIGIT_MARGIN, 0), min(end, band.shape[1])
    strip = band[:, x0:x1]
    # White letters (blue 150+) go; the yellow digits and their dark outline stay.
    kept = np.where(strip[:, :, 0] <= DIGIT_MAX_BLUE, strip[:, :, 1], 0).astype(np.uint8)
    # The strip ends at the question mark, one column behind some digits ("3?", 25.12.). A
    # glyph at the edge of a strip is taken for cut off, but nothing is cut there.
    kept = np.pad(kept, ((0, 0), (0, DIGIT_MARGIN)))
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


def _question(gold: np.ndarray, start: int, end: int, scale: float) -> int | None:
    """Where the question mark of the number word ``start``..``end`` starts (in ``gold``),
    or None when its last run of columns is not one."""
    runs = words_strict(gold[:, start:end].any(axis=0))
    if len(runs) < 2:
        return None
    q0, q1 = runs[-1]
    tpl = mask("title_question_en")
    if tpl is None or not QUESTION_W[0] <= (q1 - q0) / scale <= QUESTION_W[1]:
        return None
    word = normalize(gold[:, start + q0 - 2 : start + q1 + 2].astype(np.float32), scale)
    if best_fit(word, tpl)[0] < MIN_SHAPE_SCORE:
        return None
    return start + q0


def words_strict(columns: np.ndarray) -> list[tuple[int, int]]:
    """Runs of True columns as (start, end); any gap ends a run."""
    found: list[tuple[int, int]] = []
    start = None
    for x, on in enumerate([*columns.tolist(), False]):
        if on and start is None:
            start = x
        if not on and start is not None:
            found.append((start, x))
            start = None
    return found


def read_title(frame: Frame) -> Title:
    """The scale, the level and the name band of the dialog title; ``reason`` says why
    not when the title does not have the shape "<...> Level <N>?"."""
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
    scale = title_scale(lx1 - lx0)
    top, bottom = band_rows(gold[:, lx0:lx1], scale)
    white = soft_white(band[top:bottom])
    level_tpl = mask("title_level_en")
    word = normalize(gold[top:bottom, max(lx0 - 2, 0) : lx1 + 2].astype(np.float32), scale)
    if level_tpl is None or best_fit(word, level_tpl)[0] < MIN_SHAPE_SCORE:
        return _fail("no Level word")
    question = _question(gold[top:bottom], dx0, dx1, scale)
    if question is None:
        return _fail("no ? after the level")
    if (normalize(white[:, dx1:], scale) >= INK).any():
        return _fail("text after the level")
    level = _read_level(band[top:bottom], dx0, question)
    name_band = normalize(white[:, :lx0], scale)
    reason = "" if level is not None else "level not read"
    return Title(scale, level, name_band, reason)


def title_known(name_id: str) -> bool:
    """Whether the title of ``name_id``'s dialog can be checked (its mask was cut)."""
    return mask(f"title_{name_id}") is not None


@cache
def _name_ids(folder: str) -> tuple[str, ...]:
    """Every id with a title mask in ``folder`` (``title_*_en.png`` are words, no names)."""
    ids = (path.stem.removeprefix("title_") for path in Path(folder).glob("title_*.png"))
    return tuple(sorted(name for name in ids if name != "en" and not name.endswith("_en")))


def _name_fit(title: Title, name_id: str) -> float:
    """The correlation of one name's mask at the place the name must have, else 0.0."""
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
    inked = np.nonzero((band >= INK).any(axis=0))[0]
    # The title's first letter (the "U" of "Upgrade") starts where the mask starts.
    if not len(inked) or abs(int(inked[0]) - start) > LEFT_SLACK:
        return 0.0
    return score


def name_score(title: Title, name_id: str) -> float:
    """How well the title's name is the name of ``name_id``; 0.0 when its mask is
    missing, when it is not where the name must end, when letters lie left of it, or
    when the mask of another name fits better ("Archer Tower" and "Archer Queen" are as
    wide and fit each other with 0.83)."""
    score = _name_fit(title, name_id)
    if score <= 0.0:
        return 0.0
    rivals = _name_ids(str(TEMPLATES_DIR / "menu"))
    if any(_name_fit(title, other) > score for other in rivals if other != name_id):
        return 0.0
    return score
