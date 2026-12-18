"""The whitelist of names in the builder menu and the anchored matcher (no OCR).

Every name the captures show has a letter mask (``menu/name_<id>.png``: white letters of
the row's upper line, 1 where the min channel is 200 or more, from the first column of
the name to its last). A row's name is the one mask that fits and that every rule below
accepts; anything else is unknown, never the closest name:

* anchor: the first letter column lies at x 875 (872 on "Neu" rows) +-3. Left of it,
  from x 866 on, there is nothing (that is what "first" means); so "Riesenbombe" can
  never be read as "Bombe", which would start further right.
* score: the mask's correlation at the anchor (+-2 px) is at least MIN_SCORE, and
  MIN_MARGIN more than that of every other mask.
* end: the name ends where its mask ends: letters in its last columns, then a gap of at
  least NAME_END_GAP empty columns. "Bogenschützenturm" (193 px) can never pass for the
  longer "Bogenschützen-Königin", nor "Kaserne" for "Squad-Kaserne".
* right: after the gap the line is empty up to x 1140 (one building: count 1) or holds
  exactly "x N" in the game font (``count``); anything else rejects the name.
"""

from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot.counters import (
    _candidates,
    _digit_sized,
    _digits_of,
    _evenly_spaced,
    _prepare,
    _similarities,
    load_digit_templates,
    load_glyph_template,
)
from cocbot.errors import VisionError
from cocbot.geometry import Frame
from cocbot.upgrade_menu_layout import (
    ANCHOR_TOLERANCE,
    NAME_BAND,
    NAME_END_GAP,
    NAME_X,
    RowKind,
)
from cocbot.vision import TEMPLATES_DIR

# id -> (the German name in the list, the kind of the row).
NAMES: dict[str, tuple[str, RowKind]] = {
    "bogenschuetzen_koenigin": ("Bogenschützen-Königin", RowKind.HERO),
    "barbarenkoenig": ("Barbarenkönig", RowKind.HERO),
    "lakaienprinz": ("Lakaienprinz", RowKind.HERO),
    "grosser_waechter": ("Großer Wächter", RowKind.HERO),
    "squad_kaserne": ("Squad-Kaserne", RowKind.BUILDING),
    "fertigungsstation": ("Fertigungsstation", RowKind.BUILDING),
    "bogenschuetzenturm": ("Bogenschützenturm", RowKind.BUILDING),
    "kanone": ("Kanone", RowKind.BUILDING),
    "suchende_luftmine": ("Suchende Luftmine", RowKind.BUILDING),
    "skelettfalle": ("Skelettfalle", RowKind.BUILDING),
    "sprungfalle": ("Sprungfalle", RowKind.BUILDING),
    "riesenbombe": ("Riesenbombe", RowKind.BUILDING),
    "luftbombe": ("Luftbombe", RowKind.BUILDING),
    "bombe": ("Bombe", RowKind.BUILDING),
    "mauer": ("Mauer", RowKind.WALL),
}
KIND_OF = {name_id: kind for name_id, (_, kind) in NAMES.items()}

# Letters: the min channel of a white letter's core (the rows' bodies stay below 190).
LETTER_MIN = 200
MIN_SCORE = 0.85
# White specks this small are no letter (see _without_specks).
SPECK_MAX = 3
MIN_MARGIN = 0.05
# The mask is compared at the anchor shifted by up to this many pixels.
SHIFT = 2
# Letters in the last END_INK columns of the name prove it ends there; the list scrolls
# by fractions of a pixel, so the last letter may reach END_SLACK columns further.
END_INK = 3
END_SLACK = 2
# "x N": the gap between the sign and the number (7 seen), the most digits.
SIGN_GAP = (4, 10)
MAX_COUNT_DIGITS = 3
GLYPH_MIN_SCORE = 0.80
GLYPH_MIN_MARGIN = 0.05


@dataclass(frozen=True)
class NameMatch:
    name_id: str | None
    score: float
    # Instances of the row: 1 without "x N"; None when "x N" is there but not read.
    count: int | None = None
    reason: str = ""


def letter_mask(image: Frame) -> np.ndarray:
    """1.0 where ``image`` is white letter (min channel LETTER_MIN or more), else 0.0."""
    return (image.min(axis=2) >= LETTER_MIN).astype(np.float32)


@cache
def _load_mask(path: str) -> np.ndarray:
    image = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise VisionError(f"cannot read name mask {path}")
    mask = (image >= 128).astype(np.float32)
    if not (mask[:, 0].any() and mask[:, -1].any()):
        raise VisionError(f"name mask {path} must start and end with letters")
    return mask


def name_mask(name_id: str) -> np.ndarray:
    # TEMPLATES_DIR is looked up at each call (tests point it at a copy).
    return _load_mask(str(TEMPLATES_DIR / "menu" / f"name_{name_id}.png"))


@cache
def _digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


@cache
def _sign() -> np.ndarray:
    return load_glyph_template(TEMPLATES_DIR / "troop_bar" / "times.png", "times template")


def _without_specks(band: np.ndarray) -> np.ndarray:
    """``band`` without white specks of SPECK_MAX pixels or fewer: the sparkle of a Neu
    row's glowing icon reaches into the name line (live 18.12.: 1..3 px at its left edge
    on every third frame). The smallest part of a letter in the masks has 4 pixels."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(band.astype(np.uint8), 8)
    specks = [i for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] <= SPECK_MAX]
    if not specks:
        return band
    return np.where(np.isin(labels, specks), 0.0, band).astype(band.dtype)


def _band(frame: Frame, top: int) -> np.ndarray:
    """The letter mask of the name line with SHIFT extra rows above and below."""
    y0, y1 = top + NAME_BAND[0] - SHIFT, top + NAME_BAND[1] + SHIFT
    if y0 < 0 or y1 > frame.shape[0]:
        raise VisionError(f"the name line of a row at y {top} is outside the frame")
    return letter_mask(frame[y0:y1, NAME_X[0] : NAME_X[1]])


def mask_scores(band: np.ndarray, anchor_col: int) -> dict[str, tuple[float, int]]:
    """For every name: its best correlation with ``band`` at ``anchor_col`` (+-SHIFT) and
    the column (in ``band``) where it matched best."""
    scores: dict[str, tuple[float, int]] = {}
    for name_id in NAMES:
        mask = name_mask(name_id)
        height, width = mask.shape
        left = max(anchor_col - SHIFT, 0)
        right = anchor_col + SHIFT + width
        if right > band.shape[1] or height > band.shape[0]:
            scores[name_id] = (0.0, anchor_col)
            continue
        window = band[:, left:right]
        if float(window.std()) == 0.0:
            scores[name_id] = (0.0, anchor_col)
            continue
        result = np.nan_to_num(cv2.matchTemplate(window, mask, cv2.TM_CCOEFF_NORMED))
        _, best, _, location = cv2.minMaxLoc(result)
        scores[name_id] = (float(best), left + int(location[0]))
    return scores


def match_name(frame: Frame, top: int, anchor: int) -> NameMatch:
    """The whitelisted name of the row whose box starts at ``top``; ``anchor`` is where
    its first letter must be (x in the frame)."""
    band = _band(frame, top)
    # Columns are judged on the name line itself, matching may shift into the margins.
    columns = _without_specks(band)[SHIFT : band.shape[0] - SHIFT].any(axis=0)
    if not columns.any():
        return NameMatch(None, 0.0, reason="no name")
    first = int(np.argmax(columns))
    if abs(NAME_X[0] + first - anchor) > ANCHOR_TOLERANCE:
        return NameMatch(None, 0.0, reason=f"text starts at x {NAME_X[0] + first}")
    scores = mask_scores(band, first)
    ranked = sorted(scores, key=lambda name_id: scores[name_id][0], reverse=True)
    best, second = ranked[0], ranked[1]
    score = scores[best][0]
    if score < MIN_SCORE:
        return NameMatch(None, score, reason="no name fits")
    if score - scores[second][0] < MIN_MARGIN:
        return NameMatch(None, score, reason=f"{best} or {second}")
    end = scores[best][1] + name_mask(best).shape[1]
    ink = np.nonzero(columns[end - END_INK : end + END_SLACK])[0]
    if len(ink) == 0:
        return NameMatch(None, score, reason=f"{best} does not end there")
    end = end - END_INK + int(ink[-1]) + 1
    if columns[end : end + NAME_END_GAP].any():
        return NameMatch(None, score, reason=f"{best} does not end there")
    rest = columns[end + NAME_END_GAP :]
    if not rest.any():
        return NameMatch(best, score, count=1)
    found, count = read_count(frame, top, NAME_X[0] + end)
    if not found:
        return NameMatch(None, score, reason=f"text after {best}")
    return NameMatch(best, score, count=count)


def read_count(frame: Frame, top: int, x: int) -> tuple[bool, int | None]:
    """ "x N" right of ``x`` on the name line: (whether the line holds exactly a sign and
    digit-sized glyphs, the number or None when a digit is not clearly read)."""
    y0, y1 = top + NAME_BAND[0] - SHIFT, top + NAME_BAND[1] + 1
    strip = np.ascontiguousarray(frame[y0:y1, x : NAME_X[1]])
    glyphs = _candidates(strip)
    if len(glyphs) < 2 or len(glyphs) > 1 + MAX_COUNT_DIGITS:
        return False, None
    if any(glyph.edge or not _digit_sized(glyph) for glyph in glyphs[1:]):
        return False, None
    sign, number = glyphs[0], glyphs[1:]
    names = sorted(_digits())
    scores = _similarities(
        _prepare(sign.patch), np.stack([_sign(), *(_digits()[name] for name in names)])
    )
    if scores[0] < GLYPH_MIN_SCORE or scores[0] - scores[1:].max() < GLYPH_MIN_MARGIN:
        return False, None
    gap = number[0].x - (sign.x + sign.w)
    if not SIGN_GAP[0] <= gap <= SIGN_GAP[1]:
        return False, None
    if abs((sign.y + sign.h) - (number[0].y + number[0].h)) > 2:
        return False, None
    text = _digits_of(number, _digits(), GLYPH_MIN_SCORE, GLYPH_MIN_MARGIN)
    if text is None or not _evenly_spaced(number, text):
        return True, None
    return True, int(text)
