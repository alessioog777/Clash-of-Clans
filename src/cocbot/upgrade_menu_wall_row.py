"""A whole row of walls bought at once: its bar and its dialog (live 22.12.). Pure, no input.

"Select Row" on the bar of a wall selected from the menu (``captures/en/more``
20261222-153841 wsel) selects every wall of the straight row through it. The bar then
(153854 wrow) shows "Rotate Row" and two beige "Upgrade", with two hammers each: the
price of all of them together in gold and in elixir (3 500 000: 14 walls of 250 000).
Either one opens "Upgrade Walls: Do you really want to upgrade the selected Walls for
3500000 Gold?" with "Cancel" and "Okay" (153913 wbuy, and 154101 w5 with 4000000).

* ``select_row_point``: the button by its own picture (two green arrows over "Select
  Row"; 0.97 and more on 233 captured bars at one place, 0.51 at most elsewhere).
* ``read_row_bar``: the banner's level, "Rotate Row" (never tapped), the two buttons by
  their two hammers, each with its icon's colour and its total.
* ``read_row_dialog``: the title, the first line, "Walls for", both buttons by their
  words; then the amount, digit by digit, and the word "Gold" or "Elixir" before "?". The
  digits 0, 3, 4 and 5 and "Gold" were cut from the two dialogs, 1, 2, 6, 7, 9 and
  "Elixir" from other texts in the same font (item windows, times), scaled to its size.
  No "8" was ever captured in this font, so an amount with one is not read: no confirm.
"""

from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region
from cocbot.images import read_image
from cocbot.upgrade_menu_wall import (
    PRICE_LABEL,
    WallButton,
    _at,
    _button,
    banner_level,
)
from cocbot.upgrade_vision import GEM_LIMIT, gem_anywhere, green_share, template
from cocbot.vision import TEMPLATES_DIR, match_in_region

SELECT_ROW = "menu/wall_select_row_en.png"
ROTATE_ROW = "menu/wall_rotate_row_en.png"
HAMMERS = "menu/wall_row_hammers.png"
MIN_SCORE = 0.8
# "Select Row" lay at (374, 532) on every captured bar, with and without wall rings.
SELECT_AREA = Region(366, 524, 74, 83)
SELECT_TO_TAP = Point(28, 30)
# The bar of a selected row: one line of three buttons, the banner right above it.
ROW_BANNER_BAND = Region(150, 500, 520, 75)
ROTATE_AREA = Region(256, 563, 78, 97)
ROW_BAR = Region(236, 560, 330, 95)
# Where the two beige buttons' hammers are searched, and their centre from the match.
BUTTON_AREAS = (Region(364, 576, 74, 58), Region(470, 576, 74, 58))
HAMMERS_TO_CENTRE = Point(31, 25)
# The tap point below the hammers, on "Upgrade".
CENTRE_TO_TAP = Point(0, 15)
# The total is written smaller than a single price (digits 6.5 px high, 1 px apart), too
# small for ``counters``: enlarged, cut at several levels of white, each digit compared
# with the game font's digits by its shape.
TOTAL_ZOOM = 6
TOTAL_WHITE = (190, 200, 210, 225, 240)
TOTAL_HEIGHT = (5.0, 10.0)
# A digit is at most about as wide as high; two that touch are twice as wide.
TOTAL_MAX_RATIO = 1.15
TOTAL_LEVEL = 1.2
# Glints on the button, about 1 px wide, are no digit: a "1" is 2.2 px and wider.
TOTAL_MIN_WIDTH = 1.5
TOTAL_GAP, TOTAL_GAP_GROUP = (0.1, 2.6), (2.7, 7.0)
MAX_RIM_OVERLAP = 2.0
SHARPEN = 0.5
SHAPE = (12, 16)
# Live totals: right digits at 0.47 and more, at least 0.16 before the next one.
MIN_SHAPE_SCORE, MIN_SHAPE_MARGIN = 0.45, 0.12

# -- the dialog ------------------------------------------------------------------------------
TITLE, LINE1, LINE2 = "menu/row_title_en.png", "menu/row_text1_en.png", "menu/row_text2_en.png"
CANCEL, OKAY = "menu/row_cancel_en.png", "menu/row_okay_en.png"
TITLE_AREA = Region(464, 226, 273, 49)
LINE1_AREA = Region(372, 314, 458, 37)
LINE2_AREA = Region(345, 344, 510, 27)
CANCEL_AREA = Region(414, 439, 126, 47)
OKAY_AREA = Region(670, 439, 98, 47)
OKAY_BODY = Region(630, 482, 180, 18)
WINDOW = Region(332, 208, 536, 328)
MIN_TEXT_SCORE = 0.9
MAX_TEXT_DIFF = 20.0
MIN_GREEN = 0.8
# The amount's line: rows 350..365, dark letters (45) on the window's grey (232).
AMOUNT_ROWS = (350, 366)
TEXT_X = (345, 855)
PAPER, INK = 228.0, 55.0
INK_MIN = 0.4
# Below the amount's line the window is empty: a third line of text is another text.
BELOW = Region(345, 370, 510, 40)
# Empty columns: between two digits 2 or 3, between two words 6 and more.
WORD_GAP = 5
DIGITS = "012345679"  # no "8" was captured in this font
CANVAS_W = 14
MIN_GLYPH_SCORE, MIN_GLYPH_MARGIN = 0.8, 0.08
WORDS = {"gold": "menu/row_word_gold.png", "elixir": "menu/row_word_elixir.png"}
MARK = "menu/row_word_mark.png"
WORD_SLACK = 4


@dataclass(frozen=True)
class RowBar:
    """The bar of a selected row of walls (``buttons``: the two beige "Upgrade", each
    with the total of the row as its price)."""

    level: int | None
    rotate: bool
    buttons: tuple[WallButton, ...]
    gem: bool


def _found(frame: Frame, name: str, area: Region, score: float, diff: float) -> Point | None:
    tpl = template(name)
    match = match_in_region(frame, tpl, area)
    if match.score < score:
        return None
    height, width = tpl.image.shape[:2]
    at = match.location
    patch = frame[at.y : at.y + height, at.x : at.x + width]
    return at if float(cv2.absdiff(patch, tpl.image).mean()) <= diff else None


def select_row_point(frame: Frame) -> Point | None:
    """The tap point of "Select Row" on the bar of one wall; None when it is not there."""
    at = _found(frame, SELECT_ROW, SELECT_AREA, MIN_SCORE, 255.0)
    return None if at is None else Point(at.x + SELECT_TO_TAP.x, at.y + SELECT_TO_TAP.y)


@cache
def _shapes() -> dict[str, tuple[np.ndarray, float]]:
    """Each digit of the game font cut to its ink at SHAPE, and its width by its height."""
    shapes = {}
    for digit in "0123456789":
        image = read_image(TEMPLATES_DIR / "digits" / f"{digit}.png", cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise VisionError(f"cannot read the digit template {digit}")
        ys, xs = np.nonzero(image > 128)
        ink = image[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
        shapes[digit] = (_shape(ink), ink.shape[1] / ink.shape[0])
    return shapes


def _shape(ink: np.ndarray) -> np.ndarray:
    method = cv2.INTER_AREA if ink.shape[0] > SHAPE[1] else cv2.INTER_CUBIC
    return cv2.resize(ink.astype(np.float32), SHAPE, interpolation=method).ravel()


def _shape_digit(ink: np.ndarray) -> str | None:
    seen, ratio = _shape(ink), ink.shape[1] / ink.shape[0]
    scores = sorted(
        (
            (float(np.corrcoef(seen, known)[0, 1]) - abs(ratio - width) / 2, digit)
            for digit, (known, width) in _shapes().items()
        ),
        reverse=True,
    )
    if scores[0][0] < MIN_SHAPE_SCORE or scores[0][0] - scores[1][0] < MIN_SHAPE_MARGIN:
        return None
    return scores[0][1]


def _read_total(label: np.ndarray, white: int) -> int | None:
    """The one number on ``label`` (its darkest channel, enlarged) at a white level."""
    count, _, stats, _ = cv2.connectedComponentsWithStats(
        (label >= white).astype(np.uint8), connectivity=4
    )
    parts = sorted(
        tuple(int(v) / TOTAL_ZOOM for v in stats[i][:4])
        for i in range(1, count)
        if stats[i][cv2.CC_STAT_HEIGHT] >= TOTAL_HEIGHT[0] * TOTAL_ZOOM
    )
    high, wide = label.shape[0] / TOTAL_ZOOM, label.shape[1] / TOTAL_ZOOM
    # The button's pale rim runs along the label's border; a digit cut by it is refused.
    # A glint clear of that border is dropped (live 23.12.: right of "1 250 000").
    parts = [
        (x, y, w, h)
        for x, y, w, h in parts
        if w >= TOTAL_MIN_WIDTH or x <= 0 or y <= 0 or x + w >= wide
    ]
    inner = [(x, y, w, h) for x, y, w, h in parts if x > 0 and y > 0 and x + w < wide]
    if not inner:
        return None
    rows = (min(p[1] for p in inner), max(p[1] + p[3] for p in inner))
    for x, y, w, h in parts:
        cut = (x, y, w, h) not in inner
        if cut and w <= TOTAL_HEIGHT[1] and min(y + h, rows[1]) - max(y, rows[0]) > MAX_RIM_OVERLAP:
            return None
    text = ""
    for index, (x, y, w, h) in enumerate(inner):
        if h > TOTAL_HEIGHT[1] or w > TOTAL_MAX_RATIO * h or y + h >= high:
            return None  # two digits that touch, or no digit
        if rows[1] - (y + h) > TOTAL_LEVEL or y - rows[0] > TOTAL_LEVEL:
            return None
        if index:
            gap = x - (inner[index - 1][0] + inner[index - 1][2])
            split = (len(inner) - index) % 3 == 0
            low, most = TOTAL_GAP_GROUP if split else TOTAL_GAP
            if not low <= gap <= most:
                return None
        box = [round(v * TOTAL_ZOOM) for v in (x, y, w, h)]
        digit = _shape_digit(label[box[1] : box[1] + box[3], box[0] : box[0] + box[2]])
        if digit is None:
            return None
        text += digit
    return None if text[0] == "0" else int(text)


def _total(frame: Frame, centre: Point) -> int | None:
    """The number on the button at ``centre``: read alike at two white levels at least,
    and never otherwise at another."""
    label = _at(centre, PRICE_LABEL).crop(frame).min(axis=2)
    # Sharpened: the dark seam between two digits is one soft pixel.
    label = cv2.addWeighted(label, 1 + SHARPEN, cv2.GaussianBlur(label, (0, 0), 1.0), -SHARPEN, 0)
    label = cv2.resize(label, None, fx=TOTAL_ZOOM, fy=TOTAL_ZOOM, interpolation=cv2.INTER_CUBIC)
    found = [value for w in TOTAL_WHITE if (value := _read_total(label, w)) is not None]
    return found[0] if len(found) >= 2 and len(set(found)) == 1 else None


def read_row_bar(frame: Frame) -> RowBar:
    _, level = banner_level(frame, ROW_BANNER_BAND)
    rotate = _found(frame, ROTATE_ROW, ROTATE_AREA, MIN_SCORE, 255.0) is not None
    buttons = []
    for area in BUTTON_AREAS:
        at = _found(frame, HAMMERS, area, MIN_SCORE, 255.0)
        if at is None:
            continue
        centre = Point(at.x + HAMMERS_TO_CENTRE.x, at.y + HAMMERS_TO_CENTRE.y)
        seen = _button(frame, centre)
        tap = Point(centre.x + CENTRE_TO_TAP.x, centre.y + CENTRE_TO_TAP.y)
        buttons.append(WallButton(tap, seen.beige, seen.resource, _total(frame, centre)))
    gem = max(gem_anywhere(frame, ROW_BAR), gem_anywhere(frame, ROW_BANNER_BAND))
    return RowBar(level, rotate, tuple(buttons), gem >= GEM_LIMIT)


def row_bar_problem(bar: RowBar, *, level: int) -> str:
    """Why ``bar`` is not the bar of a selected row of walls at ``level`` whose gold and
    elixir buttons ask one total ("" when it is)."""
    if not bar.rotate:
        return "no_rotate_row"
    if bar.level != level:
        return f"banner_level {bar.level} not {level}"
    if bar.gem:
        return "gem"
    if len(bar.buttons) != 2 or not all(b.beige for b in bar.buttons):
        return f"{sum(b.beige for b in bar.buttons)} beige row buttons"
    if [b.resource for b in bar.buttons] != ["gold", "elixir"]:
        return "no gold and elixir button"
    totals = {b.price for b in bar.buttons}
    if len(totals) != 1 or None in totals:
        return f"totals {bar.buttons[0].price} and {bar.buttons[1].price}"
    return ""


def total_problem(total: int, *, price: int, most: int, spendable: int) -> str:
    """Why a row for ``total`` may not be bought when one wall costs ``price``, ``most``
    walls may be bought and ``spendable`` is in the storage above its reserve."""
    if price <= 0 or total % price:
        return f"{total} is no multiple of {price}"
    if total // price < 2:
        return "a row of one wall"
    if total // price > most:
        return f"{total // price} walls, at most {most}"
    if total > spendable:
        return f"{total} is more than the {spendable} there is"
    return ""


# -- the dialog ----------------------------------------------------------------------------


@cache
def _ink_template(path: str) -> np.ndarray | None:
    image = read_image(path, cv2.IMREAD_GRAYSCALE)
    return None if image is None else image.astype(np.float32) / 255.0


def _ink(frame: Frame, rows: tuple[int, int], xs: tuple[int, int]) -> np.ndarray:
    """0.0 on the window's grey .. 1.0 on its dark letters."""
    darkest = frame[rows[0] : rows[1], xs[0] : xs[1]].max(axis=2).astype(np.float32)
    return np.clip((PAPER - darkest) / (PAPER - INK), 0.0, 1.0)


def _correlation(a: np.ndarray, b: np.ndarray, width: int) -> float:
    """The best correlation of two glyphs, each centred on ``width`` columns, +-1 column."""

    def centred(ink: np.ndarray) -> np.ndarray:
        out = np.zeros((ink.shape[0], width + 2), np.float32)
        left = (width + 2 - ink.shape[1]) // 2
        out[:, left : left + ink.shape[1]] = ink
        return out

    if max(a.shape[1], b.shape[1]) > width:
        return 0.0
    fixed, moving = centred(a), centred(b)
    if not fixed.any() or not moving.any():
        return 0.0
    return max(
        float(np.corrcoef(fixed.ravel(), np.roll(moving, shift, axis=1).ravel())[0, 1])
        for shift in (-1, 0, 1)
    )


def _digit(ink: np.ndarray) -> str | None:
    scores = []
    for digit in DIGITS:
        known = _ink_template(str(TEMPLATES_DIR / "menu" / f"row_digit_{digit}.png"))
        if known is not None:
            scores.append((_correlation(ink, known, CANVAS_W), digit))
    scores.sort(reverse=True)
    if scores[0][0] < MIN_GLYPH_SCORE or scores[0][0] - scores[1][0] < MIN_GLYPH_MARGIN:
        return None
    return scores[0][1]


def _runs(columns: np.ndarray) -> list[tuple[int, int]]:
    """(start, end) of every stretch of columns with ink."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], columns.astype(np.int8), [0]))))
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2], strict=True)]


def _amount_line(frame: Frame) -> tuple[int | None, str | None]:
    """(the amount, "gold" or "elixir") of "Walls for N Gold?"; None where not read."""
    at = _found(frame, LINE2, LINE2_AREA, MIN_TEXT_SCORE, MAX_TEXT_DIFF)
    if at is None:
        return None, None
    ink = _ink(frame, AMOUNT_ROWS, TEXT_X)
    runs = _runs((ink >= INK_MIN).any(axis=0))
    start, end = at.x - TEXT_X[0], at.x - TEXT_X[0] + template(LINE2).image.shape[1]
    if any(b <= start for _, b in runs):
        return None, None  # text in front of "Walls for"
    runs = [run for run in runs if run[0] >= end - 1]
    split = next((i for i in range(1, len(runs)) if runs[i][0] - runs[i - 1][1] >= WORD_GAP), None)
    if split is None or len(runs) - split < 3:
        return None, None
    digits = [_digit(ink[:, a:b]) for a, b in runs[:split]]
    amount = None
    if None not in digits and digits[0] != "0":
        amount = int("".join(d for d in digits if d is not None))
    mark = _ink_template(str(TEMPLATES_DIR / MARK))
    last = ink[:, runs[-1][0] : runs[-1][1]]
    if mark is None or _correlation(last, mark, CANVAS_W) < MIN_GLYPH_SCORE:
        return amount, None
    word = ink[:, runs[split][0] : runs[-2][1]]
    scores = {}
    for resource, path in WORDS.items():
        known = _ink_template(str(TEMPLATES_DIR / path))
        if known is None or abs(known.shape[1] - word.shape[1]) > WORD_SLACK:
            continue
        # The same word at another fraction of a pixel (or scaled): compared at one width.
        same = cv2.resize(word, (known.shape[1], word.shape[0]), interpolation=cv2.INTER_LINEAR)
        scores[resource] = _correlation(same, known, known.shape[1])
    best = max(scores, key=lambda name: scores[name], default=None)
    return amount, best if best is not None and scores[best] >= MIN_GLYPH_SCORE else None


def row_dialog_shown(frame: Frame) -> bool:
    """The window "Upgrade Walls" with its "Cancel" is on screen, whatever it asks."""
    return (
        _found(frame, TITLE, TITLE_AREA, MIN_TEXT_SCORE, MAX_TEXT_DIFF) is not None
        and _found(frame, CANCEL, CANCEL_AREA, MIN_TEXT_SCORE, MAX_TEXT_DIFF) is not None
    )


def row_dialog_problem(frame: Frame, *, total: int, resource: str) -> str:
    """Why ``frame`` does not show "Do you really want to upgrade the selected Walls for
    ``total`` ``resource``?" over a green "Okay" ("" when it does)."""
    if not row_dialog_shown(frame):
        return "no_row_dialog"
    if _found(frame, LINE1, LINE1_AREA, MIN_TEXT_SCORE, MAX_TEXT_DIFF) is None:
        return "text"
    if _found(frame, OKAY, OKAY_AREA, MIN_TEXT_SCORE, MAX_TEXT_DIFF) is None:
        return "okay"
    if green_share(frame, OKAY_BODY) < MIN_GREEN:
        return "okay_not_green"
    if gem_anywhere(frame, WINDOW) >= GEM_LIMIT:
        return "gem"
    below = _ink(frame, (BELOW.y, BELOW.y + BELOW.h), (BELOW.x, BELOW.x + BELOW.w))
    if (below >= INK_MIN).any():
        return "more_text"
    amount, word = _amount_line(frame)
    if amount is None:
        return "amount_unread"
    if amount != total:
        return f"amount {amount} not {total}"
    if word is None:
        return "resource_unread"
    return "" if word == resource else f"resource {word} not {resource}"
