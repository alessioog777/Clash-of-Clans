"""The small digit readers of the builder menu: the level badge of a row and the yellow
level of the town hall row. Both prefer no answer to a wrong one.

* The badge is a dark box on the row's icon with one or two tiny grey digits (5..7 px):
  the level the row upgrades to. The game font at that size has templates of its own
  (``menu/badge/<digit>_<n>.png``, 8x11, several sub-pixel variants per digit, cut
  from the 16./17.12. captures of the menu). A glyph is the run of columns with bright
  pixels; it is compared with every template of every digit.
* The town hall level is the yellow "13" right of "Level": scaled to white it is the
  font of the resource counters (``counters.read_left_number`` with a tint).
"""

from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import (
    DIGITS,
    _prepare,
    _similarities,
    load_digit_templates,
    read_left_number,
)
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Region
from cocbot.images import read_image
from cocbot.upgrade_menu_layout import (
    BADGE_AREA,
    TOWN_HALL_LEVEL_DIGITS,
    TOWN_HALL_LEVEL_TINT,
)
from cocbot.vision import TEMPLATES_DIR

# A badge pixel belongs to a glyph from this min channel on (the box is below 40, the
# glyph cores 190..255, the gap between two touching digits 110..120).
BADGE_CORE = 150
# Soft glyph value: min channel scaled from BADGE_SOFT_LOW..255 to 0..1.
BADGE_SOFT_LOW = 90
BADGE_GLYPH_HEIGHT = (5, 9)
BADGE_GLYPH_WIDTH = (1, 6)
PATCH_W, PATCH_H = 8, 11
BADGE_MIN_SCORE = 0.75
BADGE_MIN_MARGIN = 0.05
MAX_BADGE = 99
MAX_TOWN_HALL = 20


def _runs(columns: np.ndarray, weight: np.ndarray) -> list[tuple[int, int]]:
    """Runs of glyph columns; a run too wide for one digit (two digits touching through
    a stroke) is split at its weakest column."""
    runs: list[tuple[int, int]] = []
    start = None
    for x, on in enumerate([*columns.tolist(), False]):
        if on and start is None:
            start = x
        if not on and start is not None:
            runs.append((start, x))
            start = None
    out = []
    for x0, x1 in runs:
        if x1 - x0 > BADGE_GLYPH_WIDTH[1] and x1 - x0 <= 2 * BADGE_GLYPH_WIDTH[1]:
            cut = x0 + 2 + int(np.argmin(weight[x0 + 2 : x1 - 2]))
            out += [(x0, cut), (cut + 1, x1)]
        else:
            out.append((x0, x1))
    return out


def _glyph_band(core: np.ndarray) -> np.ndarray:
    """``core`` with only its tallest run of rows that hold glyph pixels: the digits
    stand side by side in one band. A bright speck of the icon below them (one pixel at
    the area's bottom left corner, 161, on the king of the live 19.12. short swipe) lies
    apart from it and is dropped, not taken for a digit cut by the area's edge."""
    rows = [*core.any(axis=1).tolist(), False]
    best, start = (0, 0), None
    for y, on in enumerate(rows):
        if on and start is None:
            start = y
        if not on and start is not None:
            if y - start > best[1] - best[0]:
                best = (start, y)
            start = None
    band = np.zeros_like(core)
    band[best[0] : best[1]] = core[best[0] : best[1]]
    return band


def badge_patches(frame: Frame, top: int) -> list[np.ndarray] | None:
    """The soft patch (PATCH_H x PATCH_W, 0..1) of every badge glyph, left to right; None
    when the badge does not look like one or two digits."""
    x, dy, w, h = BADGE_AREA
    region = Region(x, top + dy, w, h)
    if region.y < 0 or region.y + region.h > frame.shape[0]:
        return None
    low = region.crop(frame).min(axis=2).astype(np.float32)
    bright = low >= BADGE_CORE
    if scaled.wide():
        # Beside the badge: at 16:9 a light spot of the icon (the baby dragon) reaches in there.
        bright[:, -1] = False
    core = _glyph_band(bright)
    soft = np.clip((low - BADGE_SOFT_LOW) / (255 - BADGE_SOFT_LOW), 0, 1)
    columns = core.any(axis=0)
    if not columns.any() or columns[0] or columns[-1]:
        return None
    runs = _runs(columns, core.sum(axis=0))
    if not 1 <= len(runs) <= 2:
        return None
    y0 = int(np.nonzero(core.any(axis=1))[0][0])
    patches = []
    for x0, x1 in runs:
        rows = np.nonzero(core[:, x0:x1].any(axis=1))[0]
        if (
            len(rows) == 0
            or not BADGE_GLYPH_HEIGHT[0] <= rows[-1] - rows[0] + 1 <= (BADGE_GLYPH_HEIGHT[1])
        ):
            return None
        if not BADGE_GLYPH_WIDTH[0] <= x1 - x0 <= BADGE_GLYPH_WIDTH[1]:
            return None
        # The glyph's own columns and one either side: not the next digit.
        window = np.zeros_like(soft)
        window[:, max(x0 - 1, 0) : x1 + 1] = soft[:, max(x0 - 1, 0) : x1 + 1]
        source = window[max(y0 - 1, 0) : y0 - 1 + PATCH_H, max(x0 - 1, 0) : x0 - 1 + PATCH_W]
        patch = np.zeros((PATCH_H, PATCH_W), np.float32)
        patch[: source.shape[0], : source.shape[1]] = source
        patches.append(patch)
    return patches


@cache
def _badge_templates(wide: bool = False) -> tuple[tuple[str, np.ndarray], ...]:
    """Every variant of every digit (``<digit>_<n>.png``): the list scrolls by fractions
    of a pixel, which changes how the tiny digits are drawn. ``wide``: also those of the
    panel at 16:9, which is drawn smaller (``badge_wide``, 27.12.2026: "0" and "9")."""
    directory = TEMPLATES_DIR / "menu" / "badge"
    more = sorted((TEMPLATES_DIR / "menu" / "badge_wide").glob("*.png")) if wide else []
    templates = []
    for path in [*sorted(directory.glob("*.png")), *more]:
        digit = path.stem.split("_")[0]
        image = read_image(path, cv2.IMREAD_GRAYSCALE)
        if digit not in DIGITS or image is None or image.shape != (PATCH_H, PATCH_W):
            raise VisionError(f"badge template {path} must be an {PATCH_W}x{PATCH_H} digit")
        templates.append((digit, _prepare(image.astype(np.float32) / 255)))
    if sorted({digit for digit, _ in templates}) != list(DIGITS):
        raise VisionError(f"badge templates in {directory} must cover the ten digits")
    return tuple(templates)


def badge_scores(patch: np.ndarray) -> dict[str, float]:
    """The best similarity of ``patch`` with each digit (over all its variants)."""
    templates = _badge_templates(scaled.wide())
    similarities = _similarities(_prepare(patch), np.stack([tpl for _, tpl in templates]))
    scores: dict[str, float] = {}
    for (digit, _), score in zip(templates, similarities.tolist(), strict=True):
        scores[digit] = max(scores.get(digit, 0.0), score)
    return scores


def badge_digit(patch: np.ndarray) -> str | None:
    ranked = sorted(((score, digit) for digit, score in badge_scores(patch).items()), reverse=True)
    (best, digit), (second, _) = ranked[0], ranked[1]
    if best < BADGE_MIN_SCORE or best - second < BADGE_MIN_MARGIN:
        return None
    return digit


def read_badge(frame: Frame, top: int) -> int | None:
    """The level on the badge of the row whose box starts at ``top``; None when unsure."""
    x, dy, w, h = BADGE_AREA
    if top + dy < 0 or top + dy + h > frame.shape[0]:
        return None
    # Its rows alone, of which a scaled picture is read in several copies.
    return _badge(np.ascontiguousarray(frame[top + dy : top + dy + h, : x + w + 4]), -dy)


@scaled.steady
def _badge(frame: Frame, top: int) -> int | None:
    patches = badge_patches(frame, top)
    if patches is None:
        return None
    text = ""
    for patch in patches:
        digit = badge_digit(patch)
        if digit is None:
            return None
        text += digit
    if text[0] == "0" or not 1 <= int(text) <= MAX_BADGE:
        return None
    return int(text)


@cache
def _digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


def read_town_hall_level(frame: Frame, top: int) -> int | None:
    """The yellow level digits right of "Level" in the town hall row; None when unsure."""
    x, dy, w, h = TOWN_HALL_LEVEL_DIGITS
    region = Region(x, top + dy, w, h)
    if region.y + region.h > frame.shape[0]:
        return None
    strip = np.ascontiguousarray(region.crop(frame))
    level = read_left_number(strip, _digits(), tint=TOWN_HALL_LEVEL_TINT)
    if level is None or not 1 <= level <= MAX_TOWN_HALL:
        return None
    return level
