"""Reading the resource counters of the village without OCR. Pure: no I/O besides templates.

The counters are white digits of the game font with a black outline. Each digit is cut out
as a connected component of near-white pixels and compared with one template per digit.
The reader prefers no answer to a wrong one: every doubt (an unknown shape, two digits
that fit almost equally well, an irregular gap, a glyph without the black shadow of the
font below it) makes the whole number ``None``.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from cocbot import scaled
from cocbot.answers import Answers, Same
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Region, Size

DIGITS = "0123456789"
# Size of a digit patch (and of a digit template) in frame pixels.
PATCH_W, PATCH_H = 16, 18
# Offset of the glyph's bounding box inside its patch.
_GLYPH_OFFSET = 2
# The min channel of a digit's core is at least this; fill bars and icons stay below.
_WHITE = 200
# Soft glyph value: min channel scaled from _SOFT_LOW..255 to 0..1.
_SOFT_LOW = 100
_PAD = 4
# Upscaling and blur before comparing make the similarity tolerant to sub-pixel phases.
_UPSCALE = 2
_BLUR_SIGMA = 1.4
_MAX_SHIFT = 2
# Components smaller than this in both respects are specks (snow, sparkles), not glyphs.
_SPECK_MAX_HEIGHT, _SPECK_MAX_AREA = 8, 20
_GLYPH_HEIGHT = (10, 15)
_GLYPH_WIDTH = (3, 13)
_MAX_BOTTOM_SPREAD = 2
# Gap in pixels between neighbouring digits: inside a group of three and between groups.
_GAP_INSIDE = (-2, 3)
_GAP_BETWEEN = (5, 10)
# The number is right-aligned: its last digit ends this close to the strip's right edge.
_MAX_RIGHT_SLACK = 12
# A left-aligned number starts this close to the strip's left edge.
_MAX_LEFT_SLACK = 10
# Darkest channel value of a glyph tint that can still be scaled to white.
MIN_TINT = 96
_MIN_TINT = MIN_TINT
_KERNEL = np.ones((3, 3), np.uint8)
# The font's outline is black below every stroke: within _SHADOW_DEPTH pixels under the
# lowest pixel of a glyph column the max channel drops to _SHADOW_MAX or less. Something
# bright behind the counter bar has the bar below it instead. A glyph needs that shadow
# under at least _SHADOW_MIN_COLUMNS columns and under 3 of every 5 (the digit 1 has it
# under 3 of its 4 or 5 columns, every other digit under more).
_SHADOW_DEPTH = 3
_SHADOW_MAX = 30
# In a scaled picture the outermost of the three columns of a "1" is mixed with its neighbour.
_SCALED_SHADOW_MAX = 75
_SHADOW_MIN_COLUMNS = 3


# What the glyphs of scaled pictures were like (1.4 KB each).
_seen: Answers[np.ndarray] = Answers(3000)


@dataclass(frozen=True)
class CounterSpec:
    """Where one counter is: its digit strip and a probe on its resource icon."""

    name: str
    region: Region
    icon_probe: Region
    icon_color: tuple[int, int, int]  # BGR


@dataclass(frozen=True)
class _Glyph:
    x: int
    y: int
    w: int
    h: int
    area: int
    patch: np.ndarray
    # Number of columns with the black shadow of the font below them.
    shadow: int
    # The component reaches the border of the strip.
    edge: bool = False


# So many of the shifts nearest to a digit are looked at, all when more are as near as this
# (far more than the rounding error of a distance).
_NEAREST, _ROUGH = 4, 0.05


def _prepare(patch: np.ndarray) -> np.ndarray:
    scaled = cv2.resize(patch, None, fx=_UPSCALE, fy=_UPSCALE, interpolation=cv2.INTER_CUBIC)
    return cv2.GaussianBlur(scaled.clip(0, 1), (0, 0), _BLUR_SIGMA)


def _similarities(patch: np.ndarray, templates: np.ndarray) -> np.ndarray:
    """Soft intersection-over-union of ``patch`` with each template, best over small shifts.

    ``templates`` has shape (n, height, width); the result has shape (n,).
    """
    # Every cyclic shift by -_MAX_SHIFT.._MAX_SHIFT pixels in both axes, as one array: the
    # same frames as np.roll(np.roll(patch, dy, 0), dx, 1), built without a Python loop.
    sides = (_MAX_SHIFT,) * 4
    wrapped = cv2.copyMakeBorder(patch, *sides, cv2.BORDER_WRAP)
    windows = sliding_window_view(wrapped, patch.shape)[::-1, ::-1]
    a = windows.reshape(windows.shape[0] * windows.shape[1], -1)
    templates = templates.reshape(len(templates), -1)
    # All shifts have the same sum, so the best one is the nearest: with d the sum of all
    # differences the ratio is (sums - d) / (sums + d). Only the nearest are compared exactly.
    apart, nearest = cv2.batchDistance(templates, a, cv2.CV_32F, normType=cv2.NORM_L1, K=_NEAREST)
    best = _ratios(a[nearest], templates[:, None]).max(axis=1)
    for number in np.flatnonzero(apart[:, -1] <= apart[:, 0] + _ROUGH):
        best[number] = _ratios(a, templates[number]).max()
    return best


def _ratios(shifted: np.ndarray, template: np.ndarray) -> np.ndarray:
    overlap = np.minimum(shifted, template).sum(axis=-1, dtype=np.float64)
    union = np.maximum(shifted, template).sum(axis=-1, dtype=np.float64)
    return np.divide(overlap, union, out=np.zeros_like(overlap), where=union > 0)


def load_glyph_template(path: Path, what: str = "digit template") -> np.ndarray:
    """Load one glyph template (16x18, grayscale) ready for comparing with a glyph."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise VisionError(f"cannot read {what} {path}: {exc}") from exc
    try:
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED) if data else None
    except cv2.error:
        image = None
    if image is None:
        raise VisionError(f"{what} {path} is not a readable image")
    if image.dtype != np.uint8 or image.shape != (PATCH_H, PATCH_W):
        raise VisionError(f"{what} {path} must be an 8-bit grayscale image of {PATCH_W}x{PATCH_H}")
    if int(image.max()) == 0:
        raise VisionError(f"{what} {path} is empty (all black)")
    return _prepare(image.astype(np.float32) / 255)


def load_digit_templates(directory: Path) -> dict[str, np.ndarray]:
    """Load ``0.png`` .. ``9.png`` (16x18, grayscale) ready for ``read_number``."""
    return {digit: load_glyph_template(directory / f"{digit}.png") for digit in DIGITS}


def _require_digits(digits: Mapping[str, np.ndarray]) -> None:
    if sorted(digits) != list(DIGITS):
        raise VisionError("digit templates must be exactly the ten digits 0..9")


def _padded(plane: np.ndarray, value: int) -> np.ndarray:
    return cv2.copyMakeBorder(plane, *(_PAD,) * 4, cv2.BORDER_CONSTANT, value=value)


def _glyphs(strip: Frame, connectivity: int = 8) -> list[_Glyph]:
    """Connected near-white components of ``strip``, left to right (``connectivity`` 4:
    two components that touch at the corner of a pixel only stay two)."""
    lowest = _padded(strip.min(axis=2), 0)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        (lowest >= _WHITE).astype(np.uint8), connectivity=connectivity
    )
    soft_all = np.clip((lowest.astype(np.float32) - _SOFT_LOW) / (255 - _SOFT_LOW), 0, 1)
    # Outside the strip nothing counts as shadow.
    highest = _padded(strip.max(axis=2), 255)
    below = np.arange(1, _SHADOW_DEPTH + 1)[:, None]
    glyphs: list[_Glyph] = []
    for label in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[label])
        own = cv2.dilate((labels == label).astype(np.uint8), _KERNEL) > 0
        soft = np.where(own, soft_all, 0).astype(np.float32)
        patch = np.zeros((PATCH_H, PATCH_W), np.float32)
        top, left = y - _GLYPH_OFFSET, x - _GLYPH_OFFSET
        source = soft[top : top + PATCH_H, left : left + PATCH_W]
        patch[: source.shape[0], : source.shape[1]] = source
        columns = labels[:, x : x + w] == label
        lowest_row = columns.shape[0] - 1 - np.argmax(columns[::-1], axis=0)
        darkest = highest[lowest_row[None, :] + below, x + np.arange(w)[None, :]].min(axis=0)
        black = _SCALED_SHADOW_MAX if scaled.active() else _SHADOW_MAX
        shadow = int((darkest <= black).sum())
        gx, gy = x - _PAD, y - _PAD
        edge = gx == 0 or gy == 0 or gx + w == strip.shape[1] or gy + h == strip.shape[0]
        glyphs.append(_Glyph(gx, gy, w, h, area, patch, shadow, edge))
    return sorted(glyphs, key=lambda glyph: glyph.x)


def _compared(
    patch: np.ndarray, digits: Mapping[str, np.ndarray], *others: np.ndarray
) -> np.ndarray:
    """The similarities of ``patch`` with ``others`` and then each digit. Those of a scaled
    picture are kept: a number is read from many copies, and in the next frame again."""

    def compare() -> np.ndarray:
        templates = [*others, *(digits[name] for name in sorted(digits))]
        return _similarities(_prepare(patch), np.stack(templates))

    if not scaled.active():
        return compare()
    return _seen.of((patch.tobytes(), Same(digits), *map(Same, others)), compare)


def _classify(
    glyph: _Glyph, digits: Mapping[str, np.ndarray], min_score: float, min_margin: float
) -> str | None:
    names = sorted(digits)
    similarities = _compared(glyph.patch, digits)
    scores = sorted(zip(similarities.tolist(), names, strict=True), reverse=True)
    (best, digit), (second, _) = scores[0], scores[1]
    if best < min_score or best - second < min_margin:
        return None
    return digit


def _evenly_spaced(glyphs: Sequence[_Glyph], text: str) -> bool:
    """Same baseline, groups of three from the right and no leading zero."""
    bottoms = [glyph.y + glyph.h for glyph in glyphs]
    if max(bottoms) - min(bottoms) > _MAX_BOTTOM_SPREAD:
        return False
    count = len(glyphs)
    for index in range(1, count):
        gap = glyphs[index].x - (glyphs[index - 1].x + glyphs[index - 1].w)
        low, high = _GAP_BETWEEN if (count - index) % 3 == 0 else _GAP_INSIDE
        if not low <= gap <= high:
            return False
    return not (count > 1 and text[0] == "0")


def _require_strip(strip: object) -> None:
    if (
        not isinstance(strip, np.ndarray)
        or strip.dtype != np.uint8
        or strip.ndim != 3
        or strip.shape[2] != 3
        or strip.shape[0] < 1
        or strip.shape[1] < 1
    ):
        raise VisionError("a counter strip must be a uint8 BGR image")


def _candidates(strip: Frame, connectivity: int = 8) -> list[_Glyph]:
    """The components of ``strip`` that are big enough to be a glyph, left to right."""
    return [
        glyph
        for glyph in _glyphs(strip, connectivity)
        if not (glyph.h < _SPECK_MAX_HEIGHT and glyph.area < _SPECK_MAX_AREA)
    ]


def _digit_sized(glyph: _Glyph) -> bool:
    return (
        _GLYPH_HEIGHT[0] <= glyph.h <= _GLYPH_HEIGHT[1]
        and _GLYPH_WIDTH[0] <= glyph.w <= _GLYPH_WIDTH[1]
    )


def _to_white(strip: Frame, tint: tuple[int, int, int]) -> Frame:
    """``strip`` with the colour ``tint`` scaled to white (checks the tint)."""
    if len(tint) != 3 or any(type(c) is not int or not _MIN_TINT <= c <= 255 for c in tint):
        raise VisionError(f"a tint must be three integers {_MIN_TINT}..255 [b, g, r]")
    if tint == (255, 255, 255):
        return strip
    scale = 255.0 / np.array(tint, dtype=np.float32)
    return np.clip(np.rint(strip.astype(np.float32) * scale), 0, 255).astype(np.uint8)


def _maybe_digit(glyph: _Glyph) -> bool:
    """A digit's width and at least a digit's height, with no upper height limit: snow
    can make a digit taller, also away from the strip's edge. Wider glyphs (the cake
    marker itself, 20 px) do not count."""
    return glyph.h >= _GLYPH_HEIGHT[0] and _GLYPH_WIDTH[0] <= glyph.w <= _GLYPH_WIDTH[1]


def digit_shape_between(strip: Frame, tint: tuple[int, int, int], start: int, end: int) -> bool:
    """Whether a glyph that may be a digit (in ``tint``) covers any of the columns
    ``start <= x < end`` of ``strip``, also one cut through by ``start``. Used to prove
    that a marker found right of a number covers no digit of it and that cutting the strip
    at the marker splits none; a doubtful glyph counts (the row is then not read)."""
    _require_strip(strip)
    return any(
        _maybe_digit(glyph) and glyph.x + glyph.w > start and glyph.x < end
        for glyph in _candidates(_to_white(strip, tint))
    )


def _digits_of(
    glyphs: Sequence[_Glyph], digits: Mapping[str, np.ndarray], min_score: float, min_margin: float
) -> str | None:
    """The digit of every glyph, or None when one of them is not clearly a digit."""
    text = ""
    for glyph in glyphs:
        if not _digit_sized(glyph):
            return None
        if glyph.shadow < _SHADOW_MIN_COLUMNS or glyph.shadow * 5 < glyph.w * 3:
            return None
        digit = _classify(glyph, digits, min_score, min_margin)
        if digit is None:
            return None
        text += digit
    return text


@scaled.agreed
def read_number(
    strip: Frame,
    digits: Mapping[str, np.ndarray],
    *,
    tint: tuple[int, int, int] = (255, 255, 255),
    min_score: float = 0.80,
    min_margin: float = 0.05,
) -> int | None:
    """Read the right-aligned number in ``strip`` (BGR); ``None`` when unsure. ``tint`` is
    the colour of the glyph cores, scaled to white first (see ``read_left_number``)."""
    _require_strip(strip)
    _require_digits(digits)
    glyphs = _candidates(_to_white(strip, tint))
    if not glyphs:
        return None
    text = _digits_of(glyphs, digits, min_score, min_margin)
    if text is None or not _evenly_spaced(glyphs, text):
        return None
    if strip.shape[1] - (glyphs[-1].x + glyphs[-1].w) > _MAX_RIGHT_SLACK:
        return None
    return int(text)


@scaled.agreed
def read_count(
    strip: Frame,
    digits: Mapping[str, np.ndarray],
    multiplier: np.ndarray,
    *,
    min_score: float = 0.80,
    min_margin: float = 0.05,
    max_right_slack: int = _MAX_RIGHT_SLACK,
) -> int | None:
    """Read the count ``xN`` in ``strip`` (BGR): the multiplication sign of the game font
    and, right-aligned behind it, a number; ``None`` when unsure.

    ``multiplier`` is the template of the sign (``load_glyph_template``). The sign is not
    skipped but required: a count whose first glyph is something else may have lost a
    digit with it. Nothing else may be in the strip, and no glyph may touch its border.

    The last digit ends at most ``max_right_slack`` pixels before the right edge of the
    strip. A caller that knows where the count ends passes less than the narrowest digit
    with its gap (7 pixels): a count whose last digit is hidden is then None, not a
    shorter number.
    """
    _require_strip(strip)
    _require_digits(digits)
    glyphs = _candidates(strip)
    if len(glyphs) < 2 or any(glyph.edge for glyph in glyphs):
        return None
    sign, number = glyphs[0], glyphs[1:]
    if not _digit_sized(sign) or sign.shadow < _SHADOW_MIN_COLUMNS:
        return None
    scores = _compared(sign.patch, digits, multiplier)
    if scores[0] < min_score or scores[0] - scores[1:].max() < min_margin:
        return None
    text = _digits_of(number, digits, min_score, min_margin)
    if text is None or not _evenly_spaced(number, text):
        return None
    gap = number[0].x - (sign.x + sign.w)
    bottoms = (sign.y + sign.h, number[0].y + number[0].h)
    if not _GAP_INSIDE[0] <= gap <= _GAP_INSIDE[1] or abs(bottoms[0] - bottoms[1]) > (
        _MAX_BOTTOM_SPREAD
    ):
        return None
    if strip.shape[1] - (number[-1].x + number[-1].w) > max_right_slack:
        return None
    return int(text)


@scaled.agreed
def read_left_number(
    strip: Frame,
    digits: Mapping[str, np.ndarray],
    *,
    tint: tuple[int, int, int] = (255, 255, 255),
    max_left_slack: int = _MAX_LEFT_SLACK,
    min_score: float = 0.80,
    min_margin: float = 0.05,
) -> int | None:
    """Read the left-aligned number at the start of ``strip`` (BGR); ``None`` when unsure.

    The loot of an enemy village is written over the map without a bar behind it and in a
    tint of its own: ``tint`` (BGR) is the colour of the glyph cores, which is scaled to
    white first. The number is the run of glyphs from the left edge up to the first gap
    that is wider than the gap between two groups of three; what lies right of that gap is
    map, unless it has the size and the baseline of a digit (then the answer is None).
    Everything inside the run must be a digit, as in ``read_number``.

    Bright map (snow, light stone) is as white as a glyph after the scaling. It reaches the
    border of the strip, which no digit does, and is left out; a digit it is connected to
    goes with it, and the number is then None, never a shorter one.

    Known limit: the reader cannot know what it does not see. Something dark with a sharp
    edge that covers the right part of the number (nothing in the game is drawn over the
    loot) leaves its start, which is read as a shorter number when the digit groups still
    fit, and a digit cut by that edge can read as another digit. Digits left of such an
    edge are never changed, and bright things never shorten a number.
    """
    _require_strip(strip)
    _require_digits(digits)
    strip = _to_white(strip, tint)
    found = _candidates(strip)
    # A bright component that reaches the border of the strip is map (snow, light stone),
    # not a glyph: the black outline of the font keeps every digit away from it.
    glyphs = [glyph for glyph in found if not glyph.edge]
    if not glyphs or glyphs[0].x > max_left_slack:
        return None
    run = [glyphs[0]]
    for glyph in glyphs[1:]:
        if glyph.x - (run[-1].x + run[-1].w) > _GAP_BETWEEN[1]:
            break
        run.append(glyph)
    # A shape of a digit's size on the same baseline further right is a digit of this
    # number whose neighbour was lost: the run would be a part of the number.
    bottom = run[-1].y + run[-1].h
    if any(
        _digit_sized(glyph) and abs(glyph.y + glyph.h - bottom) <= _MAX_BOTTOM_SPREAD
        for glyph in glyphs[len(run) :]
    ):
        return None
    text = _digits_of(run, digits, min_score, min_margin)
    if text is None or not _evenly_spaced(run, text):
        return None
    if len(glyphs) != len(found) and _shadow_right_of(strip, run[-1]):
        return None
    return int(text)


def _shadow_right_of(strip: Frame, last: _Glyph) -> bool:
    """Whether the black shadow of the font goes on right of the glyph ``last``.

    Bright map that is connected to the core of a digit (through a gap in its outline)
    takes that digit along when it is dropped. The shadow below the digit stays: where the
    next digit would be, three black pixels side by side on the shadow rows give it away.
    """
    start = last.x + last.w + 2
    stop = start + _GAP_BETWEEN[1] + _GLYPH_WIDTH[1]
    bottom = last.y + last.h
    dark = strip[bottom : bottom + _SHADOW_DEPTH, start:stop].max(axis=2) <= _SHADOW_MAX
    if dark.shape[1] < 3:
        return False
    return bool((dark[:, :-2] & dark[:, 1:-1] & dark[:, 2:]).any())


def _icon_matches(frame: Frame, spec: CounterSpec, tolerance: int) -> bool:
    probe = spec.icon_probe.crop(frame).reshape(-1, 3)
    median = np.median(probe, axis=0)
    return all(abs(float(median[c]) - spec.icon_color[c]) <= tolerance for c in range(3))


def read_counters(
    frame: Frame,
    specs: Sequence[CounterSpec],
    digits: Mapping[str, np.ndarray],
    *,
    icon_tolerance: int = 30,
    min_score: float = 0.80,
    min_margin: float = 0.05,
) -> dict[str, int | None]:
    """Read every counter of ``specs`` from one frame. A single read may still be a number
    the counter only passes through while it counts up; callers confirm it with a second.
    """
    if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3:
        raise VisionError("frame must be a uint8 BGR image of shape (height, width, 3)")
    size = Size(frame.shape[1], frame.shape[0])
    values: dict[str, int | None] = {}
    for spec in specs:
        try:
            spec.region.require_inside(size)
            spec.icon_probe.require_inside(size)
        except ValueError as exc:
            raise VisionError(f"counter {spec.name!r}: {exc}") from exc
        if not _icon_matches(frame, spec, icon_tolerance):
            # Another row layout than the measured one: do not read a foreign number.
            values[spec.name] = None
            continue
        values[spec.name] = read_number(
            spec.region.crop(frame), digits, min_score=min_score, min_margin=min_margin
        )
    return values
