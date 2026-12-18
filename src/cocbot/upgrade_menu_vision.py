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

Positions are in ``upgrade_menu_layout``; the whitelist of names and the count reader are
in ``upgrade_menu_names``, the small digit readers in ``upgrade_menu_glyphs``.
"""

from dataclasses import dataclass, replace
from functools import cache

import cv2
import numpy as np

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
    BUSY_SPLIT,
    CLOCK_AREA,
    CLOCK_MAX_DIFF,
    CLOCK_MIN_SCORE,
    FREE_AREA,
    GEM_AREA,
    GEM_MIN_PIXELS,
    HEADER_ABOVE,
    HEADER_AREA,
    HEADER_BELOW,
    ICON_MIN_SHARE,
    ICON_PROBE,
    LIST_BOTTOM,
    LIST_TOP,
    MENU_ANCHORS,
    MIN_SPAN,
    NAME_ANCHOR,
    NEW_LABEL_AREA,
    NEW_NAME_ANCHOR,
    PRICE_AREA,
    ROW_HEIGHT,
    SALE_AREA,
    SALE_MIN_PIXELS,
    SEPARATOR_MAX,
    SEPARATOR_SHARE,
    SEPARATOR_X,
    TAB_BACKGROUNDS,
    TEXT_MAX_DIFF,
    TEXT_MIN_SCORE,
    TOWN_HALL_CLOCK,
    TOWN_HALL_CONTENT,
    TOWN_HALL_ICON,
    TOWN_HALL_LEVEL_WORD,
    TOWN_HALL_MIN_HEIGHT,
    TOWN_HALL_NAME_AREA,
    TOWN_HALL_PRICE,
    WHITE_LINE_DEPTH,
    WHITE_LINE_MIN,
    WHITE_LINE_SHARE,
    WHITE_LINE_X,
    Resource,
    RowKind,
)
from cocbot.upgrade_menu_names import KIND_OF, match_name
from cocbot.upgrade_vision import template
from cocbot.vision import TEMPLATES_DIR, match_in_region

FRAME = Size(1200, 750)
# Resources a hero row may show: dark elixir, the Grand Warden elixir.
HERO_RESOURCE = {"grand_warden": Resource.ELIXIR}


@dataclass(frozen=True)
class RowBox:
    """A row's box between two borders. ``partial``: cut by an edge of the list (its
    upper border is hidden under the title bar, or its lower one below the fade)."""

    top: int
    bottom: int
    selected: bool = False
    partial: bool = False
    header: bool = False
    # A header's section: SUGGESTED or OTHER.
    section: str = ""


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
    height, width = tpl.image.shape[:2]
    loc = match.location
    patch = frame[loc.y : loc.y + height, loc.x : loc.x + width]
    return float(cv2.absdiff(patch, tpl.image).mean()) <= max_diff


def menu_anchors(frame: Frame) -> dict[str, bool]:
    """Each anchor of the open menu: found at full brightness or not."""
    frame = _require(frame)
    found = {}
    for name, region in MENU_ANCHORS:
        tpl = template(name)
        match = match_in_region(frame, tpl, region)
        height, width = tpl.image.shape[:2]
        loc = match.location
        patch = frame[loc.y : loc.y + height, loc.x : loc.x + width]
        diff = float(cv2.absdiff(patch, tpl.image).mean())
        found[name] = match.score >= ANCHOR_MIN_SCORE and diff <= ANCHOR_MAX_DIFF
    return found


def builders_tab_active(frame: Frame) -> bool:
    """The builders tab is the lit one: its background is brighter than both other tabs'
    by the factor ACTIVE_TAB_MIN_RATIO (another tab may show the same title, X and
    filter)."""
    builders, *others = (float(r.crop(frame).mean()) for r in TAB_BACKGROUNDS)
    return all(builders >= other * ACTIVE_TAB_MIN_RATIO for other in others)


def is_builder_menu(frame: Frame) -> bool:
    """The menu is open with the builders tab active, and nothing dims or covers it (the
    lit check: every anchor matches at full brightness)."""
    return all(menu_anchors(frame).values()) and builders_tab_active(frame)


def _at(top: int, area: tuple[int, int, int, int]) -> Region:
    x, dy, w, h = area
    return Region(x, top + dy, w, h)


# The section headers (``MenuRow.name_id`` of a header row) and their templates.
SUGGESTED, OTHER = "suggested", "other"
_HEADER_TEMPLATES = {SUGGESTED: "menu/header_suggested_en.png", OTHER: "menu/header_more_en.png"}


def _headers(frame: Frame) -> list[tuple[int, str]]:
    """The upper y and the section of every section header that is fully inside the list."""
    tops = []
    for section, name in _HEADER_TEMPLATES.items():
        tpl = template(name)
        result = cv2.matchTemplate(HEADER_AREA.crop(frame), tpl.image, cv2.TM_CCOEFF_NORMED)
        for y, x in zip(*np.nonzero(result >= TEXT_MIN_SCORE), strict=True):
            loc_y = HEADER_AREA.y + int(y)
            patch = frame[loc_y : loc_y + tpl.image.shape[0], HEADER_AREA.x + int(x) :][
                :, : tpl.image.shape[1]
            ]
            if float(cv2.absdiff(patch, tpl.image).mean()) <= TEXT_MAX_DIFF:
                tops.append((loc_y, section))
    merged: list[tuple[int, str]] = []
    for y, section in sorted(tops):
        if not merged or y - merged[-1][0] > 4:
            merged.append((y, section))
        elif merged[-1][1] != section:
            merged[-1] = (merged[-1][0], "")  # both templates at one place: no section
    return merged


def _white_rows(frame: Frame, top: int, bottom: int) -> list[int]:
    band = frame[top : bottom + 1, WHITE_LINE_X[0] : WHITE_LINE_X[1]]
    share = (band.min(axis=2) >= WHITE_LINE_MIN).mean(axis=1)
    return [top + int(y) for y in np.nonzero(share >= WHITE_LINE_SHARE)[0]]


def _join_busy(spans: list[tuple[int, int]], first_header: int) -> list[tuple[int, int]]:
    """``spans`` with every row of an upgrade in progress whole. The lower half of such a
    row is a dark band (73..78, the border limit is 75): on p1_busy2 the queen's row
    110..143 broke at 130..131 into 110..129 and 132..143. Two spans above the first
    header, neither of them the cut strip at the list's top nor a full busy row itself,
    split by at most BUSY_SPLIT dark rows and together of busy height, are one row."""
    joined: list[tuple[int, int]] = []
    for top, bottom in spans:
        if joined:
            prev_top, prev_bottom = joined[-1]
            if (
                prev_top > LIST_TOP
                and bottom < first_header
                and top - prev_bottom - 1 <= BUSY_SPLIT
                and prev_bottom - prev_top + 1 < BUSY_HEIGHT[0]
                and bottom - top + 1 < BUSY_HEIGHT[0]
                and BUSY_HEIGHT[0] <= bottom - prev_top + 1 <= BUSY_HEIGHT[1]
            ):
                joined[-1] = (prev_top, bottom)
                continue
        joined.append((top, bottom))
    return joined


def segment_rows(frame: Frame) -> list[RowBox]:
    """The boxes of the list from top to bottom: rows, section headers and the cut rows at
    both edges. A span between two dark borders that holds a header (or is the inside of
    one) is no row; a selected row has a white border instead of the dark one."""
    frame = _require(frame)
    band = frame[:, SEPARATOR_X[0] : SEPARATOR_X[1]]
    dark = (band.max(axis=2) < SEPARATOR_MAX).mean(axis=1) >= SEPARATOR_SHARE
    spans: list[tuple[int, int]] = []
    start = LIST_TOP
    for y in range(LIST_TOP, LIST_BOTTOM):
        if dark[y]:
            if y > start:
                spans.append((start, y - 1))
            start = y + 1
    if start < LIST_BOTTOM:
        spans.append((start, LIST_BOTTOM - 1))
    headers = _headers(frame)
    spans = _join_busy(spans, headers[0][0] - HEADER_ABOVE if headers else LIST_TOP)
    boxes = [
        RowBox(y - HEADER_ABOVE, y + HEADER_BELOW, header=True, section=section)
        for y, section in headers
    ]
    for top, bottom in spans:
        # The inside of a header lies within its box; a busy row may end right above it.
        if bottom - top + 1 < ROW_HEIGHT[0] and any(
            y - HEADER_ABOVE - 2 <= top and bottom <= y + HEADER_BELOW + 2 for y, _ in headers
        ):
            continue
        at_top, at_bottom = top == LIST_TOP, bottom == LIST_BOTTOM - 1
        if bottom - top + 1 < MIN_SPAN and not (at_top or at_bottom):
            continue
        white = _white_rows(frame, top, bottom)
        selected = bool(white) and white[0] - top < WHITE_LINE_DEPTH
        if selected:
            # The border lies on the row's upper edge: the content starts below it.
            top = white[0] + 1
            if bottom - white[-1] < WHITE_LINE_DEPTH and white[-1] - top > MIN_SPAN:
                bottom = white[-1]
        boxes.append(RowBox(top, bottom, selected, partial=at_top or at_bottom))
    return sorted(boxes, key=lambda box: box.top)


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


@cache
def _digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


def _price(frame: Frame, region: Region) -> int | None:
    return read_number(np.ascontiguousarray(region.crop(frame)), _digits())


def _idle(row: MenuRow, has_time: bool) -> bool | None:
    """False when the row shows the layout of an idle entry: a price (or FREE) with a
    resource of the game, a time (walls: none), no gem. Else unknown (None): no busy
    or locked row was ever captured, so nothing else counts as proven idle."""
    paid = row.price is not None and row.resource in (
        Resource.COIN,
        Resource.ELIXIR,
        Resource.DARK,
    )
    free = row.resource is Resource.FREE
    timed = not has_time if row.kind is RowKind.WALL else has_time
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


def _read_town_hall(frame: Frame, box: RowBox) -> MenuRow | None:
    top = box.top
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
        top=box.top,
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
    if price is None and _found(frame, "menu/free_en.png", _at(top, FREE_AREA)):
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
