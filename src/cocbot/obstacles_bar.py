"""The bar of a selected obstacle: "Bush" over a beige "Remove" button. Pure, no input.

Seventeen real bars (21.-23.12.2026: Bush 250, Mushroom 100, Trunk 1000, Tree 2000 for a
fir, 7500 and 10 000 for a round tree, Gem Box 1000, all elixir; 2026 Clashmas Tree 25 000
gold) have one geometry whatever the zoom: the title centred
over the bar, the beige "Remove" with its white price and the icon of its resource, and
right of it the blue "Move" (it spends a Shovel of Obstacles and is never tapped).
Everything is measured from the label "Remove", never from fixed places: without a Shovel
the bar has one button and sits further right.

``bar_shown`` answers another question: is anything at all selected? A building's bar is
known by its hammer or a blue button (``upgrade_vision.selection``); an obstacle's bar
without "Move" has neither, so the pale body of a button counts too.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from functools import cache
from itertools import pairwise

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import _GAP_INSIDE, _candidates, _digits_of
from cocbot.geometry import Frame, Point, Region
from cocbot.upgrade_bar import BEIGE, hammer_peaks
from cocbot.upgrade_layout import BANNER_BAND, BAR_ROW, FRAME
from cocbot.upgrade_menu_wall import _digits, _number, _shares
from cocbot.upgrade_vision import BLUE, GEM_LIMIT, _text_mask, color_share, gem_anywhere, selection
from cocbot.vision import TEMPLATES_DIR, load_template

TEMPLATE_DIR = "obstacles"
# The white label at least this well (real bars 0.99 and more, anything else 0.63).
LABEL_MIN_SCORE = 0.9
LABEL_WHITE = 200
# From the label's top-left corner to the parts of its button, in pixels.
TAP = Point(35, -14)
# Wide enough for "25 000": at 65 pixels the first digit of five touched the edge and no
# such price was ever read.
PRICE = Region(-5, -57, 81, 24)
ICON = Region(18, -34, 34, 32)
BODY = Region(-12, -64, 97, 95)
# The body around the tap point: the strip of plain beige left of the icon.
BODY_STRIP = Region(-6, -30, 20, 26)
MIN_BODY_BEIGE = 0.5
# A button body: its colour within BODY_TOLERANCE, small holes closed, of this size.
BODY_ROW = Region(120, 552, 960, 108)
BODY_TOLERANCE = 35
BODY_W = (85, 210)
BODY_H = (80, 100)
BODY_MIN_AREA = 3000
# A resource icon: this share of its colour, and next to nothing of the other's.
MIN_ICON_SHARE = 0.2
MAX_OTHER_SHARE = 0.05
# Scales the price is read at; at least one must read, and none may read another number.
PRICE_SCALES = (0.95, 1.0, 1.05)
MAX_FEET_SPREAD = 2
MAX_RED_PIXELS = 12
# The price stands in the middle of its button; one that lost a digit does not.
MAX_OFF_CENTRE = 4
# Between two looks the button may move this far.
BUTTON_PX = 3
# The title: cream letters this tall whose feet stand on this row, centred on the bar.
TITLES = ("bush", "clashmas_tree", "gem_box", "mushroom", "tree", "trunk")
LETTER_H = (14, 24)
LETTER_FEET = (543, 549)
WORD_GAP = 14
TITLE_X = 600
TITLE_X_OFF = 60
TITLE_WIDTH_PX = 3
TITLE_MIN_SCORE = 0.85
# The titles each kind of ``obstacles_vision`` may have. A kind without one is found and
# selected, but never removed until its title was cut from a real bar.
KIND_TITLES: Mapping[str, tuple[str, ...]] = {
    "bush": ("bush",),
    "mushroom": ("mushroom",),
    "trunk_a": ("trunk",),
    "trunk_b": ("trunk",),
    "log": ("trunk",),
    "fir": ("tree",),
    "tree": ("tree",),
    "gem_box": ("gem_box",),
    "clashmas_tree": ("clashmas_tree",),
}


@dataclass(frozen=True)
class ObstacleBar:
    """What the bar shows. ``title`` is "" when it is none of ``TITLES``."""

    title: str
    removes: int
    tap: Point | None
    body: bool
    price: int | None
    red: bool
    resource: str | None
    gem: bool
    hammer: bool
    # Button bodies that are neither "Remove" nor the one blue "Move" beside it.
    others: int
    # Where the blue bodies are, never to be tapped.
    blue: tuple[Region, ...]


@cache
def _mask(name: str) -> np.ndarray:
    image = load_template(TEMPLATES_DIR / TEMPLATE_DIR / f"{name}.png").image
    return (image.min(axis=2) > 128).astype(np.float32)


def _white(crop: Frame) -> np.ndarray:
    return (crop.min(axis=2) > LABEL_WHITE).astype(np.float32)


def _correlate(mask: np.ndarray, wanted: np.ndarray) -> np.ndarray:
    result = cv2.matchTemplate(mask, wanted, cv2.TM_CCOEFF_NORMED)
    return np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)


def find_labels(frame: Frame, name: str) -> list[Point]:
    """Top-left corners of the white label ``name`` in the bar row, best first."""
    row, usual = _white(BAR_ROW.crop(frame)), _mask(name)
    wanted = scaled.fitted(row, usual)
    height, width = wanted.shape
    dx, dy = scaled.offset(wanted, usual)
    result = _correlate(row, wanted)
    found: list[Point] = []
    while True:
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score < LABEL_MIN_SCORE:
            return found
        found.append(Point(BAR_ROW.x + int(x) + dx, BAR_ROW.y + int(y) + dy))
        result[max(y - height, 0) : y + height, max(x - width, 0) : x + width] = -1.0


def _bodies(frame: Frame, *colors: tuple[int, int, int]) -> list[Region]:
    """The button bodies of the row in any of ``colors``."""
    crop = BODY_ROW.crop(frame).astype(np.int16)
    near = np.zeros(crop.shape[:2], bool)
    for color in colors:
        near |= np.abs(crop - np.array(color, np.int16)).max(axis=2) <= BODY_TOLERANCE
    closed = cv2.morphologyEx(near.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(closed)
    found = []
    for label in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[label])
        if BODY_W[0] <= w <= BODY_W[1] and BODY_H[0] <= h <= BODY_H[1] and area >= BODY_MIN_AREA:
            found.append(Region(BODY_ROW.x + x, BODY_ROW.y + y, w, h))
    return found


def bar_shown(frame: Frame) -> bool:
    """Whether the bar of anything selected (a building or an obstacle) is on ``frame``."""
    return bool(
        _bodies(frame, BEIGE, BLUE) or find_labels(frame, "remove_label") or selection(frame)
    )


def _at(corner: Point, offset: Region) -> Region:
    return Region(corner.x + offset.x, corner.y + offset.y, offset.w, offset.h)


def _on_frame(region: Region) -> bool:
    return (
        region.x >= 0
        and region.y >= 0
        and region.x + region.w <= FRAME.width
        and region.y + region.h <= FRAME.height
    )


def _four_digits(strip: Frame, scale: float) -> int | None:
    """A price of four digits: the bar writes "2000" without the gap that every other
    number of the game has there ("2 000"), so ``_number`` refuses it."""
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    image = cv2.resize(strip, None, fx=scale, fy=scale, interpolation=interpolation)
    glyphs = [glyph for glyph in _candidates(np.ascontiguousarray(image)) if not glyph.edge]
    gaps = [b.x - (a.x + a.w) for a, b in pairwise(glyphs)]
    feet = [glyph.y + glyph.h for glyph in glyphs]
    if (
        len(glyphs) != 4
        or max(feet) - min(feet) > MAX_FEET_SPREAD
        or not all(_GAP_INSIDE[0] <= gap <= _GAP_INSIDE[1] for gap in gaps)
    ):
        return None
    text = _digits_of(glyphs, _digits(), 0.8, 0.05)
    return None if text is None or text[0] == "0" else int(text)


def _whole(strip: Frame) -> bool:
    """Whether the strip holds a whole price: nothing touches its edge (a cut digit
    would be left out) and it stands in the middle."""
    glyphs = _candidates(strip)
    if not glyphs or any(glyph.edge for glyph in glyphs):
        return False
    middle = (glyphs[0].x + max(glyph.x + glyph.w for glyph in glyphs)) / 2
    return abs(middle - strip.shape[1] / 2) <= MAX_OFF_CENTRE


def _price(frame: Frame, region: Region) -> int | None:
    label = region.crop(frame).min(axis=2)
    white = np.where(label >= LABEL_WHITE, 255, 0).astype(np.uint8)
    # The digits and their own soft edge on black, as the wall bar's price is read.
    soft = np.where(cv2.dilate(white, np.ones((3, 3), np.uint8)) > 0, label, 0).astype(np.uint8)
    strip = np.dstack([soft, soft, soft])
    if not _whole(strip):
        return None
    values = {_number(strip, scale, banner=False) for scale in PRICE_SCALES}
    values |= {_four_digits(strip, scale) for scale in PRICE_SCALES}
    values -= {None}
    return values.pop() if len(values) == 1 else None


def _is_red(frame: Frame, region: Region) -> bool:
    pixels = region.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    return int(((red >= 170) & (green <= 90) & (blue <= 90)).sum()) > MAX_RED_PIXELS


def _resource(frame: Frame, region: Region) -> str | None:
    coin, drop = _shares(frame, region)
    if coin >= MIN_ICON_SHARE and drop < MAX_OTHER_SHARE:
        return "gold"
    if drop >= MIN_ICON_SHARE and coin < MAX_OTHER_SHARE:
        return "elixir"
    return None


def title_mask(frame: Frame) -> np.ndarray | None:
    """The letters of the title over the bar cut to their box, or None without a title."""
    mask = _text_mask(BANNER_BAND.crop(frame)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    letters = []
    for label in range(1, count):
        x, y, w, h, _ = (int(v) for v in stats[label])
        feet = BANNER_BAND.y + y + h
        if LETTER_H[0] <= h <= LETTER_H[1] and LETTER_FEET[0] <= feet <= LETTER_FEET[1]:
            letters.append((x, y, x + w, y + h, label))
    lines: list[list[tuple[int, int, int, int, int]]] = []
    for letter in sorted(letters):
        if lines and letter[0] - max(other[2] for other in lines[-1]) <= WORD_GAP:
            lines[-1].append(letter)
        else:
            lines.append([letter])
    for line in lines:
        left, right = line[0][0], max(letter[2] for letter in line)
        if abs(BANNER_BAND.x + (left + right) / 2 - TITLE_X) <= TITLE_X_OFF:
            top, bottom = min(letter[1] for letter in line), max(letter[3] for letter in line)
            kept = np.isin(labels, [letter[4] for letter in line])
            return kept[top:bottom, left:right].astype(np.float32)
    return None


def read_title(frame: Frame) -> str:
    """The title when its letters are exactly those of one of ``TITLES``, else "". The
    whole title must fit: a longer name ("Bush" with a word beside it) has another width."""
    shown = title_mask(frame)
    if shown is None:
        return ""
    for name in TITLES:
        wanted = _mask(f"title_{name}")
        if (
            abs(shown.shape[1] - wanted.shape[1]) > TITLE_WIDTH_PX + scaled.slack(wanted.shape[1])
            or abs(shown.shape[0] - wanted.shape[0]) > TITLE_WIDTH_PX
        ):
            continue
        pad, letters = TITLE_WIDTH_PX + 1, shown
        if scaled.active():
            letters = cv2.resize(shown, wanted.shape[::-1], interpolation=cv2.INTER_LINEAR)
        if float(_correlate(np.pad(letters, pad), wanted).max()) >= TITLE_MIN_SCORE:
            return name
    return ""


def _overlap(a: Region, b: Region) -> bool:
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


def read_bar(frame: Frame) -> ObstacleBar:
    """Everything the bar row and the banner band show about a selected obstacle."""
    removes = find_labels(frame, "remove_label")
    moves = find_labels(frame, "move_label")
    blue = _bodies(frame, BLUE)
    beige = _bodies(frame, BEIGE)
    gem = max(gem_anywhere(frame, BAR_ROW), gem_anywhere(frame, BANNER_BAND)) >= GEM_LIMIT
    hammer = bool(hammer_peaks(frame, BAR_ROW))
    tap, body, price, red, resource, others = None, False, None, False, None, len(beige)
    if removes and _on_frame(_at(removes[0], BODY)):
        corner = removes[0]
        whole = _at(corner, BODY)
        tap = Point(corner.x + TAP.x, corner.y + TAP.y)
        strip = _at(corner, BODY_STRIP)
        body = color_share(frame, strip, BEIGE, BODY_TOLERANCE) >= MIN_BODY_BEIGE and not any(
            _overlap(region, whole) for region in blue
        )
        price = _price(frame, _at(corner, PRICE))
        red = _is_red(frame, _at(corner, PRICE))
        resource = _resource(frame, _at(corner, ICON))
        others = sum(1 for region in beige if not _overlap(region, whole))
    # The one blue button allowed is "Move".
    known = [r for r in blue if any(_overlap(r, Region(m.x, m.y, 40, 12)) for m in moves)]
    others += len(blue) - min(len(known), 1)
    return ObstacleBar(
        read_title(frame), len(removes), tap, body, price, red, resource, gem, hammer, others,
        tuple(blue),
    )  # fmt: skip


def same_bar(first: ObstacleBar, second: ObstacleBar) -> bool:
    """Two looks at one bar: the same title, price and resource, the button in place."""
    if (first.title, first.price, first.resource) != (second.title, second.price, second.resource):
        return False
    if first.tap is None or second.tap is None:
        return first.tap is second.tap
    return (
        abs(first.tap.x - second.tap.x) <= BUTTON_PX
        and abs(first.tap.y - second.tap.y) <= BUTTON_PX
    )


def bar_problem(
    bar: ObstacleBar,
    kind: str,
    *,
    max_price: int,
    storages: Mapping[str, int | None],
    reserve: Mapping[str, int],
    kind_titles: Mapping[str, Collection[str]] = KIND_TITLES,
) -> str:
    """Why "Remove" must not be tapped ("" when it may): the first check that fails.
    ``storages`` and ``reserve`` hold gold and elixir."""
    if bar.removes != 1 or bar.tap is None:
        return "not_obstacle"
    if bar.gem:
        return "gem"
    if bar.hammer or bar.others or not bar.body:
        return "other_buttons"
    # Before the price: an unknown title rests its whole kind, whatever its price looks like.
    if not bar.title:
        return "unknown_title"
    if bar.title not in kind_titles.get(kind, ()):
        return "other_title"
    if bar.resource is None:
        return "no_resource"
    if bar.red:
        return "price_red"
    if bar.price is None or bar.price <= 0:
        return "price_unread"
    if bar.price > max_price:
        return "over_price"
    stored = storages.get(bar.resource)
    if stored is None or bar.price > stored - reserve.get(bar.resource, 0):
        return "no_storage"
    return ""
