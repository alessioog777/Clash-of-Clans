"""Reading the result screen of a battle: stars, damage and loot. Pure, for logging only.

The screen was seen after battles won with three stars (German, then English). Everything
here is fixed to that look in a 1200x750 frame, and whatever looks different is ``None``:

* the three loot numbers are white digits of the counter font, drawn larger, each left of
  its resource icon. A row is read only while its icon has its full colour and the gold
  icon too: the screen fades in. That keeps a fading frame from being read; it does not
  wait for the numbers, which count up from 0 and go on doing so for about half a
  second after the screen is fully drawn;
* the damage is green on the middle star ("100 %" in German, "100%" in English:
  captures/en/atk2 f06, whose stars sit where the German ones did);
* a star that was won is silver. How a star that was not won looks was never seen, so the
  reader knows three stars or nothing.

One read is therefore not a result: on a fully drawn screen it returned 74 334 gold while
the number was on its way to 1 305 102. Never use a single read. ``confirm_result`` keeps
only what two reads agree on; take them some time apart (``attack_home.WayHome`` reads
the frames of two looks in a row).

Known limit, as for every number whose start is not marked: the numbers end at a fixed
place and start wherever their length puts them. Something dark that covers the first
digits exactly between two digits (nothing in the game is drawn there) leaves a shorter
number that reads as one.
"""

from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path

import cv2
import numpy as np

from cocbot.counters import load_digit_templates, read_number
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Region, Size

FRAME_SIZE = Size(1200, 750)
LOOT_NAMES = ("gold", "elixir", "dark_elixir")
# Per loot row: the strip its right-aligned number ends in, a probe on its icon and the
# colour of that icon ([b, g, r]).
_ROWS: dict[str, tuple[Region, Region, tuple[int, int, int]]] = {
    "gold": (Region(470, 326, 162, 40), Region(652, 338, 14, 14), (19, 214, 255)),
    "elixir": (Region(470, 375, 162, 40), Region(652, 388, 12, 12), (255, 44, 228)),
    "dark_elixir": (Region(470, 424, 162, 40), Region(652, 438, 12, 12), (62, 41, 58)),
}
# A frame that still fades in was 17 and more away from the icon colours; a finished one 1.
_ICON_TOLERANCE = 8
# The digits are 21 pixels high, those of the counter templates 13.
_LOOT_SCALE = 0.62
# Probes on the three stars, beside the text on the middle one, and the silver of a star.
_STAR_PROBES = (Region(455, 150, 40, 30), Region(590, 136, 20, 10), Region(707, 150, 40, 30))
_STAR_COLORS = ((229, 215, 206), (222, 206, 195), (229, 215, 206))
_STAR_TOLERANCE = 12
# The damage: green digits and a percent sign, centred on the middle star.
_PERCENT_AREA = Region(540, 104, 120, 34)
# Green minus the larger of blue and red: 64 inside a digit, below 0 on the silver star.
_GREEN_FULL = 60
_PERCENT_SCALE = 0.70
_SIGN_WIDTH, _SIGN_HEIGHT = (14, 22), (16, 22)
_MIN_GLYPH_HEIGHT = 12
_MIN_SIGN_SCORE = 0.85
PERCENT_SIGN = "battle/percent_sign.png"
PERCENT_SIGN_EN = "battle/percent_sign_en.png"
# Per sign: its template and the gap between the last digit and it, in pixels. The
# German game writes "100 %" (gap 7 to 15), the English one "100%" (captures/en/atk2 f06:
# gap 2).
_SIGNS = ((PERCENT_SIGN, (7, 15)), (PERCENT_SIGN_EN, (1, 4)))


@dataclass(frozen=True)
class ResultTemplates:
    digits: Mapping[str, np.ndarray]
    # Per look of the sign (see ``_SIGNS``): uint8, white sign on black, as cut from the
    # green mask, and the gap before it.
    percent_signs: tuple[tuple[np.ndarray, tuple[int, int]], ...]


@dataclass(frozen=True)
class BattleResult:
    """What a result screen says; None = not readable."""

    stars: int | None = None
    percent: int | None = None
    gold: int | None = None
    elixir: int | None = None
    dark_elixir: int | None = None

    @property
    def complete(self) -> bool:
        return all(getattr(self, field.name) is not None for field in fields(self))


def load_result_templates(templates_dir: Path) -> ResultTemplates:
    signs = []
    for relative, gap in _SIGNS:
        sign = cv2.imread(str(templates_dir / relative), cv2.IMREAD_GRAYSCALE)
        if sign is None:
            raise VisionError(f"percent sign template not found: {templates_dir / relative}")
        signs.append((sign, gap))
    return ResultTemplates(load_digit_templates(templates_dir / "digits"), tuple(signs))


def _is_sign(found: np.ndarray, gap: int, templates: ResultTemplates) -> bool:
    """Whether ``found`` (a box of the green mask, ``gap`` pixels right of the last digit)
    is a percent sign of one of the known looks."""
    for sign, (low, high) in templates.percent_signs:
        if not low <= gap <= high:
            continue
        if abs(sign.shape[0] - found.shape[0]) > 2 or abs(sign.shape[1] - found.shape[1]) > 2:
            continue
        resized = cv2.resize(found, (sign.shape[1], sign.shape[0]), interpolation=cv2.INTER_LINEAR)
        if float(cv2.matchTemplate(resized, sign, cv2.TM_CCOEFF_NORMED)[0, 0]) >= _MIN_SIGN_SCORE:
            return True
    return False


def _is_color(frame: Frame, probe: Region, color: tuple[int, int, int], tolerance: int) -> bool:
    median = np.median(probe.crop(frame).reshape(-1, 3), axis=0)
    return all(abs(float(median[c]) - color[c]) <= tolerance for c in range(3))


def _scaled(strip: Frame, scale: float) -> Frame:
    return cv2.resize(strip, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def green_mask(area: Frame) -> np.ndarray:
    """``area`` with everything that is not the green of the damage text black, and that
    green white (uint8, one channel)."""
    wide = area.astype(np.int16)
    green = wide[:, :, 1] - np.maximum(wide[:, :, 0], wide[:, :, 2])
    return np.clip(green * (255.0 / _GREEN_FULL), 0, 255).astype(np.uint8)


def _read_percent(frame: Frame, templates: ResultTemplates) -> int | None:
    mask = green_mask(_PERCENT_AREA.crop(frame))
    count, _, stats, _ = cv2.connectedComponentsWithStats(
        (mask >= 200).astype(np.uint8), connectivity=8
    )
    boxes = sorted(
        (int(x), int(y), int(w), int(h))
        for x, y, w, h, _ in stats[1:count]
        if h >= _MIN_GLYPH_HEIGHT
    )
    if len(boxes) < 2:
        return None
    (x, y, w, h), last_digit = boxes[-1], boxes[-2]
    gap = x - (last_digit[0] + last_digit[2])
    if not (_SIGN_WIDTH[0] <= w <= _SIGN_WIDTH[1] and _SIGN_HEIGHT[0] <= h <= _SIGN_HEIGHT[1]):
        return None
    if not _is_sign(mask[y : y + h, x : x + w], gap, templates):
        return None
    left = max(boxes[0][0] - 4, 0)
    digits = mask[:, left : last_digit[0] + last_digit[2] + 4]
    strip = _scaled(cv2.merge([digits, digits, digits]), _PERCENT_SCALE)
    value = read_number(strip, templates.digits)
    return value if value is not None and 0 <= value <= 100 else None


def read_battle_result(frame: Frame, templates: ResultTemplates) -> BattleResult:
    """One read of ``frame``. A frame of another size or another screen gives no values.

    The loot numbers of one read may still be counting up (see the module text): pass two
    reads to ``confirm_result`` before a value is used."""
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.ndim != 3
        or frame.shape[2] != 3
    ):
        raise VisionError("frame must be a uint8 BGR image of shape (height, width, 3)")
    if frame.shape[:2] != (FRAME_SIZE.height, FRAME_SIZE.width):
        return BattleResult()
    gold_probe, gold_color = _ROWS["gold"][1], _ROWS["gold"][2]
    if not _is_color(frame, gold_probe, gold_color, _ICON_TOLERANCE):
        return BattleResult()
    loot: dict[str, int | None] = {}
    for name, (region, probe, color) in _ROWS.items():
        loot[name] = None
        if _is_color(frame, probe, color, _ICON_TOLERANCE):
            loot[name] = read_number(_scaled(region.crop(frame), _LOOT_SCALE), templates.digits)
    won = all(
        _is_color(frame, probe, color, _STAR_TOLERANCE)
        for probe, color in zip(_STAR_PROBES, _STAR_COLORS, strict=True)
    )
    return BattleResult(stars=3 if won else None, percent=_read_percent(frame, templates), **loot)


def confirm_result(first: BattleResult, second: BattleResult) -> BattleResult:
    """The values two reads agree on; a value that differs (a number still counting up)
    or that one read lacks is None."""
    return BattleResult(
        **{
            field.name: getattr(first, field.name)
            if getattr(first, field.name) == getattr(second, field.name)
            else None
            for field in fields(BattleResult)
        }
    )


def format_result(result: BattleResult) -> str:
    """One log line; an unread value is printed as ``?``."""
    values = ((field.name, getattr(result, field.name)) for field in fields(BattleResult))
    return " ".join(f"{name}={'?' if value is None else value}" for name, value in values)
