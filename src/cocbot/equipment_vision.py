"""What the hero equipment tab and an equipment's upgrade dialog show. Pure: no I/O
besides templates (``assets/templates/equipment``).

Every reader prefers no answer to a wrong one: a row's price is read only when its icon is
the shiny ore's, a dialog title only names an item that clearly beats every other known
name, and a button's price line only when every mark on it is a number or a known ore
icon (a gem, an unknown icon or an unreadable number make the whole line None).
"""

from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import (
    CounterSpec,
    _candidates,
    _classify,
    _digit_sized,
    read_counters,
    read_number,
)
from cocbot.equipment_layout import (
    ANVIL_TAB_INDEX,
    CONFIRM_AREA,
    COUNTER_COLORS,
    COUNTER_PROBES,
    COUNTER_REGIONS,
    DIALOG_COLORS,
    DIALOG_COUNTERS,
    DIALOG_COUNTERS_WIDE,
    DIALOG_PROBES,
    DIALOG_X_AREA,
    FRAME,
    HEADER_AREA,
    ICON_AREA_X,
    ICON_DY,
    ITEMS,
    LIST,
    PRICE_DY,
    PRICE_LINE,
    PRICE_X,
    QUESTION_BAND,
    ROW_TAP_X,
    STATUS_AREA,
    STATUS_DXY,
    TEMPLATE_DIR,
    TITLE_BAND,
    TITLE_SCALES,
)
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region
from cocbot.glyphs import _digits
from cocbot.upgrade_menu_layout import ACTIVE_TAB_MIN_RATIO
from cocbot.upgrade_menu_screens import menu_x
from cocbot.upgrade_menu_vision import tab_lights
from cocbot.vision import TEMPLATES_DIR, Template, difference, load_template, match_in_region

# Template checks: correlation at least MIN_SCORE, mean absolute difference at most MAX_DIFF.
MIN_SCORE = 0.85
MAX_DIFF = 30.0
NAME_SCORE = 0.9
NAME_DIFF = 25.0
# A dialog title names an item when its scaled name scores TITLE_SCORE and leads every
# other name by TITLE_MARGIN (captures: 0.855..0.933 for the right name, 0.70 at most for
# any other; "Rage" also fits the "rage" of "Upgrade").
TITLE_SCORE = 0.8
TITLE_MARGIN = 0.12
# Soft white: the darkest channel scaled from SOFT_LOW..255 to 0..1.
SOFT_LOW = 120
MIN_SPREAD = 0.01
WHITE = 200
# Plain numbers (the dialog's counters and its button): the glyphs are scaled to the
# counter templates' height (13 px) from their own height; each of these target heights
# is tried and at least two must give the same number, none another.
PLAIN_HEIGHTS = (12.5, 13.0, 13.5)
PLAIN_GAP = (-2, 4)
MIN_GLYPH_H = 8
# The price line: dark outline pixels mark numbers and icons; columns of marks closer
# than MARK_GAP are one mark. An ore icon scores ICON_SCORE at one of ICON_SCALES.
DARK = 90
MARK_GAP = 4
ICON_SCORE = 0.8
ICON_DIFF = 40.0
ICON_SCALES = (0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15, 1.2)
BUTTON_ORES = ("shiny", "glowy")
# The green of the button left of its label.
GREEN_PROBE = Region(840, 615, 60, 20)
GREEN_MIN, GREEN_LEAD, GREEN_SHARE = 150, 30, 0.9
_INTER = {True: cv2.INTER_AREA, False: cv2.INTER_LINEAR}


@dataclass(frozen=True)
class Row:
    """An equipped item of the list: where its name is and its price (shiny ore only)."""

    item: str
    top: int
    price: int | None

    @property
    def tap(self) -> Point:
        return Point(ROW_TAP_X, self.top + 7)


@cache
def template(name: str) -> Template:
    return load_template(TEMPLATES_DIR / TEMPLATE_DIR / f"{name}.png")


def _require(frame: Frame) -> Frame:
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.ndim != 3
        or frame.shape[:2] != (FRAME.height, FRAME.width)
    ):
        raise VisionError(f"the equipment readers need a uint8 BGR frame of {FRAME}")
    return frame


def found(
    frame: Frame, name: str, area: Region, min_score: float = MIN_SCORE, max_diff: float = MAX_DIFF
) -> Point | None:
    """Top-left of template ``name`` in ``area`` when it is clearly there."""
    tpl = template(name)
    match = match_in_region(frame, tpl, area)
    if match.score < min_score or difference(frame, tpl, match) > max_diff:
        return None
    return match.location


# -- the anvil tab ----------------------------------------------------------------------
def anvil_tab_lit(frame: Frame) -> bool:
    means = tab_lights(frame)
    lit = means[ANVIL_TAB_INDEX]
    others = [m for i, m in enumerate(means) if i != ANVIL_TAB_INDEX]
    return all(lit >= other * ACTIVE_TAB_MIN_RATIO for other in others)


def dialog_shown(frame: Frame) -> bool:
    """An equipment dialog's red X."""
    return found(_require(frame), "dialog_x", DIALOG_X_AREA) is not None


def forge_shown(frame: Frame) -> bool:
    """The menu with its anvil tab lit, "Hero Equipment", its X and no dialog over it."""
    _require(frame)
    return (
        found(frame, "header_en", HEADER_AREA) is not None
        and menu_x(frame) is not None
        and anvil_tab_lit(frame)
        and not dialog_shown(frame)
    )


def read_ore(frame: Frame) -> dict[str, int | None]:
    """The three ore counters above the menu (one read: callers confirm with a second)."""
    specs = [
        CounterSpec(ore, COUNTER_REGIONS[ore], COUNTER_PROBES[ore], COUNTER_COLORS[ore])
        for ore in COUNTER_REGIONS
    ]
    ore = read_counters(_require(frame), specs, _digits())
    if scaled.wide() and None in ore.values():
        # Digits that touch in the soft picture: "32" was one glyph.
        soft = cv2.GaussianBlur(frame, (0, 0), 1.0)
        sharp = read_counters(cv2.addWeighted(frame, 1.5, soft, -0.5, 0), specs, _digits())
        ore = {name: sharp[name] if value is None else value for name, value in ore.items()}
    return ore


def read_rows(frame: Frame) -> list[Row]:
    """The equipped items the list shows, top to bottom. A price that is not one shiny
    number with the shiny icon right of it is None (two ores, starry, unread)."""
    _require(frame)
    rows = []
    for item in ITEMS:
        at = found(frame, f"name_{item}", LIST, NAME_SCORE, NAME_DIFF)
        if at is None:
            continue
        status = Region(at.x + STATUS_DXY[0], at.y + STATUS_DXY[1], *STATUS_AREA)
        if found(frame, "equipped_en", status) is None:
            continue
        rows.append(Row(item, at.y, _row_price(frame, at.y)))
    return sorted(rows, key=lambda row: row.top)


def _row_price(frame: Frame, top: int) -> int | None:
    icon = Region(ICON_AREA_X[0], top + ICON_DY[0], ICON_AREA_X[1] - ICON_AREA_X[0],
                  ICON_DY[1] - ICON_DY[0])  # fmt: skip
    if found(frame, "list_shiny", icon) is None:
        return None
    strip = frame[top + PRICE_DY[0] : top + PRICE_DY[1], PRICE_X[0] : PRICE_X[1]]
    return read_number(strip, _digits())


# -- the upgrade dialog -----------------------------------------------------------------
def soft_white(image: np.ndarray) -> np.ndarray:
    low = image.min(axis=2).astype(np.float32)
    return np.clip((low - SOFT_LOW) / (255 - SOFT_LOW), 0, 1)


@cache
def _name_masks(item: str) -> tuple[np.ndarray, ...]:
    mask = soft_white(template(f"name_{item}").image)
    return tuple(
        cv2.resize(mask, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
        for scale in TITLE_SCALES
    )


def title_scores(frame: Frame) -> dict[str, float]:
    """How well each item's name fits the dialog title (best over the scales)."""
    band = soft_white(TITLE_BAND.crop(_require(frame)))
    scores = {}
    for item in ITEMS:
        best = 0.0
        for mask in _name_masks(item):
            if mask.shape[0] > band.shape[0] or mask.shape[1] > band.shape[1]:
                continue
            result = np.nan_to_num(cv2.matchTemplate(band, mask, cv2.TM_CCOEFF_NORMED))
            # A window without contrast (the empty band right of a short title) has no
            # defined correlation: it counts as no match.
            h, w = mask.shape
            mean = cv2.boxFilter(band, -1, (w, h), normalize=True, anchor=(0, 0))
            square = cv2.boxFilter(band * band, -1, (w, h), normalize=True, anchor=(0, 0))
            spread = (square - mean * mean)[: result.shape[0], : result.shape[1]]
            result[spread < MIN_SPREAD] = 0.0
            best = max(best, float(result.max()))
        scores[item] = best
    return scores


def title_item(frame: Frame) -> str | None:
    """The item whose name the dialog title shows; None when unsure."""
    ranked = sorted(((s, item) for item, s in title_scores(frame).items()), reverse=True)
    (best, item), (second, _) = ranked[0], ranked[1]
    if best < TITLE_SCORE or best - second < TITLE_MARGIN:
        return None
    return item


def title_question(frame: Frame) -> bool:
    """The title starts with "Upgrade" (the question before Confirm, not "<Name> Level")."""
    return found(_require(frame), "upgrade_en", QUESTION_BAND) is not None


def confirm_label(frame: Frame) -> bool:
    """The lit green button says "Confirm"."""
    _require(frame)
    return button_green(frame) and found(frame, "confirm_en", CONFIRM_AREA) is not None


def button_green(frame: Frame) -> bool:
    """The button's top left is lit green (137, 250, 215 on every capture), not grey."""
    pixels = GREEN_PROBE.crop(frame).reshape(-1, 3).astype(np.int32)
    b, g, r = pixels[:, 0], pixels[:, 1], pixels[:, 2]
    green = (g >= GREEN_MIN) & (g - r >= GREEN_LEAD) & (g - b >= GREEN_LEAD)
    return float(green.mean()) >= GREEN_SHARE


def read_plain(strip: Frame) -> int | None:
    """A plain number (no groups) of white glyphs larger than the counters'; None when
    unsure. Nothing else white may be in ``strip``."""
    low = strip.min(axis=2)
    count, _, stats, _ = cv2.connectedComponentsWithStats((low >= WHITE).astype(np.uint8))
    heights = [int(stats[i][3]) for i in range(1, count) if stats[i][3] >= MIN_GLYPH_H]
    if not heights:
        return None
    height = float(np.median(heights))
    answers = [_plain_at(strip, target / height) for target in PLAIN_HEIGHTS]
    known = {a for a in answers if a is not None}
    if len(known) != 1 or sum(a is not None for a in answers) < 2:
        return None
    return known.pop()


def _plain_at(strip: Frame, scale: float) -> int | None:
    small = cv2.resize(strip, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    glyphs = _candidates(small)
    if not glyphs or any(not _digit_sized(glyph) for glyph in glyphs):
        return None
    text = ""
    for glyph in glyphs:
        digit = _classify(glyph, _digits(), 0.8, 0.05)
        if digit is None:
            return None
        text += digit
    bottoms = [glyph.y + glyph.h for glyph in glyphs]
    if max(bottoms) - min(bottoms) > 2:
        return None
    for left, right in zip(glyphs, glyphs[1:], strict=False):
        gap = right.x - (left.x + left.w)
        if not PLAIN_GAP[0] <= gap <= PLAIN_GAP[1]:
            return None
    if len(text) > 1 and text[0] == "0":
        return None
    return int(text)


def read_dialog_ore(frame: Frame) -> dict[str, int | None]:
    """The dialog's three ore counters; None for one whose icon is not where it was."""
    _require(frame)
    values: dict[str, int | None] = {}
    counters = DIALOG_COUNTERS_WIDE if scaled.wide() else DIALOG_COUNTERS
    for ore, region in counters.items():
        probe = DIALOG_PROBES[ore].crop(frame).reshape(-1, 3)
        median = np.median(probe, axis=0)
        color = DIALOG_COLORS[ore]
        if any(abs(float(median[c]) - color[c]) > 30 for c in range(3)):
            values[ore] = None
            continue
        values[ore] = read_plain(region.crop(frame))
    return values


@cache
def _icon_images(ore: str) -> tuple[np.ndarray, ...]:
    image = template(f"btn_{ore}").image
    return tuple(
        cv2.resize(image, None, fx=s, fy=s, interpolation=_INTER[s < 1]) for s in ICON_SCALES
    )


def _icons(line: Frame) -> list[tuple[int, int, str]]:
    """Ore icons on the price line: (left, right, ore), left to right, not overlapping."""
    hits: list[tuple[float, int, int, str]] = []
    for ore in BUTTON_ORES:
        for image in _icon_images(ore):
            h, w = image.shape[:2]
            if h > line.shape[0] or w > line.shape[1]:
                continue
            result = np.nan_to_num(cv2.matchTemplate(line, image, cv2.TM_CCOEFF_NORMED))
            for y, x in zip(*np.nonzero(result >= ICON_SCORE), strict=True):
                patch = line[y : y + h, x : x + w]
                if scaled.difference(patch, image) <= ICON_DIFF:
                    hits.append((float(result[y, x]), int(x), int(x) + w, ore))
    chosen: list[tuple[int, int, str]] = []
    for _, left, right, ore in sorted(hits, reverse=True):
        if all(right <= a or left >= b for a, b, _ in chosen):
            chosen.append((left, right, ore))
    return sorted(chosen)


def _marks(line: Frame, icons: list[tuple[int, int, str]]) -> list[tuple[int, int]]:
    """Runs of columns with dark outline pixels that no icon covers."""
    dark = (line.max(axis=2) < DARK).any(axis=0)
    for left, right, _ in icons:
        dark[max(0, left - 2) : right + 2] = False
    runs: list[tuple[int, int]] = []
    for x in np.nonzero(dark)[0].tolist():
        if runs and x - runs[-1][1] <= MARK_GAP:
            runs[-1] = (runs[-1][0], x + 1)
        else:
            runs.append((x, x + 1))
    return runs


def read_price_line(frame: Frame) -> dict[str, int] | None:
    """The price on the green button: {ore: amount}. None when any mark is not a number
    followed by a known ore icon (a gem, an unknown icon, an unread number)."""
    line = PRICE_LINE.crop(_require(frame))
    icons = _icons(line)
    marks = _marks(line, icons)
    if not icons or len(marks) != len(icons):
        return None
    price: dict[str, int] = {}
    for (start, end), (left, _, ore) in zip(marks, icons, strict=True):
        if end > left or ore in price:
            return None
        amount = read_plain(line[:, max(0, start - 2) : end + 2])
        if amount is None or amount <= 0:
            return None
        price[ore] = amount
    # Every number must sit right before its icon: nothing between them, in order.
    for index in range(1, len(icons)):
        if marks[index][0] < icons[index - 1][1]:
            return None
    return price
