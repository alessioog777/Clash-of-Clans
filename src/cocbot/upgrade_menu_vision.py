"""Reading the builder menu ("Buildings & Heroes") from one frame. Pure: no input, no state.

The menu is opened from the builder face above "4/5" in the village; the game runs in
English. This module only reads what a frame shows: whether the menu is open and lit,
where its rows are, and what each row says (name, count, target level, price, resource
and a few flags). It never guesses: a name that is not in the whitelist is reported as
``RowKind.UNKNOWN``, a number that is not clearly read is ``None``, and a flag that
cannot be proven is ``None``.

The list (e01): the rows of upgrades in progress at the top (low rows: "Archer Queen
2d 22h", a green progress fill, no price; read as busy, never as idle, whatever their
name), the header "Suggested upgrades", rows, blue "New" rows ("i New", a price or
"FREE"), the header "Other upgrades", rows, and the town hall row at the end.

Positions are in ``upgrade_menu_layout``, the row boxes in ``upgrade_menu_rows``; the
whitelist of names and the count reader are in ``upgrade_menu_names``, the small digit
readers in ``upgrade_menu_glyphs``.
"""

from dataclasses import dataclass, replace
from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import load_digit_templates, read_number
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Region, Size
from cocbot.glyphs import read_fraction
from cocbot.upgrade_menu_glyphs import read_badge, read_town_hall_level
from cocbot.upgrade_menu_layout import (
    ACTIVE_TAB_MIN_RATIO,
    ANCHOR_MAX_DIFF,
    ANCHOR_MIN_SCORE,
    BLUE_BODY,
    BLUE_MIN_SHARE,
    BUILDERS_TAB,
    BUILDERS_TAB_SCALE,
    BUSY_HEIGHT,
    BUSY_NAME_ANCHOR,
    CLOCK_AREA,
    CLOCK_MAX_DIFF,
    CLOCK_MIN_SCORE,
    FREE_AREA,
    FREE_MIN_SCORE,
    GEM_AREA,
    GEM_MIN_PIXELS,
    ICON_MIN_SHARE,
    ICON_PROBE,
    LIST_TOP,
    MENU_ANCHORS,
    NAME_ANCHOR,
    NEW_LABEL_AREA,
    NEW_NAME_ANCHOR,
    PRICE_AREA,
    ROW_HEIGHT,
    SALE_AREA,
    SALE_MIN_PIXELS,
    SCALED_TAB_DOWN,
    SEPARATOR_MAX,
    SHEEN_SHARE,
    SHEEN_X,
    TAB_BACKGROUNDS,
    TEXT_MAX_DIFF,
    TEXT_MIN_SCORE,
    TOWN_HALL_CLOCK,
    TOWN_HALL_CONTENT,
    TOWN_HALL_EDGE,
    TOWN_HALL_ICON,
    TOWN_HALL_LEVEL_WORD,
    TOWN_HALL_MIN_HEIGHT,
    TOWN_HALL_NAME_AREA,
    TOWN_HALL_PRICE,
    Resource,
    RowKind,
)
from cocbot.upgrade_menu_names import KIND_OF, match_name

# OTHER and SUGGESTED (the header sections) are read from here by the listing and tests.
from cocbot.upgrade_menu_rows import OTHER as OTHER
from cocbot.upgrade_menu_rows import SUGGESTED as SUGGESTED
from cocbot.upgrade_menu_rows import RowBox, row_boxes
from cocbot.upgrade_vision import template
from cocbot.vision import TEMPLATES_DIR, difference, match_in_region

FRAME = Size(1200, 750)
# Resources a hero row may show: dark elixir, the Grand Warden elixir.
HERO_RESOURCE = {"grand_warden": Resource.ELIXIR}


@dataclass(frozen=True)
class MenuRow:
    top: int
    bottom: int
    kind: RowKind
    name_id: str | None = None
    name_score: float = 0.0
    count: int | None = None
    badge: int | None = None
    price: int | None = None
    resource: Resource = Resource.UNKNOWN
    sale: bool = False
    # False only when the idle layout is proven (price, icon, and a time unless a wall).
    busy: bool | None = None
    locked: bool | None = None
    has_gem: bool = False
    selected: bool = False
    partial: bool = False
    th_level: int | None = None
    reason: str = ""
    # A row of an upgrade in progress (the low rows at the top): busy, never tapped.
    in_progress: bool = False

    def signature(self) -> tuple[object, ...]:
        """What identifies a row across pages (``upgrade_menu_listing``)."""
        return (
            self.kind,
            self.name_id,
            self.count,
            self.badge,
            self.price,
            self.resource,
            self.in_progress,
        )


@dataclass(frozen=True)
class MenuPage:
    rows: tuple[MenuRow, ...]
    builders: tuple[int, int] | None


def _require(frame: object) -> Frame:
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.shape != (FRAME.height, FRAME.width, 3)
    ):
        raise VisionError(f"a menu frame must be a uint8 BGR image of {FRAME}")
    return frame


def _found(
    frame: Frame,
    name: str,
    region: Region,
    min_score: float = TEXT_MIN_SCORE,
    max_diff: float = TEXT_MAX_DIFF,
) -> bool:
    tpl = template(name)
    match = match_in_region(frame, tpl, region)
    if match.score < min_score:
        return False
    return difference(frame, tpl, match) <= max_diff


def menu_anchors(frame: Frame) -> dict[str, bool]:
    """Each anchor of the open menu: found at full brightness or not."""
    frame = _require(frame)
    found = {}
    for name, region in MENU_ANCHORS:
        tpl = template(name)
        match = match_in_region(frame, tpl, region)
        diff = difference(frame, tpl, match, lit=True)
        found[name] = match.score >= ANCHOR_MIN_SCORE and diff <= ANCHOR_MAX_DIFF
    return found


def tab_lights(frame: Frame) -> list[float]:
    """How bright the background of each bottom tab is (``TAB_BACKGROUNDS``)."""
    down = SCALED_TAB_DOWN if scaled.active() else 0
    strips = (Region(r.x, r.y + down, r.w, r.h) for r in TAB_BACKGROUNDS)
    return [float(strip.crop(frame).mean()) for strip in strips]


def builders_tab_active(frame: Frame) -> bool:
    """The builders tab is the lit one: its background is brighter than both other tabs'
    by the factor ACTIVE_TAB_MIN_RATIO (another tab may show the same title, X and
    filter)."""
    builders, *others = tab_lights(frame)
    return all(builders >= other * ACTIVE_TAB_MIN_RATIO for other in others)


def is_builder_menu(frame: Frame) -> bool:
    """The menu is open with the builders tab active, and nothing dims or covers it (the
    lit check: every anchor matches at full brightness)."""
    return all(menu_anchors(frame).values()) and builders_tab_active(frame)


def _at(top: int, area: tuple[int, int, int, int]) -> Region:
    x, dy, w, h = area
    return Region(x, top + dy, w, h)


def segment_rows(frame: Frame) -> list[RowBox]:
    """The boxes of the list from top to bottom (``upgrade_menu_rows``)."""
    return row_boxes(_require(frame))


def _clock(frame: Frame, region: Region) -> bool:
    """The clock of a row's time. The list scrolls by fractions of a pixel: a clock scores
    0.73..1.0 (difference up to 25), the walls' empty corner 0.36 at most (75 and more)."""
    return _found(frame, "menu/clock.png", region, CLOCK_MIN_SCORE, CLOCK_MAX_DIFF)


def _green_pixels(frame: Frame, region: Region) -> int:
    pixels = region.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    return int(((green >= 150) & (green >= red + 60) & (green >= blue + 40)).sum())


def _blue_share(frame: Frame, region: Region) -> float:
    pixels = region.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    return float(((blue >= 150) & (blue >= red + 100) & (blue >= green + 30)).mean())


def resource_at(frame: Frame, probe: Region) -> Resource:
    """The resource icon under ``probe`` (the inside of the icon), by its colour: every
    pixel of the probe must fit one colour rule, else UNKNOWN."""
    pixels = probe.crop(frame).astype(np.int16).reshape(-1, 3)
    blue, green, red = pixels[:, 0], pixels[:, 1], pixels[:, 2]
    rules = {
        Resource.COIN: (red >= 200) & (green >= 140) & (blue <= 90),
        Resource.ELIXIR: (red >= 120) & (blue >= 100) & (green <= 80),
        Resource.DARK: (np.maximum(red, blue) <= 110) & (green <= np.minimum(red, blue) + 5),
        Resource.GEM: (green >= 150) & (green >= red + 60) & (green >= blue + 40),
    }
    hits = [name for name, rule in rules.items() if float(rule.mean()) >= ICON_MIN_SHARE]
    return hits[0] if len(hits) == 1 else Resource.UNKNOWN


# A red price (``_red_to_white``): red over green from the body to the letter's core.
RED_LEAD, RED_MIN = (60, 115), 140


@cache
def _digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


def _price(frame: Frame, region: Region) -> int | None:
    """The price in ``region``: white, or red while the storage does not hold it."""
    strip = np.ascontiguousarray(region.crop(frame))
    price = read_number(strip, _digits())
    return price if price is not None else read_number(_red_to_white(strip), _digits())


def _red_to_white(strip: Frame) -> Frame:
    """The red letters of ``strip`` in white on black, everything else black: their red leads
    the green by 125 (25.12.), that of the row's brown body by about 35. A row whose price is
    too high is idle all the same; unread, a hero counted as busy and held back the others,
    and the list was not read again when the storage had filled."""
    pixels = strip.astype(np.float32)
    lead = pixels[:, :, 2] - pixels[:, :, 1]
    soft = np.clip((lead - RED_LEAD[0]) / (RED_LEAD[1] - RED_LEAD[0]), 0, 1)
    soft = np.where(pixels[:, :, 2] >= RED_MIN, soft * 255, 0).astype(np.uint8)
    return np.dstack([soft, soft, soft])


@cache
def _free_word() -> np.ndarray:
    return template("menu/free_en.png").image.min(axis=2)


def _free(frame: Frame, region: Region) -> bool:
    """ "FREE" in ``region``, matched on the darkest channel (``FREE_MIN_SCORE``)."""
    crop = region.crop(frame).min(axis=2)
    tpl = _free_word()
    if int(crop.max()) == int(crop.min()):
        return False
    result = cv2.matchTemplate(crop, scaled.fitted(crop, tpl), cv2.TM_CCOEFF_NORMED)
    best = float(np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0).max())
    return best >= FREE_MIN_SCORE


def _idle(row: MenuRow, has_time: bool) -> bool | None:
    """False when the row shows the layout of an idle entry: a price (or FREE) with a
    resource of the game, a time (walls: none; a FREE "New" row: either, the Crafting
    Station of 18. and 21.12. is built at once and shows none), no gem. Else unknown
    (None): no busy or locked row was ever captured, so nothing else counts as idle."""
    paid = row.price is not None and row.resource in (
        Resource.COIN,
        Resource.ELIXIR,
        Resource.DARK,
    )
    free = row.resource is Resource.FREE and row.kind is RowKind.NEW
    timed = not has_time if row.kind is RowKind.WALL else has_time or free
    if (paid or free) and timed and not row.has_gem:
        return False
    return None


def _check(row: MenuRow, has_time: bool, new_label: bool, blue: bool) -> str:
    """Why the row's parts contradict each other ("" when they do not)."""
    if new_label != blue:
        return "New label and blue body disagree"
    if row.kind is RowKind.HERO:
        wanted = HERO_RESOURCE.get(row.name_id or "", Resource.DARK)
        if row.resource is not wanted:
            return f"hero paid with {row.resource}"
    if row.kind is RowKind.WALL and has_time:
        return "wall with a time"
    if row.kind is not RowKind.NEW and row.resource is Resource.FREE:
        return "FREE on a row that is not new"
    return ""


def _town_hall_top(frame: Frame, box: RowBox) -> int:
    """The first row of the town hall's content: below its own border when the box
    starts above it (see TOWN_HALL_EDGE)."""
    top = box.top
    if top == LIST_TOP:
        return top
    band = frame[box.top : box.top + TOWN_HALL_EDGE, SHEEN_X[0] : SHEEN_X[1]].max(axis=2)
    for y in range(len(band)):
        if float((band[y] < SEPARATOR_MAX).mean()) >= SHEEN_SHARE:
            top = box.top + y + 1
    return top


def _read_town_hall(frame: Frame, box: RowBox) -> MenuRow | None:
    top = _town_hall_top(frame, box)
    if box.bottom < top + TOWN_HALL_CONTENT - 1:
        return None
    if not _found(frame, "menu/town_hall_name_en.png", _at(top, TOWN_HALL_NAME_AREA)):
        return None
    has_time = _clock(frame, _at(top, TOWN_HALL_CLOCK))
    price = _price(frame, _at(top, TOWN_HALL_PRICE))
    resource = resource_at(frame, _at(top, TOWN_HALL_ICON))
    has_gem = _green_pixels(frame, _at(top, GEM_AREA)) >= GEM_MIN_PIXELS
    level = None
    if _found(frame, "menu/level_en.png", _at(top, TOWN_HALL_LEVEL_WORD)):
        level = read_town_hall_level(frame, top)
    row = MenuRow(
        top=top,
        bottom=box.bottom,
        kind=RowKind.TOWN_HALL,
        name_id="town_hall",
        name_score=1.0,
        count=1,
        price=price,
        resource=resource,
        sale=_green_pixels(frame, _at(top, SALE_AREA)) >= SALE_MIN_PIXELS,
        has_gem=has_gem,
        selected=box.selected,
        th_level=level,
    )
    idle = _idle(row, has_time)
    reason = "" if level is not None else "town hall level not read"
    return replace(row, busy=idle, locked=idle, reason=reason)


def _read_busy(frame: Frame, box: RowBox) -> MenuRow:
    """A row of an upgrade in progress: busy whatever its name says (an unknown name is
    an unknown busy row, which may be a hero's)."""
    match = match_name(frame, box.top, BUSY_NAME_ANCHOR, busy=True)
    kind = RowKind.UNKNOWN if match.name_id is None else KIND_OF[match.name_id]
    return MenuRow(
        top=box.top,
        bottom=box.bottom,
        kind=kind,
        name_id=match.name_id,
        name_score=round(match.score, 3),
        count=match.count,
        busy=True,
        has_gem=_green_pixels(frame, _at(box.top, GEM_AREA)) >= GEM_MIN_PIXELS,
        selected=box.selected,
        reason=match.reason,
        in_progress=True,
    )


def read_row(frame: Frame, box: RowBox) -> MenuRow:
    """Everything one row says. A cut row or a header is reported as such and not read."""
    frame = _require(frame)
    if box.header:
        return MenuRow(box.top, box.bottom, RowKind.HEADER, name_id=box.section or None)
    height = box.bottom - box.top + 1
    if not box.partial and BUSY_HEIGHT[0] <= height <= BUSY_HEIGHT[1]:
        return _read_busy(frame, box)
    if height >= TOWN_HALL_MIN_HEIGHT or (box.partial and box.top > LIST_TOP):
        town_hall = _read_town_hall(frame, box)
        if town_hall is not None:
            return town_hall
    if box.partial or not ROW_HEIGHT[0] <= height <= ROW_HEIGHT[1]:
        return MenuRow(box.top, box.bottom, RowKind.UNKNOWN, partial=True, reason="cut")
    top = box.top
    new_label = _found(frame, "menu/new_label_en.png", _at(top, NEW_LABEL_AREA))
    blue = _blue_share(frame, _at(top, BLUE_BODY)) >= BLUE_MIN_SHARE
    match = match_name(frame, top, NEW_NAME_ANCHOR if new_label else NAME_ANCHOR)
    has_time = _clock(frame, _at(top, CLOCK_AREA))
    price = _price(frame, _at(top, PRICE_AREA))
    resource = resource_at(frame, _at(top, ICON_PROBE))
    if price is None and _free(frame, _at(top, FREE_AREA)):
        resource = Resource.FREE
    if match.name_id is None:
        kind = RowKind.UNKNOWN
    else:
        kind = RowKind.NEW if new_label else KIND_OF[match.name_id]
    row = MenuRow(
        top=box.top,
        bottom=box.bottom,
        kind=kind,
        name_id=match.name_id,
        name_score=round(match.score, 3),
        count=match.count,
        badge=None if new_label else read_badge(frame, top),
        price=price,
        resource=resource,
        sale=_green_pixels(frame, _at(top, SALE_AREA)) >= SALE_MIN_PIXELS,
        has_gem=_green_pixels(frame, _at(top, GEM_AREA)) >= GEM_MIN_PIXELS
        or resource is Resource.GEM,
        selected=box.selected,
        reason=match.reason,
    )
    reason = _check(row, has_time, new_label, blue) if kind is not RowKind.UNKNOWN else ""
    if reason:
        return replace(row, kind=RowKind.UNKNOWN, reason=reason)
    idle = _idle(row, has_time)
    return replace(row, busy=idle, locked=idle)


def read_builders_tab(frame: Frame) -> tuple[int, int] | None:
    """ "F/T" on the builders tab of the open menu; None when unsure."""
    return read_fraction(_require(frame), BUILDERS_TAB, scale=BUILDERS_TAB_SCALE)


def read_page(frame: Frame) -> MenuPage | None:
    """Every row of the open menu, top to bottom; None when the menu is not open and lit."""
    if not is_builder_menu(frame):
        return None
    rows = tuple(read_row(frame, box) for box in segment_rows(frame))
    return MenuPage(rows, read_builders_tab(frame))
