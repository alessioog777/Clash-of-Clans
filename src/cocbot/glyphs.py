"""Three more readers of the game font, kept out of ``counters.py`` (near its size limit).

* ``read_fraction``: the builder counter "F/T" above the hammer (shop) button. Its digits are a
  little larger than those of the resource counters, so the strip is scaled down first;
  the slash has a template of its own (``upgrade/builder_slash.png``).
* ``read_green_number``: the green price on the confirm button of the upgrade dialog. The
  glyph cores are green (G high, R and B much lower) on a light green button; they are cut
  out by that colour, scaled to the size of the counter digits and matched like those.
* ``read_white_number``: the white price of the same button when nothing is on sale (town
  hall 19, 25.12.: 120 000 to 320 000 dark elixir). It stands lower than the green one.
  The same digits are red when the storage does not hold the price: those are not read.

All prefer no answer to a wrong one, as ``counters.read_number`` does.
"""

from dataclasses import replace
from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import (
    _candidates,
    _digits_of,
    _evenly_spaced,
    _prepare,
    _similarities,
    load_digit_templates,
    load_glyph_template,
)
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Region, Size
from cocbot.vision import TEMPLATES_DIR

# The builder counter digits are 15 px high, the counter templates 13: scale 0.9 brings
# them to the size the templates were cut at (measured on s5x_01: score 0.89..0.93).
FRACTION_SCALE = 0.9
MAX_BUILDERS = 6
# Gap between the glyphs of "F/T" after scaling (seen: 1 and 2 pixels).
FRACTION_GAP = (-2, 4)
# A "1" is so narrow that its black shadow shows on two columns only at one scale and on
# three a little beside it ("1/6" at town hall 19, 27.12.: with five or six builders and one
# free the counter was never read). Not read at ``scale``: read beside it, never two ways.
FRACTION_NEAR = (-0.05, 0.05)
_MAX_BOTTOM_SPREAD = 2
# Green price: cores of the glyphs measured on s5x_12 are about B 0..40, G 180..250,
# R 80..120; the button behind them is (138, 253, 218) and (72, 200, 150) (BGR), the dark
# outline has G below 150. A pixel's core value is its lead of G over max(R, B), scaled
# from GREEN_LEAD_LOW..GREEN_LEAD_HIGH to 0..1, for G of at least GREEN_MIN_G.
GREEN_MIN_G = 150
GREEN_LEAD_LOW = 60
GREEN_LEAD_HIGH = 100
# The green digits are 16..18 px high: 0.8 brings them to the counter templates' size
# (measured on s5x_12: score 0.83..0.89, lead over the second digit at least 0.1).
GREEN_SCALE = 0.8
# White price: the min channel of a core is 200..255, of the button behind it 75.
WHITE_LOW, WHITE_HIGH = 90, 255
# Measured on 42 prices of 25.12. (the 38 red ones with their red taken for white): all
# are read at 0.80 to 0.84, here with 0.84 or more and a lead of 0.1 over the next digit.
WHITE_SCALE = 0.82
_PAD = 4
MIN_SCORE = 0.80
MIN_MARGIN = 0.05


@cache
def _digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


@cache
def _slash() -> np.ndarray:
    return load_glyph_template(TEMPLATES_DIR / "upgrade" / "builder_slash.png", "slash template")


def _require(frame: Frame, region: Region) -> Frame:
    if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3:
        raise VisionError("frame must be a uint8 BGR image of shape (height, width, 3)")
    try:
        region.require_inside(Size(frame.shape[1], frame.shape[0]))
    except ValueError as exc:
        raise VisionError(str(exc)) from exc
    return region.crop(frame)


def _is_slash(patch: np.ndarray) -> bool:
    digits = _digits()
    names = sorted(digits)
    scores = _similarities(_prepare(patch), np.stack([_slash(), *(digits[n] for n in names)]))
    return bool(scores[0] >= MIN_SCORE and scores[0] - scores[1:].max() >= MIN_MARGIN)


def read_fraction(
    frame: Frame, region: Region, scale: float = FRACTION_SCALE, most: int = MAX_BUILDERS
) -> tuple[int, int] | None:
    """Read "F/T" (one digit each) in ``region`` of ``frame``; None when unsure.

    Exactly three glyphs, none touching the strip's border: a digit, the slash and a
    digit, on one baseline and close together, with ``0 <= F <= T <= most``.
    ``scale`` brings the digits to the size of the counter templates (the builders tab
    of the builder menu draws them smaller than the village does).
    """
    crop = _require(frame, region)
    read = _fraction(crop, scale, most)
    if read is None:
        near = {_fraction(crop, scale + by, most) for by in FRACTION_NEAR} - {None}
        read = near.pop() if len(near) == 1 else None
    return read


@scaled.agreed
def _fraction(crop: Frame, scale: float, most: int) -> tuple[int, int] | None:
    strip = cv2.resize(
        np.ascontiguousarray(crop),
        None,
        fx=scale,
        fy=scale,
        interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC,
    )
    glyphs = _candidates(strip)
    if len(glyphs) != 3 or any(glyph.edge for glyph in glyphs):
        return None
    first, slash, second = glyphs
    if not _is_slash(slash.patch):
        return None
    bottoms = [glyph.y + glyph.h for glyph in glyphs]
    if max(bottoms) - min(bottoms) > _MAX_BOTTOM_SPREAD:
        return None
    for left, right in ((first, slash), (slash, second)):
        if not FRACTION_GAP[0] <= right.x - (left.x + left.w) <= FRACTION_GAP[1]:
            return None
    free = _digits_of([first], _digits(), MIN_SCORE, MIN_MARGIN)
    total = _digits_of([second], _digits(), MIN_SCORE, MIN_MARGIN)
    if free is None or total is None:
        return None
    if not 0 <= int(free) <= int(total) <= most:
        return None
    return int(free), int(total)


def green_cores(crop: Frame) -> np.ndarray:
    """The core value (0..1) of every pixel of ``crop``: how clearly it is green glyph."""
    pixels = crop.astype(np.float32)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    lead = green - np.maximum(red, blue)
    value = np.clip((lead - GREEN_LEAD_LOW) / (GREEN_LEAD_HIGH - GREEN_LEAD_LOW), 0, 1)
    return np.where(green >= GREEN_MIN_G, value, 0).astype(np.float32)


def read_green_number(frame: Frame, region: Region) -> int | None:
    """Read the green number in ``region`` of ``frame`` (groups of three digits); None when
    unsure, when nothing green is there, or when a glyph touches the region's border (a
    number cut by it)."""
    return _green_number(_require(frame, region))


@scaled.agreed
def _green_number(crop: Frame) -> int | None:
    return _read_cores(green_cores(crop), GREEN_SCALE)


def read_white_number(frame: Frame, region: Region) -> int | None:
    """Read the white number in ``region`` of ``frame`` as ``read_green_number`` does; None
    also when a green glyph is there (a sale: the white number is the crossed-out price)."""
    crop = _require(frame, region)
    if (green_cores(crop) >= 0.5).any():
        return None
    return _white_number(crop)


@scaled.agreed
def _white_number(crop: Frame) -> int | None:
    lowest = crop.min(axis=2).astype(np.float32)
    cores = np.clip((lowest - WHITE_LOW) / (WHITE_HIGH - WHITE_LOW), 0, 1)
    return _read_cores(cores, WHITE_SCALE)


def _read_cores(cores: np.ndarray, scale: float) -> int | None:
    """The number of ``cores`` (0..1), brought to the size of the counter digits."""
    solid = cores >= 0.5
    if not solid.any():
        return None
    if solid[0].any() or solid[-1].any() or solid[:, 0].any() or solid[:, -1].any():
        return None
    small = cv2.resize(cores, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    # White glyphs on black: the font's black shadow below every stroke is given.
    strip = np.zeros((small.shape[0] + 2 * _PAD, small.shape[1] + 2 * _PAD, 3), np.uint8)
    strip[_PAD:-_PAD, _PAD:-_PAD] = (np.clip(small, 0, 1) * 255).astype(np.uint8)[:, :, None]
    # The soft rim of a narrow "1" (its foot scaled to grey below the white core) would
    # read as a missing shadow: on the black strip every column has it.
    glyphs = [replace(glyph, shadow=glyph.w) for glyph in _candidates(strip)]
    if not glyphs:
        return None
    text = _digits_of(glyphs, _digits(), MIN_SCORE, MIN_MARGIN)
    if text is None or not _evenly_spaced(glyphs, text):
        return None
    return int(text)
