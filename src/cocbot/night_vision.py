"""What the night village and its windows show. Pure: no I/O besides templates, no input.

Everything is compared as it is at full brightness (``MAX_DIFF``): a window dims what lies
under it, and the green of a button that is not lit does not pass. Unsure is always None.
"""

from dataclasses import dataclass
from functools import cache

import numpy as np

from cocbot import scaled
from cocbot.counters import load_digit_templates, read_number
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region
from cocbot.glyphs import read_fraction
from cocbot.night_layout import (
    BAR_TITLE,
    BONUS_OKAY,
    BOOST_GO,
    BOOST_GO_POINT,
    BUILDERS,
    BUILDERS_TAB,
    CART_COLLECT,
    CART_COLLECT_POINT,
    CHANGE_TITLE,
    COUNTER_ICONS,
    COUNTERS,
    DEFENDER,
    FRAME,
    FREE_BOOST_WORDS,
    FREE_BOOST_WORDS_WIDE,
    HEADER,
    HERO_TITLE,
    ICON_TOLERANCE,
    LAB,
    LAB_TAB,
    PANEL_SHIFT,
    POTION_X,
    RESULT_STARS,
    RETURN_HOME,
    SEARCH_CANCEL,
    STAR_ICON,
    STARS,
    TEMPLATE_DIR,
    X_ARMY,
    X_BOOST,
    X_CART,
    X_DIALOG,
    X_START,
    X_TROOP,
)
from cocbot.state import Resources, Screen
from cocbot.vision import TEMPLATES_DIR, Template, difference, load_template, match_in_region

MIN_SCORE = 0.9
MAX_DIFF = 18.0
HEADER_SCORE = 0.85
# Words of the bar stand on scenery: only the shape counts, and a looser difference.
WORDS_SCORE = 0.8
WORDS_DIFF = 40.0
# Share of a button's plate that must be the lit green.
BUTTON_GREEN = 0.35
STAR_GOAL = 9
STAR_SCALE = 0.85
STAR_WHITE, STAR_SHARE = 200, 0.2
TAB_SCALE = 1.1


@dataclass(frozen=True)
class CartWindow:
    # None: the button is not green (nothing in the cart).
    collect: Point | None
    close: Point


@dataclass(frozen=True)
class ClockBar:
    free_boost: Point | None


@dataclass(frozen=True)
class NightResultSeen:
    # 0..6; None when a star has neither the gold nor the silver of the pictures.
    stars: int | None
    button: Point


def require(frame: Frame) -> Frame:
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.shape != (FRAME.height, FRAME.width, 3)
    ):
        raise VisionError(f"the night readers need a uint8 BGR frame of {FRAME}")
    return frame


@cache
def template(name: str) -> Template:
    return load_template(TEMPLATES_DIR / TEMPLATE_DIR / f"{name}.png")


@cache
def digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


def found(
    frame: Frame,
    name: str,
    region: Region,
    min_score: float = MIN_SCORE,
    max_diff: float = MAX_DIFF,
) -> Point | None:
    """The middle of the template ``name`` in ``region`` when it is there and lit."""
    tpl = template(name)
    match = match_in_region(frame, tpl, region)
    if match.score < min_score:
        return None
    height, width = tpl.image.shape[:2]
    at = match.location
    if difference(frame, tpl, match) > max_diff:
        return None
    return Point(at.x + width // 2, at.y + height // 2)


def around(point: Point, half: int) -> Region:
    return Region(point.x - half, point.y - half, 2 * half, 2 * half)


def green_button(frame: Frame, region: Region) -> bool:
    """The plate in ``region`` is the lit green of the game's buttons."""
    pixels = region.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    lit = (green >= 190) & (green >= red + 25) & (green >= blue + 70)
    return float(lit.mean()) >= BUTTON_GREEN


# --- the village -------------------------------------------------------------------------
def night_village_shown(frame: Frame) -> bool:
    """The lit HUD of the night village: nothing lies over it."""
    require(frame)
    return (
        found(frame, "battle_axes", Region(18, 628, 112, 86), 0.8, 22) is not None
        and found(frame, "lab_icon", Region(1134, 572, 42, 32), 0.8, 25) is not None
    )


def night_resources(frame: Frame, *, panel_open: bool = False) -> Resources:
    """Gold, elixir and gems of the night village (its own storages, not those at home)."""
    require(frame)
    shift = PANEL_SHIFT if panel_open else 0
    values: dict[str, int | None] = {}
    for name, strip in COUNTERS.items():
        probe, color = COUNTER_ICONS[name]
        icon = Region(probe.x + shift, probe.y, probe.w, probe.h).crop(frame).reshape(-1, 3)
        near = np.abs(np.median(icon, axis=0) - np.array(color)).max() <= ICON_TOLERANCE
        crop = Region(strip.x + shift, strip.y, strip.w, strip.h).crop(frame)
        values[name] = read_number(np.ascontiguousarray(crop), digits()) if near else None
    return Resources(gold=values["gold"], elixir=values["elixir"], gems=values["gems"])


def star_counter(frame: Frame) -> tuple[int, int] | None:
    """ "1/9" of the star bonus; None when unsure or when the bonus of the day is earned."""
    stars = read_fraction(require(frame), STARS, STAR_SCALE, most=STAR_GOAL)
    return stars if stars is not None and stars[1] == STAR_GOAL else None


def star_counter_gone(frame: Frame) -> bool:
    """The village is lit and the white star of the counter is not there: the bonus of the
    day is earned (23.12.2026). A counter whose digits were not read still has its star."""
    if not night_village_shown(frame):
        return False
    white = STAR_ICON.crop(frame).min(axis=2) >= STAR_WHITE
    return float(white.mean()) < STAR_SHARE


def builders_free(frame: Frame, *, panel_open: bool = False) -> tuple[int, int] | None:
    if panel_open:
        return read_fraction(require(frame), BUILDERS_TAB, TAB_SCALE)
    return read_fraction(require(frame), BUILDERS)


def lab_free(frame: Frame, *, panel_open: bool = False) -> tuple[int, int] | None:
    if panel_open:
        return read_fraction(require(frame), LAB_TAB, TAB_SCALE)
    return read_fraction(require(frame), LAB)


# --- the windows -------------------------------------------------------------------------
def cart_window(frame: Frame) -> CartWindow | None:
    require(frame)
    if found(frame, "cart_title", Region(488, 55, 226, 50)) is None:
        return None
    close = found(frame, "cart_x", around(X_CART, 30))
    if close is None:
        return None
    word = found(frame, "cart_collect", CART_COLLECT)
    ready = word is not None and green_button(frame, CART_COLLECT)
    return CartWindow(CART_COLLECT_POINT if ready else None, close)


def clock_bar(frame: Frame) -> ClockBar | None:
    """The bar of the selected clock tower. ``free_boost`` only from its own words."""
    require(frame)
    if found(frame, "clock_title", BAR_TITLE, WORDS_SCORE, WORDS_DIFF) is None:
        return None
    region = FREE_BOOST_WORDS_WIDE if scaled.wide() else FREE_BOOST_WORDS
    return ClockBar(found(frame, "free_boost", region, WORDS_SCORE, WORDS_DIFF))


def boost_dialog(frame: Frame) -> Point | None:
    """The green "Boost" of the window titled "Free Boost!"."""
    require(frame)
    if found(frame, "boost_title", Region(488, 192, 212, 46)) is None:
        return None
    if found(frame, "boost_go", BOOST_GO) is None or not green_button(frame, BOOST_GO):
        return None
    return BOOST_GO_POINT


def start_window(frame: Frame) -> Point | None:
    """The X of the "Start Attack" window."""
    if found(require(frame), "start_title", Region(470, 128, 292, 52)) is None:
        return None
    return found(frame, "start_x", around(X_START, 30))


def army_window(frame: Frame) -> Point | None:
    """The X of "Choose Army"."""
    if found(require(frame), "army_title", Region(474, 134, 250, 50)) is None:
        return None
    return found(frame, "army_x", around(X_ARMY, 27))


def search_page(frame: Frame) -> Point | None:
    """The "Cancel" of the clouds "Searching for opponents...": the words and the button."""
    if found(require(frame), "search_text", Region(396, 417, 406, 51)) is None:
        return None
    if found(frame, "search_cancel", Region(546, 582, 106, 50)) is None:
        return None
    return SEARCH_CANCEL


def change_window(frame: Frame) -> bool:
    """The window "Change Troops" or "Change Heroes" lies over the troop bar of a battle."""
    troops = found(require(frame), "change_title", CHANGE_TITLE) is not None
    return troops or hero_window(frame)


def boost_window(frame: Frame) -> bool:
    """ "Boost Troops and Spells?" lies over the battle: the X of that kind of question."""
    return not scaled.wide() and found(require(frame), "potion_x", around(POTION_X, 30)) is not None


def hero_window(frame: Frame) -> bool:
    return found(require(frame), "change_hero_title", HERO_TITLE) is not None


def upgrade_window(frame: Frame) -> Point | None:
    """The X of "Upgrade to level N?"."""
    if found(require(frame), "dialog_title", Region(340, 78, 470, 48)) is None:
        return None
    return found(frame, "dialog_x", around(X_DIALOG, 33))


def troop_window(frame: Frame) -> Point | None:
    """The X of "Upgrade to level N?" of a troop: the wider window with the arrow back."""
    if found(require(frame), "troop_title", Region(420, 28, 360, 50)) is None:
        return None
    if found(frame, "troop_back", Region(164, 24, 68, 60)) is None:
        return None
    return found(frame, "troop_x", around(X_TROOP, 30))


def units_window(frame: Frame) -> Point | None:
    """The X of "Upgrade Units", which the game shows after a troop was paid. The green
    button on it costs gems: nothing but the X is ever tapped here."""
    if found(require(frame), "units_title", Region(460, 28, 270, 50)) is None:
        return None
    return found(frame, "troop_x", around(X_TROOP, 30))


def boost_close(frame: Frame) -> Point | None:
    if found(require(frame), "boost_title", Region(488, 192, 212, 46)) is None:
        return None
    return found(frame, "boost_x", around(X_BOOST, 31))


def battle_phase(frame: Frame) -> Screen | None:
    """NIGHT_SCOUT or NIGHT_BATTLE by the header, much quicker than the classifier. None is
    no proof of anything: the header blinks in the last seconds."""
    require(frame)
    if found(frame, "defender", DEFENDER, HEADER_SCORE, 255) is None:
        return None
    if found(frame, "starts_in", HEADER, HEADER_SCORE, 255) is not None:
        return Screen.NIGHT_SCOUT
    if found(frame, "ends_in", HEADER, HEADER_SCORE, 255) is not None:
        return Screen.NIGHT_BATTLE
    return None


def _star(frame: Frame, at: Point) -> int | None:
    """0, 1 (gold: a star of the first stage) or 4 (silver: of the second)."""
    blue, _, red = np.median(around(at, 6).crop(frame).reshape(-1, 3), axis=0)
    if red >= 200 and blue <= 110:
        return 1
    if blue >= 210 and red >= 160:
        return 4
    return 0 if max(blue, red) <= 120 else None


def result_screen(frame: Frame) -> NightResultSeen | None:
    require(frame)
    if found(frame, "result_damage", Region(502, 266, 196, 44), 0.85, 30) is None:
        return None
    if found(frame, "result_home", Region(530, 594, 140, 76)) is None:
        return None
    seen = [_star(frame, at) for at in RESULT_STARS]
    if any(star is None for star in seen):
        return NightResultSeen(None, RETURN_HOME)
    silver, gold = seen.count(4), seen.count(1)
    return NightResultSeen(3 + silver if silver else gold, RETURN_HOME)


def star_bonus_okay(frame: Frame) -> Point | None:
    require(frame)
    if found(frame, "bonus_title", Region(458, 134, 284, 54)) is None:
        return None
    if found(frame, "bonus_okay", Region(540, 548, 120, 52)) is None:
        return None
    return BONUS_OKAY
