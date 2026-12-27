"""What the backpack, an item's dialog and the treat bar show. Pure: no I/O besides templates.

Every reader prefers no answer to a wrong one: a title is read only when one title
template clearly beats all others, a slot only when exactly one slot shows the item, an
expiry only when every glyph is a digit or one of the units it knows ("H", "M"; a day
"D" or seconds were never captured and read as unknown).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import (
    _candidates,
    _classify,
    _Glyph,
    _prepare,
    _similarities,
    load_glyph_template,
)
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.glyphs import _digits
from cocbot.items_layout import (
    BACKPACK_SEARCH,
    BAG_HEADER_SEARCH,
    BAG_X,
    BANNER_SEARCH,
    BAR,
    BOX_SEARCH,
    CARD_FROM_INFO,
    CARD_FROM_USE,
    CARD_WIDTH,
    DIALOG_X,
    EXPIRY_X,
    EXPIRY_Y,
    FRAME,
    ICON_SIZE,
    ICON_X,
    ICON_Y,
    ITEMS,
    SELL_SEARCH,
    SLOT_SEARCH,
    SLOT_X,
    SLOT_Y,
    TEMPLATE_DIR,
    TITLE_SEARCH,
    TREATS,
    USE_SEARCH,
    WITH_ICON,
)
from cocbot.vision import TEMPLATES_DIR, Template, difference, load_template, match_in_region

# Template checks: normalised correlation at least MIN_SCORE and a mean absolute
# difference at the match of at most MAX_DIFF (a dimmed copy correlates as well).
MIN_SCORE = 0.85
MAX_DIFF = 30.0
# A title must beat every other title by this much.
TITLE_MARGIN = 0.08
# A slot shows an item when its icon scores this and leads every other slot by the margin.
SLOT_SCORE = 0.93
SLOT_MARGIN = 0.06
# Peaks of one template on the treat bar closer than this are one card.
PEAK_DISTANCE = 40
# Glyphs of the expiry: digits as the counters read them, units by their own templates.
DIGIT_SCORE, DIGIT_MARGIN = 0.80, 0.05
UNIT_SCORE, UNIT_MARGIN = 0.80, 0.10
UNITS = {"h": 60, "m": 1}
MAX_EXPIRY_MIN = 7 * 24 * 60
# "10d 13H 55M": the time an upgrade takes, only read when it is asked for.
DAY, MAX_DAYS = "d", 30


@cache
def template(name: str) -> Template:
    return load_template(TEMPLATES_DIR / TEMPLATE_DIR / f"{name}.png")


@cache
def _unit_templates(days: bool = False) -> dict[str, np.ndarray]:
    return {
        unit: load_glyph_template(TEMPLATES_DIR / TEMPLATE_DIR / f"letter_{unit}.png", "unit")
        for unit in (*UNITS, *([DAY] if days else []))
    }


def _require(frame: Frame) -> None:
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.ndim != 3
        or frame.shape[:2] != (FRAME.height, FRAME.width)
    ):
        raise VisionError(f"the items readers need a uint8 BGR frame of {FRAME}")


def score_at(frame: Frame, name: str, region: Region) -> tuple[float, Point]:
    """Best score of template ``name`` in ``region`` (0 when the difference is too big)."""
    tpl = template(name)
    match = match_in_region(frame, tpl, region)
    score = match.score if difference(frame, tpl, match) <= MAX_DIFF else 0.0
    return score, match.location


def found(frame: Frame, name: str, region: Region, min_score: float = MIN_SCORE) -> Point | None:
    """Top-left of template ``name`` in ``region`` when it is clearly there."""
    score, location = score_at(frame, name, region)
    return location if score >= min_score else None


def home_buttons(frame: Frame) -> bool:
    """The backpack and the treat box buttons of the village HUD."""
    _require(frame)
    return (
        found(frame, "backpack_button", BACKPACK_SEARCH) is not None
        and found(frame, "box_button", BOX_SEARCH) is not None
    )


def bag_shown(frame: Frame) -> bool:
    """The "Magic Items" window with its X, and no item dialog over it."""
    _require(frame)
    return (
        found(frame, "bag_header", BAG_HEADER_SEARCH) is not None
        and found(frame, "close_x", BAG_X) is not None
        and found(frame, "close_x", DIALOG_X) is None
    )


def dialog_shown(frame: Frame) -> bool:
    """An item dialog's X (its title may be one no template knows)."""
    _require(frame)
    return found(frame, "close_x", DIALOG_X) is not None


def dialog_title(frame: Frame) -> str | None:
    """The item whose title the open dialog shows; None when unsure or no dialog."""
    _require(frame)
    if not dialog_shown(frame):
        return None
    scores = sorted(
        ((score_at(frame, f"title_{spec.name}", TITLE_SEARCH)[0], spec.name) for spec in ITEMS),
        reverse=True,
    )
    (best, name), (second, _) = scores[0], scores[1]
    if best < MIN_SCORE or best - second < TITLE_MARGIN:
        return None
    return name


def use_button(frame: Frame) -> Point | None:
    """Top-left of the green "Use" of an item dialog; None without one."""
    _require(frame)
    return found(frame, "use_button", USE_SEARCH)


def sell_button(frame: Frame) -> bool:
    _require(frame)
    return found(frame, "sell_button", SELL_SEARCH) is not None


def slot_region(column: int, row: int) -> Region:
    half = ICON_SIZE // 2 + SLOT_SEARCH
    return Region(SLOT_X[column] - half, SLOT_Y[row] - half, 2 * half, 2 * half)


def find_slot(frame: Frame, item: str) -> Point | None:
    """Centre of the icon of ``item`` in the two visible rows of the backpack; None when
    no slot shows it clearly or a second slot comes close (the potions look alike: on the
    captures another potion scores up to 0.89 where the item itself scores 1.0)."""
    _require(frame)
    if item not in WITH_ICON:
        return None
    hits = sorted(
        (
            score_at(frame, f"icon_{item}", slot_region(column, row))
            for row in range(len(SLOT_Y))
            for column in range(len(SLOT_X))
        ),
        key=lambda hit: hit[0],
    )
    best, at = hits[-1]
    second = hits[-2][0]
    if best < SLOT_SCORE or best - second < SLOT_MARGIN:
        return None
    return Point(at.x + ICON_SIZE // 2, at.y + ICON_SIZE // 2)


@dataclass(frozen=True)
class TreatCard:
    left: int
    # Green with a "Use" banner (unused) or blue with an "i" (active).
    usable: bool
    kind: str | None
    # Minutes until a usable card expires; None when not read.
    expires_min: int | None
    # Centre of the "Use" banner (usable cards only).
    use_point: Point | None


def _peaks(frame: Frame, name: str, region: Region) -> list[Point]:
    """Top-left corners of every clear match of ``name`` in ``region``, left to right."""
    tpl = template(name)
    crop = np.ascontiguousarray(region.crop(frame))
    image = scaled.fitted(crop, tpl.image)
    height, width = image.shape[:2]
    dx, dy = scaled.offset(image, tpl.image)
    result = np.nan_to_num(cv2.matchTemplate(crop, image, cv2.TM_CCOEFF_NORMED), nan=0.0)
    points: list[Point] = []
    peaks = zip(*np.nonzero(result >= MIN_SCORE), strict=True)
    for y, x in sorted(peaks, key=lambda p: -result[p]):
        at = Point(region.x + int(x) + dx, region.y + int(y) + dy)
        if any(abs(at.x - p.x) < PEAK_DISTANCE for p in points):
            continue
        if scaled.difference(crop[y : y + height, x : x + width], image) <= MAX_DIFF:
            points.append(at)
    return sorted(points, key=lambda p: p.x)


def _kind(frame: Frame, left: int) -> str | None:
    region = Region(left + ICON_X[0], ICON_Y[0], ICON_X[1] - ICON_X[0], ICON_Y[1] - ICON_Y[0])
    scores = sorted(
        ((score_at(frame, f"treat_{kind}", region)[0], kind) for kind in TREATS), reverse=True
    )
    (best, kind), (second, _) = scores[0], scores[1]
    return kind if best >= MIN_SCORE and best - second >= TITLE_MARGIN else None


def read_bar(frame: Frame) -> list[TreatCard] | None:
    """The cards of the open treat bar that lie wholly inside it; None when no card
    marker ("Use" banner or "i") is seen (the bar is closed)."""
    _require(frame)
    uses = _peaks(frame, "treat_use", BANNER_SEARCH)
    infos = _peaks(frame, "treat_info", BANNER_SEARCH)
    if not uses and not infos:
        return None
    cards = [(p.x + CARD_FROM_USE, True, p) for p in uses]
    cards += [(p.x + CARD_FROM_INFO, False, p) for p in infos]
    out = []
    for left, usable, mark in sorted(cards):
        if left < BAR.x or left + CARD_WIDTH > BAR.x + BAR.w:
            continue
        expiry = Region(left + EXPIRY_X[0], EXPIRY_Y[0], EXPIRY_X[1] - EXPIRY_X[0], 30)
        tpl = template("treat_use").image
        out.append(
            TreatCard(
                left=left,
                usable=usable,
                kind=_kind(frame, left),
                expires_min=read_expiry(frame, expiry) if usable else None,
                use_point=Point(mark.x + tpl.shape[1] // 2, mark.y + tpl.shape[0] // 2)
                if usable
                else None,
            )
        )
    return out


def read_expiry(frame: Frame, region: Region) -> int | None:
    """Minutes of an expiry such as "21H 52M"; None when any glyph is in doubt."""
    try:
        region.require_inside(Size(frame.shape[1], frame.shape[0]))
    except ValueError as exc:
        raise VisionError(str(exc)) from exc
    glyphs = _candidates(np.ascontiguousarray(region.crop(frame)))
    if not glyphs or any(glyph.edge for glyph in glyphs):
        return None
    return glyph_minutes(glyphs)


def glyph_minutes(glyphs: Sequence[_Glyph], days: bool = False) -> int | None:
    """Minutes of the glyphs of a time such as "21H 52M" (digits as the counters read
    them, the units by their own templates); None when any glyph is in doubt. ``days``:
    "10d 13H" counts too."""
    units = _unit_templates(days)
    names = sorted(units)
    total, number = 0, ""
    seen: list[str] = []
    for glyph in glyphs:
        digit = _classify(glyph, _digits(), DIGIT_SCORE, DIGIT_MARGIN) if glyph.h >= 12 else None
        if digit is not None:
            number += digit
            continue
        stack = np.stack([units[name] for name in names])
        sims = _similarities(_prepare(glyph.patch), stack)
        order = np.argsort(sims)[::-1]
        best, second = float(sims[order[0]]), float(sims[order[1]])
        unit = names[order[0]]
        if best < UNIT_SCORE or best - second < UNIT_MARGIN or not number or unit in seen:
            return None
        if len(number) > 2 or (unit == "m" and int(number) > 59):
            return None
        seen.append(unit)
        total += int(number) * (24 * 60 if unit == DAY else UNITS[unit])
        number = ""
    if number or not seen or total > (MAX_DAYS * 24 * 60 if days else MAX_EXPIRY_MIN):
        return None
    return total
