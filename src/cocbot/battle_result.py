"""Reading the result screen of a battle: stars, damage and loot. Pure, for logging only.

The screen was seen after battles won with three stars (German, then English) and after
a defeat (English, captures/en/result 20261219-2155*: no star, 44 %). Everything here is
fixed to that look in a 1200x750 frame, and whatever looks different is ``None``:

* the three loot numbers are white digits of the counter font, drawn larger, each left of
  its resource icon. A row is read only while its icon has its full colour and the gold
  icon too: the screen fades in. That keeps a fading frame from being read; it does not
  wait for the numbers, which count up from 0 and go on doing so for about half a
  second after the screen is fully drawn. During a loot event the digits are yellow (as
  on the scout screen, captures/en/atk2 f06; a cake and "2x" stand right of the icon):
  a row whose bright pixels are mostly that yellow is read with it;
* the damage is green on the middle star ("100 %" in German, "100%" in English:
  captures/en/atk2 f06, whose stars sit where the German ones did);
* the three stars sit in three fixed places, the middle one higher and bigger. A star
  that was won is silver; one that was not is a dark, see-through star over the village.
  Each place is read alone (silver, dark or neither), and the stars are counted only when
  every place is one or the other and the won ones come first, from the left: the game
  fills them in that order. One and two stars were never seen; the tests paste the stars
  of the two seen screens into each other.

After a battle of the clan war (seen once, 29.12.2026: two stars, 62 %) the green button says
"War Map", the won stars are gold, and all of it lies elsewhere. That button, fully drawn, tells
that screen, not the gold icon: stars and damage are read there without any loot, too.

One read is therefore not a result: on a fully drawn screen it returned 74 334 gold while
the number was on its way to 1 305 102. Never use a single read. ``confirm_result`` keeps
only what two reads agree on; ``ResultWatch`` takes the reads of the looks at one result
screen in a row and gives the result once three looks in a row agree on every value, or,
after ``RESULT_READ_S``, the last value of each that two looks in a row agreed on.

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
from cocbot.images import read_image
from cocbot.vision import Template, difference, load_template, match_in_region

FRAME_SIZE = Size(1200, 750)
# A result that is not read in full is given after this many seconds of reads.
RESULT_READ_S = 6.0
LOOT_NAMES = ("gold", "elixir", "dark_elixir")
# Per loot row: the strip its right-aligned number ends in, a probe on its icon and the
# colour of that icon ([b, g, r]).
_Rows = dict[str, tuple[Region, Region, tuple[int, int, int]]]
_Loot = dict[str, int | None]
_ROWS: _Rows = {
    "gold": (Region(470, 326, 162, 40), Region(652, 338, 14, 14), (19, 214, 255)),
    "elixir": (Region(470, 375, 162, 40), Region(652, 388, 12, 12), (255, 44, 228)),
    "dark_elixir": (Region(470, 424, 162, 40), Region(652, 438, 12, 12), (62, 41, 58)),
}
# Without dark elixir (a defeat, live 26.12.) two rows are left, further down.
_TWO_ROWS: _Rows = {
    name: (Region(at.x, at.y + down, at.w, at.h), Region(on.x, on.y + down, on.w, on.h), color)
    for name, down in (("gold", 24), ("elixir", 29))
    for at, on, color in (_ROWS[name],)
}
# After a ranked battle (live 26.12.) a fourth row shows the trophies: the rows are closer and
# their digits a little smaller.
_RANKED_ROWS: _Rows = {
    name: (Region(at.x, at.y - up, at.w, at.h), Region(on.x, on.y - up, on.w, on.h), color)
    for (name, (at, on, color)), up in zip(_ROWS.items(), (24, 27, 31), strict=True)
}
# After a battle of the clan war: smaller icons, so each probe has the colour seen there.
_WAR_ROWS: _Rows = {
    "gold": (Region(450, 321, 162, 40), Region(631, 341, 12, 12), (4, 188, 245)),
    "elixir": (Region(450, 370, 162, 40), Region(632, 387, 12, 12), (213, 88, 228)),
    "dark_elixir": (Region(450, 417, 162, 40), Region(639, 431, 12, 12), (113, 81, 102)),
}
# Its stars and its damage are the usual ones, so many pixels further down.
_WAR_DOWN = 42
# "Defeat" is red, "Victory" gold: 0.198 of the pixels twice, 0.0001 of a victory.
_WAR_WORD_AT, _DEFEAT_SHARE = Region(500, 235, 200, 50), 0.1
# The label of its button and where it is.
WAR_MAP = "battle/war_map_en.png"
_WAR_MAP_AT = Region(531, 633, 138, 48)
_WAR_MAP_SCORE, _WAR_MAP_DIFF = 0.9, 12.0
# A frame that still fades in was 17 and more away from the icon colours; a finished one 1.
_ICON_TOLERANCE = 8
# The digits are 21 pixels high, those of the counter templates 13.
_LOOT_SCALE, _RANKED_SCALE = 0.62, 0.65
# The digits during a loot event ([b, g, r]): pixels this bright are digit cores, and a row
# with more than half of them yellow (blue at most _YELLOW_BLUE) is read with the event's
# tint.
_WHITE = (255, 255, 255)
_EVENT_TINT = (102, 255, 255)
_BRIGHT = 200
_YELLOW_BLUE = 160
# The three stars, cut from the silver of captures/en/atk2 f06 (holes filled): grey 85,
# 170 and 255 from the left, black elsewhere. Placed at ``_STARS_AT.x/y``.
STAR_SHAPES = "battle/result_stars.png"
_STARS_AT = Region(400, 20, 400, 200)
# Per star, the rows (frame y) of it that are read: above the ribbon, and on the middle
# star below its text. The shape is shrunk by ``_STAR_INSET`` so that a star that is a
# little off still covers what is read.
_STAR_ROWS = ((95, 165), (142, 178), (95, 165))
_STAR_INSET = 5
# Beside the stars (3 to 10 pixels off any of them, above ``_BACKGROUND_BOTTOM``): the
# village that an empty star darkens.
_BACKGROUND_OFF = (3, 10)
_BACKGROUND_BOTTOM = 160
# Silver: every channel at least this, and the channels this close to each other.
_SILVER_LOW, _SILVER_SPREAD = 150, 45
# The gold of a won star of the clan war: red at least this, and blue this far below it.
_GOLD_LOW, _GOLD_OVER_BLUE = 200, 70
# A won star was 100 % silver (or gold), an empty one 0 %; a star counts as one of both from these.
_WON_SHARE, _EMPTY_SHARE = 0.85, 0.05
# An empty star had 0.51 to 0.63 of the brightness beside it.
_EMPTY_DARKER = 0.8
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
    # Within ``_STARS_AT``: per star, the pixels that are read, and those beside the stars.
    star_cores: tuple[np.ndarray, ...]
    star_background: np.ndarray
    # The label of the button after a battle of the clan war.
    war_map: Template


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
        sign = read_image(templates_dir / relative, cv2.IMREAD_GRAYSCALE)
        if sign is None:
            raise VisionError(f"percent sign template not found: {templates_dir / relative}")
        signs.append((sign, gap))
    shapes = read_image(templates_dir / STAR_SHAPES, cv2.IMREAD_GRAYSCALE)
    if shapes is None or shapes.shape != (_STARS_AT.h, _STARS_AT.w):
        raise VisionError(f"star shapes not found: {templates_dir / STAR_SHAPES}")
    cores, background = _star_areas(shapes)
    return ResultTemplates(
        load_digit_templates(templates_dir / "digits"),
        tuple(signs),
        cores,
        background,
        load_template(templates_dir / WAR_MAP),
    )


def _star_areas(shapes: np.ndarray) -> tuple[tuple[np.ndarray, ...], np.ndarray]:
    """The pixels read per star and those beside the stars (bool, ``_STARS_AT`` sized)."""
    rows = np.arange(_STARS_AT.y, _STARS_AT.y + _STARS_AT.h)[:, None]
    inset = np.ones((2 * _STAR_INSET + 1,) * 2, np.uint8)
    cores = []
    for grey, (top, bottom) in zip((85, 170, 255), _STAR_ROWS, strict=True):
        star = cv2.erode((shapes == grey).astype(np.uint8), inset).astype(bool)
        cores.append(star & (rows >= top) & (rows < bottom))
    stars = (shapes > 0).astype(np.uint8)
    near, far = (np.ones((2 * d + 1,) * 2, np.uint8) for d in _BACKGROUND_OFF)
    beside = cv2.dilate(stars, far).astype(bool) & ~cv2.dilate(stars, near).astype(bool)
    return tuple(cores), beside & (rows < _BACKGROUND_BOTTOM)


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


def _digit_tint(strip: Frame) -> tuple[int, int, int]:
    """The colour of the loot digits in ``strip``: white, or yellow during a loot event."""
    pixels = strip.reshape(-1, 3)
    bright = pixels[pixels.max(axis=1) >= _BRIGHT]
    if len(bright) and float(np.mean(bright[:, 0] <= _YELLOW_BLUE)) > 0.5:
        return _EVENT_TINT
    return _WHITE


def _scaled(strip: Frame, scale: float) -> Frame:
    return cv2.resize(strip, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def green_mask(area: Frame) -> np.ndarray:
    """``area`` with everything that is not the green of the damage text black, and that
    green white (uint8, one channel)."""
    wide = area.astype(np.int16)
    green = wide[:, :, 1] - np.maximum(wide[:, :, 0], wide[:, :, 2])
    return np.clip(green * (255.0 / _GREEN_FULL), 0, 255).astype(np.uint8)


def _read_stars(frame: Frame, templates: ResultTemplates, gold: bool = False) -> int | None:
    """0 to 3, or None when a star is neither silver (``gold``: gold) nor dark or the order is
    wrong."""
    wide = _STARS_AT.crop(frame).astype(np.int16)
    low, high = wide.min(axis=2), wide.max(axis=2)
    if gold:
        shines = (wide[:, :, 2] >= _GOLD_LOW) & (wide[:, :, 2] - wide[:, :, 0] >= _GOLD_OVER_BLUE)
    else:
        shines = (low >= _SILVER_LOW) & (high - low <= _SILVER_SPREAD)
    beside = float(np.mean(high[templates.star_background]))
    won = []
    for core in templates.star_cores:
        share = float(np.mean(shines[core]))
        if share >= _WON_SHARE:
            won.append(True)
        elif share <= _EMPTY_SHARE and float(np.mean(high[core])) <= _EMPTY_DARKER * beside:
            won.append(False)
        else:
            return None
    count = sum(won)
    return count if won == [True] * count + [False] * (len(won) - count) else None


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


def _after_war_battle(frame: Frame, templates: ResultTemplates) -> bool:
    match = match_in_region(frame, templates.war_map, _WAR_MAP_AT)
    return (
        match.score >= _WAR_MAP_SCORE
        and difference(frame, templates.war_map, match) <= _WAR_MAP_DIFF
    )


def _war_stars(
    frame: Frame, higher: Frame, templates: ResultTemplates, percent: int | None
) -> int | None:
    """The own stars. A star that the clan had already is pale gold and says nothing about this
    battle; "Defeat" and 100 % do (seen on 29.12.2026: 0 stars twice, 3 once)."""
    if percent == 100:
        return 3
    word = _WAR_WORD_AT.crop(frame).astype(np.int16)
    red = (word[:, :, 2] >= 200) & (word[:, :, 1] <= 130) & (word[:, :, 0] <= 90)
    if float(np.mean(red)) >= _DEFEAT_SHARE:
        return 0 if percent is None or percent < 50 else None
    # A victory has a star: none is only seen while they are still on their way.
    return _read_stars(higher, templates, gold=True) or None


def _read_loot(frame: Frame, rows: _Rows, scale: float, digits: Mapping[str, np.ndarray]) -> _Loot:
    loot: _Loot = {}
    for name, (region, probe, color) in rows.items():
        loot[name] = None
        if _is_color(frame, probe, color, _ICON_TOLERANCE):
            strip = region.crop(frame)
            loot[name] = read_number(_scaled(strip, scale), digits, tint=_digit_tint(strip))
    return loot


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
    if _after_war_battle(frame, templates):
        higher = frame[_WAR_DOWN:]
        percent = _read_percent(higher, templates)
        return BattleResult(
            stars=_war_stars(frame, higher, templates, percent),
            percent=percent,
            **_read_loot(frame, _WAR_ROWS, _LOOT_SCALE, templates.digits),
        )
    looks = (
        (_ROWS, _LOOT_SCALE),
        (_RANKED_ROWS, _RANKED_SCALE),
        (_TWO_ROWS, _LOOT_SCALE),
    )
    lit = [look for look in looks if _is_color(frame, *look[0]["gold"][1:], _ICON_TOLERANCE)]
    if not lit:
        return BattleResult()
    rows, scale = lit[0]
    loot = _read_loot(frame, rows, scale, templates.digits)
    if rows is _TWO_ROWS and loot["elixir"] is not None:
        loot["dark_elixir"] = 0  # the row is missing when there was none to get
    return BattleResult(
        stars=_read_stars(frame, templates), percent=_read_percent(frame, templates), **loot
    )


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


def merge_results(earlier: BattleResult, later: BattleResult) -> BattleResult:
    """``later``, with what it lacks taken from ``earlier``."""
    return BattleResult(
        **{
            field.name: getattr(earlier, field.name)
            if getattr(later, field.name) is None
            else getattr(later, field.name)
            for field in fields(BattleResult)
        }
    )


class ResultWatch:
    """The reads of one result screen, in the order of the looks, until it is read."""

    def __init__(self, since: float, least_s: float = 0.0) -> None:
        """``least_s``: no result before the screen was shown so long."""
        self._since = since
        self._least_s = least_s
        self._read: BattleResult | None = None
        self._pair: BattleResult | None = None
        self._agreed = BattleResult()

    def add(self, at: float, read: BattleResult) -> BattleResult | None:
        """The result once it is known (see the module text), else None."""
        last, self._read = self._read, read
        if last is None:
            return None
        pair, earlier = confirm_result(last, read), self._pair
        self._pair = pair
        self._agreed = merge_results(self._agreed, pair)
        shown_s = at - self._since
        if pair.complete and pair == earlier and shown_s >= self._least_s:
            return pair
        return self._agreed if shown_s >= RESULT_READ_S else None
