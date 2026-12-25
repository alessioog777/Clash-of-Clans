"""Pure frame tests of the upgrade routine. Nothing here sends input or keeps state.

Every test returns a small verdict with a reason, so a refusal can be logged and asserted
exactly. All numbers were measured on the captures of the read-only exploration
(``captures/20261216-*_s5x_NN_*.png``): s5x_10 (a wall selected, its button bar), s5x_12
(the wall upgrade dialog), s5x_17 (a list-entry dialog with the blue magic-item confirm).
Where the view stands is ``upgrade_view``'s question. The text crops ("Wall (Lev", "Upgrade
Wall to", "to Level", "None", "Confirm") are English, cut from ``captures/en`` e07 and e08;
the dialog geometry above was measured again there and is the same.

"Wall" and "Town Hall" differ in one letter before "all", which barely moves a score: both
wall checks prove the word boundary. The title crop starts with "Upgrade " and must sit
where a centred wall title starts, with "to Level" right after it; the banner must have no
glyph of a word in front of its "W".
"""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from cocbot import scaled
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.glyphs import read_green_number, read_white_number
from cocbot.upgrade_bar import BEIGE, hammer_peaks
from cocbot.upgrade_layout import (
    BANNER_BAND,
    BAR_ROW,
    CONFIRM_AREA,
    DIALOG_FORBIDDEN,
    DIALOG_GEM_AREA,
    FULL_PRICE_STRIP,
    HALL_HINT_BOX,
    PRICE_STRIP,
    SUPPORTED_RESOURCES,
    TIME_BOX,
    TITLE_BAND,
)
from cocbot.vision import TEMPLATES_DIR, Template, difference, load_template, match_in_region

# Text and icons of the bar and the dialog: 1.0 where they are, below 0.6 elsewhere.
TEXT_MIN_SCORE = 0.9
TEXT_MAX_DIFF = 20.0
# Correlation of the banner's letter mask ("Wall (Lev"): 0.996..1.0 on the wall banners of
# e07, e09 and e11; "Hall (Lev" of "Hero Hall (Level 6)" reaches 0.776 (e06), "Archer
# Tower (Level 14)" 0.759 (e04).
BANNER_MIN_SCORE = 0.8
# So the W must start the text: left of it (rows of the letters, relative to the matched
# template's corner) at most this share of letter pixels. 0.0 on the captured wall
# banners, 0.45 on "Hero Hall" and "Archer Tower" (their letters run on to the left).
BANNER_LEFT_GAP = Region(-20, 3, 21, 21)
BANNER_LEFT_MAX_SHARE = 0.1
# On the menu (``outline=False``) the map left of the W may be cream itself: a pale wall
# there, or the light passing over it (live 22.12., runs 91 and 95). So only a letter counts:
# a cream component this tall whose rows lie within the text's (3..23 below the matched
# corner, one row of play); the wall's went from 14 to 27, the light's off the strip's top.
BANNER_LETTER_STRIP = Region(-30, -2, 30, 32)
BANNER_LETTER_ROWS = (2, 24)
BANNER_LETTER_MIN_H = 14
ICON_MIN_SCORE = 0.85
ICON_MAX_DIFF = 25.0
# A gem counts from this correlation on, but only where its colours fit as well: random
# map texture reaches 0.7 with a mean difference of 40 and more, a real gem about 0.
GEM_LIMIT = 0.6
GEM_MAX_DIFF = 25.0
# The blue body of the wall-ring button (BGR), measured on s5x_10 at (866, 640); the
# beige body of a bar button is ``upgrade_bar.BEIGE``.
BLUE = (219, 148, 27)
COLOR_TOLERANCE = 30
# The hammer template's top-left corner lies this far from the button's centre.
HAMMER_TO_CENTRE = Point(32, 21)
# Below the "Upgrade" label of a button: its plain body (beige or blue).
BODY_BAND = Region(-15, 31, 30, 14)
# The 30x30 patch around the tap point (it holds the hammer icon).
TAP_PATCH = Region(-15, -15, 30, 30)
# Where the price label and its resource icon sit above the hammer.
PRICE_LABEL = Region(-42, -46, 70, 22)
ICON_AREA = Region(22, -50, 36, 32)
MIN_BODY_SHARE = 0.5
MIN_TAP_BEIGE = 0.2
MAX_BLUE_SHARE = 0.05
MIN_BLUE_BUTTON_AREA = 2500
# A price label is white (every channel 200+); a red one would mean "not enough".
MIN_WHITE_PIXELS = 30
MAX_RED_PIXELS = 12
# The confirm button is at least half green (s5x_12: 0.66, a village: 0.27 at most).
MIN_GREEN_SHARE = 0.5
# "Upgrade Wall to" starts at x 378 on e08 ("Level 11?"); the title is centred, so another
# level number moves it by half a digit. "Town Hall" would move it 50 pixels left.
WALL_TITLE_X = (358, 398)
# Where "to Level" lies from the top-left corner of "Upgrade Wall to" (e08), in pixels.
TO_LEVEL_OFFSET = Point(243, 0)
OFFSET_TOLERANCE = 2
# The strip in front of the banner's "W" (relative to the match), 9 pixels being the gap
# between two words: a word there ("Town" of "Town Hall") has 43 % fill and 23 % outline
# pixels in it, the map in front of "Wall" on e07/e09/e11 none and at most 4 %.
BANNER_FRONT = Region(-30, 4, 26, 20)
MAX_FRONT_FILL = 0.05
MAX_FRONT_OUTLINE = 0.12
FRAME = Size(1200, 750)

# The reasons of ``dialog_verdict``, in the order the checks are made.
DIALOG_REASONS = (
    "resource",
    "title",
    "time",
    "confirm_label",
    "confirm_icon",
    "gem",
    "blue_confirm",
    "price_unreadable",
    "price_over_cap",
    "price_over_storage",
)


# The icon of each resource in the bar ("coin", "drop") and on the dialog's confirm.
BAR_ICONS = {"gold": "coin", "elixir": "drop"}
CONFIRM_ICONS = {"gold": "upgrade/confirm_coin.png", "elixir": "upgrade/confirm_drop.png"}


@cache
def _load(path: Path) -> Template:
    return load_template(path)


def template(name: str) -> Template:
    # TEMPLATES_DIR is looked up at each call (tests point it at a copy).
    return _load(TEMPLATES_DIR / name)


def confirm_icon_exists(resource: str) -> bool:
    """Whether the confirm icon template of ``resource`` is there. The elixir drop
    (``upgrade/confirm_drop.png``) was cut from a live dialog on 17.12.; without it
    every elixir dialog fails its ``confirm_icon`` check."""
    name = CONFIRM_ICONS.get(resource)
    return name is not None and (TEMPLATES_DIR / name).is_file()


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str = ""
    score: float = 0.0


@dataclass(frozen=True)
class BarButton:
    centre: Point
    bg: str  # "beige", "blue" or "other"
    icon: str | None  # "coin", "drop" or None
    price_red: bool

    def eligible_for(self, resource: str) -> bool:
        """The beige upgrade button that pays with ``resource`` at its normal price."""
        icon = BAR_ICONS.get(resource)
        return icon is not None and self.bg == "beige" and self.icon == icon and not self.price_red


@dataclass(frozen=True)
class DialogVerdict:
    ok: bool
    reason: str
    price: int | None = None


def _score(frame: Frame, tpl: Template, region: Region, max_diff: float) -> tuple[float, Point]:
    """Best correlation of ``tpl`` in ``region``; 0.0 when the pixels differ too much."""
    match = match_in_region(frame, tpl, region)
    loc = match.location
    if difference(frame, tpl, match) > max_diff:
        return 0.0, loc
    return match.score, loc


def _found(frame: Frame, name: str, region: Region) -> bool:
    return _score(frame, template(name), region, TEXT_MAX_DIFF)[0] >= TEXT_MIN_SCORE


def clip(region: Region) -> Region | None:
    x0, y0 = max(region.x, 0), max(region.y, 0)
    x1 = min(region.x + region.w, FRAME.width)
    y1 = min(region.y + region.h, FRAME.height)
    return Region(x0, y0, x1 - x0, y1 - y0) if x1 > x0 and y1 > y0 else None


def _at(centre: Point, offset: Region) -> Region:
    return Region(centre.x + offset.x, centre.y + offset.y, offset.w, offset.h)


def color_share(frame: Frame, region: Region, color: Sequence[int], tolerance: int) -> float:
    clipped = clip(region)
    if clipped is None:
        return 0.0
    patch = clipped.crop(frame).astype(np.int16)
    near = np.abs(patch - np.array(color, np.int16)).max(axis=2) <= tolerance
    return float(near.mean())


def green_share(frame: Frame, region: Region) -> float:
    pixels = region.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    return float(((green >= 150) & (green >= red + 15) & (green >= blue + 40)).mean())


def red_share(frame: Frame, region: Region) -> float:
    pixels = region.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    return float(((red >= 180) & (red >= green + 80) & (red >= blue + 60)).mean())


# Share of red in HALL_HINT_BOX: 0.75 on the live dialog of a wall at its town hall's
# last level, 0.005 on the dialogs that could be confirmed.
MIN_HINT_RED_SHARE = 0.5


def hall_required(frame: Frame) -> bool:
    """The dialog of a wall level the town hall does not allow: the red hint box is shown
    and the confirm is grey (it cannot be tapped). The wall is at its last level."""
    return (
        red_share(frame, HALL_HINT_BOX) >= MIN_HINT_RED_SHARE
        and green_share(frame, CONFIRM_AREA) < MIN_GREEN_SHARE
    )


def blue_share(frame: Frame, region: Region) -> float:
    pixels = region.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    return float(((blue >= 150) & (blue >= red + 80) & (blue >= green + 30)).mean())


def _text_mask(image: Frame) -> np.ndarray:
    """1.0 where ``image`` has the cream colour of the banner's letters, else 0.0."""
    pixels = image.astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    cream = (green >= 210) & (red >= 220) & (blue >= 120) & (blue <= 220)
    return cream.astype(np.float32)


@cache
def _banner_mask() -> np.ndarray:
    return _text_mask(template("upgrade/wall_banner_en.png").image)


def wall_banner(frame: Frame) -> Verdict:
    """ "Wall (Level" above the bar: a wall is selected.

    Only the letters are compared: the map shows through between them and differs from
    wall to wall. The W must start the text: no letters directly left of it (see
    BANNER_LEFT_GAP) and no word in front of it (``word_in_front``).
    """
    return find_banner(frame, BANNER_BAND)[0]


def find_banner(
    frame: Frame, band: Region, *, outline: bool = True
) -> tuple[Verdict, Point | None]:
    """``wall_banner`` searched in ``band``, and the top-left corner of the matched
    "Wall (Lev" in the frame (None when no banner is found). ``outline=False``: only a
    cream letter in front of it counts (``letter_in_front``)."""
    crop = _text_mask(band.crop(frame))
    if not crop.any():
        return Verdict(False, "no wall banner", 0.0), None
    result = cv2.matchTemplate(crop, scaled.fitted(crop, _banner_mask()), cv2.TM_CCOEFF_NORMED)
    result = np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)
    _, score, _, (x, y) = cv2.minMaxLoc(result)
    if score < BANNER_MIN_SCORE:
        return Verdict(False, "no wall banner", score), None
    corner = Point(band.x + int(x), band.y + int(y))
    if not outline:
        if letter_in_front(frame, corner):
            return Verdict(False, "a letter in front of the banner", score), None
        return Verdict(True, "", score), corner
    if word_in_front(frame, corner):
        return Verdict(False, "a word in front of the banner", score), None
    gap = BANNER_LEFT_GAP
    left = crop[y + gap.y : y + gap.y + gap.h, max(x + gap.x, 0) : x + gap.x + gap.w]
    if float(left.mean()) > BANNER_LEFT_MAX_SHARE:
        return Verdict(False, "letters left of the wall banner's W", score), None
    return Verdict(True, "", score), corner


def letter_in_front(frame: Frame, loc: Point) -> bool:
    """Whether a cream component of a letter's height stands on the text's rows in front of
    a banner match at ``loc``; a strip off the frame counts as one."""
    strip = _at(loc, BANNER_LETTER_STRIP)
    if clip(strip) != strip:
        return True
    mask = (_text_mask(strip.crop(frame)) > 0).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    for label in range(1, count):
        height = int(stats[label, cv2.CC_STAT_HEIGHT])
        top = int(stats[label, cv2.CC_STAT_TOP]) + BANNER_LETTER_STRIP.y
        on_the_line = top >= BANNER_LETTER_ROWS[0] and top + height - 1 <= BANNER_LETTER_ROWS[1]
        if height >= BANNER_LETTER_MIN_H and on_the_line:
            return True
    return False


def word_in_front(frame: Frame, loc: Point) -> bool:
    """Whether the strip in front of a banner match at ``loc`` holds text (its pale yellow
    fill or its dark outline); a strip off the frame counts as text."""
    front = _at(loc, BANNER_FRONT)
    if clip(front) != front:
        return True
    pixels = front.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    fill = (red >= 230) & (green >= 230) & (blue >= 140) & (blue <= 225)
    dark = pixels.max(axis=2) <= 50
    return float(fill.mean()) >= MAX_FRONT_FILL or float(dark.mean()) >= MAX_FRONT_OUTLINE


def wall_title(frame: Frame) -> bool:
    """ "Upgrade Wall to" where a wall title starts, and "to Level" right after it."""
    score, loc = _score(
        frame, template("upgrade/dialog_wall_title_en.png"), TITLE_BAND, TEXT_MAX_DIFF
    )
    slack = scaled.slack(TO_LEVEL_OFFSET.x)
    if score < TEXT_MIN_SCORE or not WALL_TITLE_X[0] - slack <= loc.x <= WALL_TITLE_X[1] + slack:
        return False
    score, to = _score(frame, template("upgrade/dialog_to_level_en.png"), TITLE_BAND, TEXT_MAX_DIFF)
    return (
        score >= TEXT_MIN_SCORE
        and abs(to.x - loc.x - TO_LEVEL_OFFSET.x) <= OFFSET_TOLERANCE + slack
        and abs(to.y - loc.y - TO_LEVEL_OFFSET.y) <= OFFSET_TOLERANCE
    )


def gem_anywhere(frame: Frame, region: Region) -> float:
    """The best gem score in ``region`` over both gem sizes (the HUD gem and a copy at
    the size of a button icon). NOTE: the button-sized gem is not verified against a real
    gem dialog; no such dialog was ever captured."""
    best = 0.0
    for name in ("village/gem.png", "upgrade/gem_button.png"):
        tpl = template(name)
        if tpl.image.shape[0] <= region.h and tpl.image.shape[1] <= region.w:
            best = max(best, _score(frame, tpl, region, GEM_MAX_DIFF)[0])
    return best


def _icon(frame: Frame, centre: Point) -> str | None:
    area = clip(_at(centre, ICON_AREA))
    if area is None:
        return None
    scores = {}
    for icon in ("coin", "drop"):
        tpl = template(f"upgrade/bar_{icon}.png")
        if tpl.image.shape[0] > area.h or tpl.image.shape[1] > area.w:
            return None
        scores[icon] = _score(frame, tpl, area, ICON_MAX_DIFF)[0]
    best = max(scores, key=scores.__getitem__)
    return best if scores[best] >= ICON_MIN_SCORE else None


def _price_red(frame: Frame, centre: Point) -> bool:
    """True unless the price label is clearly white: red (missing resources) or unreadable
    both count."""
    area = clip(_at(centre, PRICE_LABEL))
    if area is None:
        return True
    pixels = area.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    white = int((pixels.min(axis=2) >= 200).sum())
    reds = int(((red >= 170) & (green <= 90) & (blue <= 90)).sum())
    return white < MIN_WHITE_PIXELS or reds > MAX_RED_PIXELS


def body_color(frame: Frame, centre: Point) -> str:
    """ "beige", "blue" or "other": the body below the label and the patch at the tap
    point. Beige needs both; any blue at the tap point makes it not beige."""
    band = _at(centre, BODY_BAND)
    tap = _at(centre, TAP_PATCH)
    if color_share(frame, band, BLUE, COLOR_TOLERANCE) >= MIN_BODY_SHARE:
        return "blue"
    if (
        color_share(frame, band, BEIGE, COLOR_TOLERANCE) >= MIN_BODY_SHARE
        and color_share(frame, tap, BEIGE, COLOR_TOLERANCE) >= MIN_TAP_BEIGE
        and color_share(frame, tap, BLUE, COLOR_TOLERANCE) < MAX_BLUE_SHARE
        and color_share(frame, band, BLUE, COLOR_TOLERANCE) < MAX_BLUE_SHARE
    ):
        return "beige"
    return "other"


def _blue_buttons(frame: Frame) -> list[Point]:
    crop = BAR_ROW.crop(frame).astype(np.int16)
    mask = (np.abs(crop - np.array(BLUE, np.int16)).max(axis=2) <= COLOR_TOLERANCE + 5).astype(
        np.uint8
    )
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    centres = []
    for label in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[label])
        if area >= MIN_BLUE_BUTTON_AREA and w >= 60 and h >= 60:
            centres.append(Point(BAR_ROW.x + x + w // 2, BAR_ROW.y + y + h // 2))
    return centres


def find_bar_buttons(frame: Frame) -> list[BarButton]:
    """Every button of the bar that is found by its hammer icon or by a blue body, left to
    right. Positions are never assumed: the bar re-centres with its number of buttons."""
    buttons: list[BarButton] = []
    for corner in hammer_peaks(frame, BAR_ROW):
        centre = Point(corner.x + HAMMER_TO_CENTRE.x, corner.y + HAMMER_TO_CENTRE.y)
        buttons.append(
            BarButton(
                centre, body_color(frame, centre), _icon(frame, centre), _price_red(frame, centre)
            )
        )
    for centre in _blue_buttons(frame):
        if all(abs(centre.x - b.centre.x) > 40 for b in buttons):
            buttons.append(BarButton(centre, "blue", None, False))
    return sorted(buttons, key=lambda button: button.centre.x)


def selection(frame: Frame) -> str:
    """ "wall" when the wall banner shows, "any" when another building's button bar
    shows (a hammer or a blue button in the bar row), else ""."""
    if wall_banner(frame).ok:
        return "wall"
    return "any" if find_bar_buttons(frame) else ""


def eligible_button(
    frame: Frame, resource: str, buttons: Sequence[BarButton] | None = None
) -> tuple[BarButton | None, str]:
    """The one beige button of the bar that pays with ``resource`` (``buttons``: those
    found already), or None and why not."""
    if buttons is None:
        buttons = find_bar_buttons(frame)
    eligible = [button for button in buttons if button.eligible_for(resource)]
    if len(eligible) != 1:
        return None, f"{len(eligible)} beige {resource} buttons with a white price"
    if max(gem_anywhere(frame, BAR_ROW), gem_anywhere(frame, BANNER_BAND)) >= GEM_LIMIT:
        return None, "a gem in the bar"
    return eligible[0], ""


def dialog_verdict(
    frame: Frame, resource: str, *, cost_cap: int, storage: int | None
) -> DialogVerdict:
    """All checks of the wall upgrade dialog before its confirm may be tapped, in order:
    the title ("Upgrade Wall to" at its place, then "to Level"), "None" (no build time: a
    wall), the green "Confirm" and its green body, the icon of ``resource`` at its place
    (coin, elixir drop), no gem, no blue (magic item) confirm, and a price that is read,
    at most ``cost_cap`` and at most ``storage`` (of that resource)."""
    if resource not in SUPPORTED_RESOURCES:
        return DialogVerdict(False, "resource")
    if not wall_title(frame):
        return DialogVerdict(False, "title")
    if not _found(frame, "upgrade/time_none_en.png", TIME_BOX):
        return DialogVerdict(False, "time")
    if not (
        _found(frame, "upgrade/confirm_label_en.png", CONFIRM_AREA)
        and green_share(frame, CONFIRM_AREA) >= MIN_GREEN_SHARE
    ):
        return DialogVerdict(False, "confirm_label")
    if not confirm_icon_ok(frame, resource):
        return DialogVerdict(False, "confirm_icon")
    if gem_anywhere(frame, DIALOG_GEM_AREA) >= GEM_LIMIT:
        return DialogVerdict(False, "gem")
    if not single_confirm(frame):
        return DialogVerdict(False, "blue_confirm")
    price = read_green_number(frame, PRICE_STRIP) or read_white_number(frame, FULL_PRICE_STRIP)
    if price is None or price <= 0:
        return DialogVerdict(False, "price_unreadable")
    if price > cost_cap:
        return DialogVerdict(False, "price_over_cap", price)
    if storage is None or price > storage:
        return DialogVerdict(False, "price_over_storage", price)
    return DialogVerdict(True, "", price)


# The coin of the confirm, cut from s5x_12 at (928, 643); searched within 3 pixels. The
# elixir drop and the dark elixir drop sit at the same place (17.12., e05).
COIN_SPOT = Region(925, 640, 46, 51)


def confirm_icon_ok(frame: Frame, resource: str) -> bool:
    """The confirm shows the icon of ``resource``. False, never an error, when the icon's
    template is missing (elixir until ``upgrade/confirm_drop.png`` is cut)."""
    if not confirm_icon_exists(resource):
        return False
    try:
        tpl = template(CONFIRM_ICONS[resource])
    except VisionError:
        return False
    if tpl.image.shape[0] > COIN_SPOT.h or tpl.image.shape[1] > COIN_SPOT.w:
        return False
    return _score(frame, tpl, COIN_SPOT, TEXT_MAX_DIFF)[0] >= TEXT_MIN_SCORE


def single_confirm(frame: Frame) -> bool:
    return blue_share(frame, DIALOG_FORBIDDEN["blue_confirm"]) < MAX_BLUE_SHARE
