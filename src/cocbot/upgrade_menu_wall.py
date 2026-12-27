"""A wall selected from the builder menu: its banner and its bar (c9). Pure, no input.

Tapping a wall row of the menu opens no dialog: the game selects one wall of that level
and shows its bar left of the still open menu, a little smaller than on the village
(captures/en e07: "Wall (Level 10)" over "Info", "Select Row", "Upgrade More" and,
below, the beige "Upgrade" 250 000 gold (coin), the beige "Upgrade" 250 000 elixir (drop)
and the blue wall-ring "Upgrade" with its count).

* The banner: the letter mask of "Wall (Lev" (``upgrade_vision.find_banner``) in
  MENU_BANNER_BAND; the level is the cream number after "Level", the second word of
  letters ("el" comes before it), with the closing bracket (its last glyph) left out.
  Letters are cream components of letter height in the letters' rows (BANNER_ROWS):
  the map's cream between and after them (live 21.12.: a gold heap behind "el 10)")
  is no letter and bridges no gap. A dark map in front of the "W" is no word: only a
  pale fill there is (``find_banner(outline=False)``). The cream digits are read by
  the counters' digit reader at BANNER_DIGIT_SCALE (0.65 reads the level 10 of e07,
  e09 and e11; 157 of the 158 bars of captures/en/wall since 21.12.).
* The buttons: the bar's hammer (``menu/wall_bar_hammer.png``, cut from c9; 0.93 on the
  elixir button, 0.24 at most elsewhere) gives each beige button; its body must be beige
  around the hammer, the icon right of its price is told by colour (coin yellow, elixir
  purple) and the white price is read by the counters' digit reader (``_price``), eight
  digits by ``read_small_number``.
* The wall-ring button: a blue body right of them while rings are owned (c9, e07); with
  no ring left the bar has none and the beige buttons sit further right (x 350 and 456,
  live 21.12.). Either layout passes; the ring is a target of the ``wall_ring`` kind
  only (``upgrade_menu_ring``), never of ``wall_bar`` (``MENU_HUD_FORBIDDEN["wall_ring"]``).

``wall_button`` gives the centre of the one beige button that pays with the resource at
the expected price, below the banner of the expected level, or None.
"""

from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import _candidates, _digits_of, _evenly_spaced, load_digit_templates
from cocbot.geometry import Frame, Point, Region
from cocbot.upgrade_bar import HAMMER_MAX_DIFF, HAMMER_MIN_SCORE
from cocbot.upgrade_menu_small_number import read_small_number
from cocbot.upgrade_vision import (
    BEIGE,
    BLUE,
    COLOR_TOLERANCE,
    GEM_LIMIT,
    _banner_mask,
    _text_mask,
    color_share,
    find_banner,
    gem_anywhere,
    template,
)
from cocbot.vision import TEMPLATES_DIR

# Where the banner and the lower row of the bar are searched while the menu is open: the
# view left of the panel is narrower, so the bar is centred near x 400 (e07: banner at
# (296, 473), beige buttons centred at x 296 and 403, the ring at 466..550).
MENU_BANNER_BAND = Region(150, 450, 520, 70)
MENU_BAR_ROW = Region(236, 600, 330, 115)
HAMMER = "menu/wall_bar_hammer.png"
# The hammer template's top-left corner lies this far from the button's tap point.
HAMMER_TO_CENTRE = Point(31, 20)
# Around the tap point: at least this share beige, no blue.
BODY = Region(-40, -18, 80, 36)
MIN_BEIGE_SHARE = 0.25
MAX_BLUE_SHARE = 0.02
# The price label and its icon above the hammer, relative to the tap point.
PRICE_LABEL = Region(-43, -43, 70, 22)
ICON_BOX = Region(25, -39, 17, 16)
MIN_ICON_SHARE = 0.2
# The button's body is translucent: bright map behind it reaches 200..219 and touches the
# digits (live 22.12., "250 000" on the gold button unread twice in a row). From 220 up only
# the digits are left. One scale alone still misses some: a price is read when at least one
# reads it and no other reads another number. Of 461 buttons of real wall bars 459 are read,
# none wrongly (410 at 200 and 1.4 alone).
PRICE_WHITE = 220
PRICE_SCALES = (1.4, 1.45, 1.5)
# The blue wall-ring button: a blue body at least this big right of the beige ones.
RING_MIN_AREA = 2000
RING_MIN_SIDE = 60
# The banner's number: after "Wall (Lev" the rest of "Level", a gap, then "NN)".
BANNER_TEXT_H = 32
# The rows of the letters below the banner match's top (the map above them is noise).
BANNER_ROWS = (3, 26)
BANNER_NUMBER_W = 150
# A letter: a cream component at least this tall in BANNER_ROWS (the letters 15..21, the
# map's cream specks next to them 11 at most on captures/en/wall/walls, 21.12.).
LETTER_MIN_H = 14
WORD_GAP = 5
NUMBER_GAP = (8, 20)
BANNER_DIGIT_SCALE = 0.65
MAX_WALL_LEVEL = 20


@dataclass(frozen=True)
class WallButton:
    centre: Point
    beige: bool
    # "gold" (coin), "elixir" (drop) or None.
    resource: str | None
    price: int | None


@dataclass(frozen=True)
class WallBar:
    """What the bar of a wall selected from the menu shows (``level``: the banner's
    current level, None when there is no banner or its number is not read)."""

    banner: bool
    level: int | None
    buttons: tuple[WallButton, ...]
    ring: bool
    gem: bool


@cache
def _digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


def _at(centre: Point, offset: Region) -> Region:
    return Region(centre.x + offset.x, centre.y + offset.y, offset.w, offset.h)


def _number(image: Frame, scale: float, *, banner: bool) -> int | None:
    """The number of white glyphs on black in ``image`` (scaled by ``scale`` first).
    A price label: glyphs touching its border (the button's edge) are no glyphs. The
    banner's number: framed in black first, its last glyph (the bracket) left out."""
    pad = 4 if banner else 0
    padded = cv2.copyMakeBorder(image, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(0, 0, 0))
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    strip = np.ascontiguousarray(
        cv2.resize(padded, None, fx=scale, fy=scale, interpolation=interpolation)
    )
    glyphs = [glyph for glyph in _candidates(strip) if not glyph.edge]
    if banner:
        glyphs = glyphs[:-1]
    if not glyphs:
        return None
    text = _digits_of(glyphs, _digits(), 0.8, 0.05)
    if text is None or not _evenly_spaced(glyphs, text):
        return None
    return int(text)


def _letters(mask: np.ndarray) -> tuple[np.ndarray, list[tuple[int, int, int]]]:
    """The component labels of ``mask`` and its letters (start, end, label), left to
    right: components at least LETTER_MIN_H tall (the map's cream specks are lower)."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        mask.astype(np.uint8), connectivity=8
    )
    letters = [
        (
            int(stats[i, cv2.CC_STAT_LEFT]),
            int(stats[i, cv2.CC_STAT_LEFT] + stats[i, cv2.CC_STAT_WIDTH]),
            i,
        )
        for i in range(1, count)
        if stats[i, cv2.CC_STAT_HEIGHT] >= LETTER_MIN_H
    ]
    return labels, sorted(letters)


def _words(letters: list[tuple[int, int, int]]) -> list[list[tuple[int, int, int]]]:
    """``letters`` grouped into words: letters at most WORD_GAP apart join."""
    words: list[list[tuple[int, int, int]]] = []
    for letter in letters:
        if words and letter[0] - max(end for _, end, _ in words[-1]) <= WORD_GAP:
            words[-1].append(letter)
        else:
            words.append([letter])
    return words


def banner_level(frame: Frame, band: Region = MENU_BANNER_BAND) -> tuple[bool, int | None]:
    """(a wall banner is in ``band``, the level it names or None when not read)."""
    verdict, corner = find_banner(frame, band, outline=False)
    if not verdict.ok or corner is None:
        return False, None
    left = corner.x + _banner_mask().shape[1]
    right = min(left + BANNER_NUMBER_W, frame.shape[1])
    text = frame[corner.y : corner.y + BANNER_TEXT_H, left:right]
    mask = _text_mask(text) > 0
    mask[: BANNER_ROWS[0]] = False
    mask[BANNER_ROWS[1] :] = False
    labels, letters = _letters(mask)
    words = _words(letters)
    if len(words) < 2:
        return True, None
    gap = words[1][0][0] - max(end for _, end, _ in words[0])
    if not NUMBER_GAP[0] <= gap <= NUMBER_GAP[1]:
        return True, None
    start, end = words[1][0][0], max(end for _, end, _ in words[1])
    number = np.isin(labels, [label for _, _, label in words[1]]).astype(np.uint8)
    near = cv2.dilate(number, np.ones((3, 3), np.uint8)) > 0
    # The cream letters keep their green channel (their soft edge), the map goes.
    kept = np.where(near, text[:, :, 1], 0).astype(np.uint8)[:, start:end]
    level = _number(np.dstack([kept, kept, kept]), BANNER_DIGIT_SCALE, banner=True)
    return True, level if level is not None and 1 <= level <= MAX_WALL_LEVEL else None


def _hammers(frame: Frame) -> list[Point]:
    """Top-left corners of the bar's hammers in MENU_BAR_ROW, left to right."""
    tpl = template(HAMMER)
    crop = MENU_BAR_ROW.crop(frame)
    # As far between the pixels as the best one: the other one scores less, and was missed.
    image = scaled.fitted(crop, tpl.image, text=False)
    result = np.nan_to_num(cv2.matchTemplate(crop, image, cv2.TM_CCOEFF_NORMED))
    height, width = tpl.image.shape[:2]
    found: list[Point] = []
    for y, x in sorted(
        zip(*np.nonzero(result >= HAMMER_MIN_SCORE), strict=True), key=lambda p: -result[p]
    ):
        point = Point(MENU_BAR_ROW.x + int(x), MENU_BAR_ROW.y + int(y))
        if any(abs(point.x - p.x) < width and abs(point.y - p.y) < height for p in found):
            continue
        patch = frame[point.y : point.y + height, point.x : point.x + width]
        if scaled.difference(patch, image) <= HAMMER_MAX_DIFF:
            found.append(point)
    return sorted(found, key=lambda p: p.x)


def _shares(frame: Frame, region: Region) -> tuple[float, float]:
    """(coin yellow share, elixir purple share) of ``region``."""
    pixels = region.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    coin = (red >= 200) & (green >= 150) & (red - blue >= 100)
    drop = (red >= 100) & (blue >= 140) & (green <= 110)
    return float(coin.mean()), float(drop.mean())


def _price(label: Frame) -> int | None:
    """The white price on a button's ``label``; None when it is not read or the scales
    disagree."""
    lowest = label.min(axis=2)
    white = np.where(lowest >= PRICE_WHITE, 255, 0).astype(np.uint8)
    # The label's own soft white (digits and their edge), on black.
    soft = np.where(cv2.dilate(white, np.ones((3, 3), np.uint8)) > 0, lowest, 0)
    image = np.dstack([soft.astype(np.uint8)] * 3)
    read = {_number(image, scale, banner=False) for scale in PRICE_SCALES} - {None}
    return read.pop() if len(read) == 1 else None


def _button(frame: Frame, centre: Point) -> WallButton:
    body = _at(centre, BODY)
    beige = (
        color_share(frame, body, BEIGE, COLOR_TOLERANCE) >= MIN_BEIGE_SHARE
        and color_share(frame, body, BLUE, COLOR_TOLERANCE) < MAX_BLUE_SHARE
    )
    coin, drop = _shares(frame, _at(centre, ICON_BOX))
    resource = None
    if (coin >= MIN_ICON_SHARE) != (drop >= MIN_ICON_SHARE):
        resource = "gold" if coin >= MIN_ICON_SHARE else "elixir"
    label = _at(centre, PRICE_LABEL).crop(frame)
    price = _price(label)
    if price is None:  # eight digits are written smaller (town hall 19: "10 000 000")
        price = read_small_number(label)
    return WallButton(centre, beige, resource, price)


def _ring(frame: Frame, right_of: int) -> bool:
    crop = MENU_BAR_ROW.crop(frame).astype(np.int16)
    near = np.abs(crop - np.array(BLUE, np.int16)).max(axis=2) <= COLOR_TOLERANCE + 5
    count, _, stats, _ = cv2.connectedComponentsWithStats(near.astype(np.uint8), connectivity=8)
    for label in range(1, count):
        x, _, w, h, area = (int(v) for v in stats[label])
        if area >= RING_MIN_AREA and min(w, h) >= RING_MIN_SIDE and MENU_BAR_ROW.x + x > right_of:
            return True
    return False


def read_wall_bar(frame: Frame) -> WallBar:
    banner, level = banner_level(frame)
    buttons = tuple(
        _button(frame, Point(c.x + HAMMER_TO_CENTRE.x, c.y + HAMMER_TO_CENTRE.y))
        for c in _hammers(frame)
    )
    right = max((b.centre.x for b in buttons), default=MENU_BAR_ROW.x)
    gem = max(gem_anywhere(frame, MENU_BAR_ROW), gem_anywhere(frame, MENU_BANNER_BAND))
    return WallBar(banner, level, buttons, _ring(frame, right), gem >= GEM_LIMIT)


def bar_problem(bar: WallBar, *, level: int, resource: str, price: int) -> str:
    """Why ``bar`` is not the bar of a wall at ``level`` with one beige ``resource``
    button at ``price`` ("" when it is)."""
    if not bar.banner:
        return "no_banner"
    if bar.level != level:
        return f"banner_level {bar.level} not {level}"
    if bar.gem:
        return "gem"
    beige = [button for button in bar.buttons if button.beige]
    if len(beige) != 2 or len(bar.buttons) != 2:
        return f"{len(beige)} beige buttons of {len(bar.buttons)}"
    paying = [button for button in beige if button.resource == resource]
    if len(paying) != 1 or {b.resource for b in beige} != {"gold", "elixir"}:
        return f"no single {resource} button"
    if paying[0].price != price:
        return f"price {paying[0].price} not {price}"
    return ""


def wall_button(frame: Frame, *, level: int, resource: str, price: int) -> Point | None:
    """The tap point of the beige button paying ``price`` in ``resource`` on the bar of a
    wall at ``level``; None unless every check of ``bar_problem`` passes."""
    bar = read_wall_bar(frame)
    if bar_problem(bar, level=level, resource=resource, price=price):
        return None
    return next(b.centre for b in bar.buttons if b.resource == resource)
