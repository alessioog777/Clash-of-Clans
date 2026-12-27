"""What the panel of the night village and its upgrade window say. Pure: no input.

The rows are those of the builder menu at home (``upgrade_menu_rows``), with other names,
no dark elixir and a price that is red when it cannot be paid. Unsure is always None: a row
with a field that was not read is never bought.
"""

from dataclasses import dataclass, replace
from enum import StrEnum

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import _candidates, _digit_sized, _digits_of, read_number
from cocbot.geometry import Frame, Point, Region
from cocbot.night_layout import FRAME, X_DIALOG
from cocbot.night_names import BUILDER_HALL, dialog_name, row_name
from cocbot.night_vision import around, digits, found, require, template
from cocbot.upgrade_menu_glyphs import read_badge, read_town_hall_level
from cocbot.upgrade_menu_layout import (
    BLUE_BODY,
    BLUE_MIN_SHARE,
    BUSY_HEIGHT,
    CLOCK_AREA,
    GEM_AREA,
    GEM_MIN_PIXELS,
    ICON_PROBE,
    NAME_ANCHOR,
    PRICE_AREA,
    ROW_HEIGHT,
    SHEEN_SHARE,
    SHEEN_X,
)
from cocbot.upgrade_menu_rows import RowBox, _dark_share, row_boxes
from cocbot.upgrade_menu_vision import _at, _blue_share, _clock, _green_pixels
from cocbot.upgrade_vision import template as menu_template
from cocbot.vision import difference, match_in_region

TITLE = Region(893, 7, 218, 40)
CLOSE_X = Region(1150, 3, 50, 48)
TITLE_SCORE, TITLE_DIFF = 0.9, 15.0
# The colour of the price of a row that cannot be paid.
RED = (120, 120, 255)
# The row of the builder hall is taller; its lines stand this much lower, its name further
# right.
HALL_HEIGHT = (78, 95)
HALL_DOWN = 14
HALL_ANCHOR = 907
# The dark rows between the box of a section header and the row below it: 1 (all pictures).
HEADER_GAP = 3
MAX_PRICE = 20_000_000
# White or red pixels of a price: 265 and more ("1 000"), of a locked row none.
PRICE_MIN_PIXELS = 130

BUTTON = Region(498, 578, 216, 78)
BUTTON_POINT = Point(604, 610)
ICON_AREA = Region(530, 592, 172, 34)
ICON_MIN_PIXELS = 150
PRICE_Y, PRICE_H, PRICE_W = 597, 26, 150
PRICE_LEFT = 503
PRICE_SCALES = (0.75, 0.8)
LEVEL_SCALES = (0.56, 0.6)


class Paid(StrEnum):
    GOLD = "gold"
    ELIXIR = "elixir"
    GEM = "gem"


@dataclass(frozen=True)
class NightRow:
    top: int
    name: str | None
    # A blue "New" row: a building that must be placed. Never tapped.
    new: bool = False
    count: int | None = None
    # The level the row upgrades TO.
    level: int | None = None
    price: int | None = None
    # The price is white (True) or red (False).
    affordable: bool | None = None
    resource: Paid | None = None
    busy: bool = False
    locked: bool = False
    tap: Point = Point(925, 0)
    reason: str = ""

    @property
    def key(self) -> tuple[object, ...]:
        """What tells the row from the others, wherever the list stands."""
        return (self.name, self.new, self.level, self.price, self.resource, self.busy)


@dataclass(frozen=True)
class NightDialog:
    name: str
    level: int
    price: int
    resource: Paid
    button: Point
    close: Point
    # The green button: no gem may be on it.
    area: Region = BUTTON


def night_panel(frame: Frame) -> str | None:
    """ "builders", "lab" or None: which list the open, lit panel shows."""
    require(frame)
    if found(frame, "tab_lab", Region(1076, 664, 52, 50), 0.85, 25) is None:
        return None
    if found(frame, "title_lab", TITLE, TITLE_SCORE, TITLE_DIFF) is not None:
        return "lab"
    title = menu_template("menu/title_en.png")
    match = match_in_region(frame, title, TITLE)
    lit = difference(frame, title, match) <= TITLE_DIFF
    return "builders" if match.score >= TITLE_SCORE and lit else None


def paid_with(pixels: np.ndarray) -> Paid | None:
    """The resource of an icon by the median colour of its inside."""
    blue, green, red = np.median(pixels.reshape(-1, 3), axis=0)
    if blue >= 200 and green <= 100 and 90 <= red <= 200:
        return Paid.ELIXIR
    if scaled.wide() and green >= red + 10:
        # The gem is lighter there, (112, 233, 203): nearly the gold of the next line. A coin
        # is at (14..35, 202..210, 245..255).
        return Paid.GEM if green >= 150 else None
    if red >= 200 and green >= 140 and blue <= 130:
        return Paid.GOLD
    if green >= 150 and green >= red + 30 and green >= blue + 30:
        return Paid.GEM
    return None


def _odd_row(frame: Frame, box: RowBox, reason: str) -> NightRow:
    """A row that is not read. A blue one is "New" all the same."""
    body = _at(box.bottom + 1 - ROW_HEIGHT[0], BLUE_BODY)
    new = body.y >= box.top and _blue_share(frame, body) >= BLUE_MIN_SHARE
    return NightRow(box.top, None, new=new, reason=reason)


def _price_stands(strip: Frame) -> bool:
    """Whether ``strip`` of a scaled picture shows a price, read or not. A row without one is
    taken for locked, and what a locked row would cost is spent on others."""
    if not scaled.active():
        return False
    pixels = strip.astype(np.int16)
    white = pixels.min(axis=2) >= 200
    red = (pixels[:, :, 2] >= 140) & (pixels[:, :, 2] - pixels[:, :, 1] >= 60)
    return int((white | red).sum()) >= PRICE_MIN_PIXELS


def read_row(frame: Frame, box: RowBox) -> NightRow | None:
    """One row; None for a header or a row that is cut by the edge of the list."""
    height = box.bottom - box.top + 1
    if box.header or box.partial or height < BUSY_HEIGHT[0]:
        return None
    if BUSY_HEIGHT[0] <= height <= BUSY_HEIGHT[1]:
        return NightRow(box.top, None, busy=True, reason="in progress")
    hall = HALL_HEIGHT[0] <= height <= HALL_HEIGHT[1]
    if not hall and not ROW_HEIGHT[0] <= height <= ROW_HEIGHT[1]:
        return _odd_row(frame, box, f"a row of height {height}")
    top = box.top + (HALL_DOWN if hall else 0)
    name = row_name(frame, top, HALL_ANCHOR if hall else NAME_ANCHOR)
    if (name.name == BUILDER_HALL) != hall:
        return _odd_row(frame, box, f"{name.name}: not its row")
    new = _blue_share(frame, _at(top, BLUE_BODY)) >= BLUE_MIN_SHARE
    strip = np.ascontiguousarray(_at(top, PRICE_AREA).crop(frame))
    price, affordable = read_number(strip, digits()), True
    if price is None:
        price, affordable = read_number(strip, digits(), tint=RED), False
    resource = paid_with(_at(top, ICON_PROBE).crop(frame))
    if _green_pixels(frame, _at(top, GEM_AREA)) >= GEM_MIN_PIXELS:
        resource = Paid.GEM
    if new:
        level = None
    else:
        level = read_town_hall_level(frame, box.top) if hall else read_badge(frame, top)
    if price is not None and not 0 < price <= MAX_PRICE:
        price = None
    timed = _clock(frame, _at(top, CLOCK_AREA))
    return NightRow(
        top=box.top,
        name=name.name,
        new=new,
        count=name.count,
        level=level,
        price=price,
        affordable=affordable if price is not None else None,
        resource=resource if price is not None else None,
        # Neither a price nor a time: the padlock of a troop the laboratory cannot do yet.
        locked=price is None and not timed and not _price_stands(strip),
        tap=Point(925, (box.top + box.bottom) // 2),
        reason=name.reason,
    )


def _below_headers(frame: Frame, boxes: list[RowBox]) -> list[RowBox]:
    """``boxes`` with a row that was read together with the header above it on its own again.
    With one job running the glow of the first row's icon lights the left end of the border
    between them (23.12.2026, "Army Camp"). Cut only where the rest of that border is dark
    and exactly a row is left."""
    dark = _dark_share(frame, SHEEN_X) >= SHEEN_SHARE
    ends = [box.bottom for box in boxes if box.header]
    out = []
    for box in boxes:
        for end in ends:
            if box.header or box.partial or not box.top <= end < box.bottom:
                continue
            border = [y for y in range(end + 1, end + 1 + HEADER_GAP) if dark[y]]
            if border and ROW_HEIGHT[0] <= box.bottom - border[-1] <= ROW_HEIGHT[1]:
                box = replace(box, top=border[-1] + 1)
                break
        out.append(box)
    return out


def read_night_page(frame: Frame) -> list[NightRow]:
    """The whole rows of the open panel, top to bottom."""
    boxes = _below_headers(frame, row_boxes(require(frame)))
    rows = (read_row(frame, box) for box in boxes)
    return [row for row in rows if row is not None]


# --- "Upgrade to level N?" ----------------------------------------------------------------
def title_level(
    frame: Frame, start: int, y: int, scales: tuple[float, ...] = LEVEL_SCALES
) -> int | None:
    """The number between "Upgrade to level" and the question mark."""
    crop = np.ascontiguousarray(frame[y : y + 36, start : start + 66])
    seen = set()
    for scale in scales:
        small = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        glyphs = _candidates(small)
        # The hook of the question mark ends the number: too low for a digit.
        end = next((i for i, glyph in enumerate(glyphs) if not _digit_sized(glyph)), None)
        text = _digits_of(glyphs[:end], digits(), 0.8, 0.05) if end else None
        seen.add(int(text) if text and len(text) <= 2 else None)
    return seen.pop() if len(seen) == 1 else None


def _button_icon(frame: Frame) -> tuple[Paid, int] | None:
    """(the resource, the left end) of the one icon on the green button."""
    pixels = ICON_AREA.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    masks = {
        Paid.ELIXIR: (blue >= 150) & (green <= 110) & (red >= 60),
        Paid.GOLD: (red >= 225) & (green >= 150) & (blue <= 110),
    }
    hits = []
    for name, icon in masks.items():
        if int(icon.sum()) >= ICON_MIN_PIXELS:
            columns = np.nonzero(icon.sum(axis=0) >= 3)[0]
            hits.append((name, ICON_AREA.x + int(columns[0])))
    return hits[0] if len(hits) == 1 else None


def _dialog_price(frame: Frame, icon_left: int) -> int | None:
    right = icon_left - 3
    left = max(right - PRICE_W, PRICE_LEFT)
    crop = np.ascontiguousarray(frame[PRICE_Y : PRICE_Y + PRICE_H, left:right])
    seen = {
        read_number(
            cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), digits()
        )
        for scale in PRICE_SCALES
    }
    return seen.pop() if len(seen) == 1 else None


def read_night_dialog(frame: Frame) -> tuple[NightDialog | None, str]:
    """(the upgrade window, "") or (None, which part of it was not read for certain)."""
    require(frame)
    title = template("dialog_title")
    match = match_in_region(frame, title, Region(340, 78, 470, 48))
    close = found(frame, "dialog_x", around(X_DIALOG, 33))
    if match.score < 0.9 or close is None:
        return None, "the window is not shown"
    name = dialog_name(frame)
    if name is None:
        return None, "the name was not read"
    end = match.location.x + scaled.right(match.image, title.image)
    level = title_level(frame, min(end - 5, FRAME.width - 66), match.location.y - 2)
    if level is None:
        return None, "the level was not read"
    icon = _button_icon(frame)
    if icon is None:
        return None, "the icon of the price was not recognised"
    price = _dialog_price(frame, icon[1])
    if price is None:
        return None, "the price was not read"
    return NightDialog(name, level, price, icon[0], BUTTON_POINT, close), ""
