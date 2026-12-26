"""What a screen of the clan war shows. Pure: no I/O besides templates, no input.

``war_look`` names the screen and reads a map. Unsure is always None or ``unknown``. The Battle
Day was seen on 25.12.2026, as "War Spectator" only: what the header says to somebody who is
in the war is not known, so "in the war" is never reported.
A template must be there in shape and in brightness: a window dims the map under it.
"""

from dataclasses import dataclass, field, replace
from enum import StrEnum
from functools import cache

import numpy as np

from cocbot import scaled
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region
from cocbot.vision import TEMPLATES_DIR, Template, difference, load_template, match_in_region
from cocbot.war_clock import time_left
from cocbot.war_layout import (
    ARROW,
    BASES,
    BATTLE,
    DESTRUCTION,
    DETAILS_TABS,
    DETAILS_X,
    FRAME,
    NUMBER_BEFORE,
    NUMBER_HALF,
    NUMBER_LEFT,
    NUMBER_RIGHT,
    OUR_STARS,
    PREPARATION,
    RETURN_HOME,
    SPECTATOR,
    STAR_HALF,
    STARS,
    TEMPLATE_DIR,
    VIEW_MAP,
    WAR_BUTTON,
    WAR_DETAILS,
    WAR_ENDED,
)
from cocbot.war_names import white_ink

MIN_SCORE = 0.9
MAX_DIFF = 18.0
# The war button is half transparent: over the sea of a village zoomed out it scored 0.921 and
# differed by 19.0 (26.12.2026). 33 other villages: 0.99 and more; anything else: below 0.5.
BUTTON_SCORE, BUTTON_DIFF = 0.85, 30.0
# Words of the header stand on half-transparent plates or on the map itself: lighter on the
# own map than on the enemy's (measured 0.93 and a difference of 31 at worst).
WORDS_SCORE = 0.87
WORDS_DIFF = 40.0
# A number against its own template: 0.90 and more in another war; against others: 0.81.
NUMBER_SCORE = 0.86
NUMBER_LEAD = 0.08
NUMBER_DIFF = 30.0
# Every glyph has a black outline (below 45); the bare map left of a number never got below 77.
OUTLINE = 60
OUTLINE_PIXELS = 3
# Stars on another piece of map: 0.84 and more, a difference of 22 at most.
STAR_SCORE = 0.78
STAR_DIFF = 32.0
# Our "0" stars on the other map: 0.96 and 13. "29" stars: 0.28.
ZERO_SCORE = 0.9
# The selected tab of the details looks different: two of the three others are enough.
MIN_TABS = 2


class WarScreen(StrEnum):
    # "Victory" with "View Map" (and, for those who may, "Start War!").
    RESULTS = "results"
    MAP_OWN = "map_own"
    MAP_ENEMY = "map_enemy"
    DETAILS = "details"


class WarPhase(StrEnum):
    PREPARATION = "preparation"
    BATTLE = "battle"
    ENDED = "ended"
    # The header says something no picture has shown yet.
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class EnemyBase:
    number: int
    # 0..3; None: no stars are drawn (Preparation Day, or a base nobody has attacked while our
    # clan has stars), or they are not certain.
    stars: int | None


@dataclass(frozen=True)
class WarLook:
    screen: WarScreen
    # The rest is only read on a map.
    phase: WarPhase | None = None
    # True: the header says "War Spectator", we are not in this war. None: the words were not
    # read, which never proves that we take part: no picture of such a war exists.
    spectator: bool | None = None
    # The enemy bases in view whose number was read; empty on the own map.
    bases: tuple[EnemyBase, ...] = ()
    # Seconds until this phase ends, as the header says; None: not read. It counts down, so two
    # looks at the same screen may differ in it.
    left_s: int | None = field(default=None, compare=False)


def _require(frame: Frame) -> Frame:
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.shape != (FRAME.height, FRAME.width, 3)
    ):
        raise VisionError(f"the war readers need a uint8 BGR frame of {FRAME}")
    return frame


@cache
def _template(name: str) -> Template:
    return load_template(TEMPLATES_DIR / TEMPLATE_DIR / f"{name}.png")


def _match(frame: Frame, name: str, region: Region) -> tuple[float, float, Point]:
    """(score, mean difference, middle) of the best place of ``name`` in ``region``."""
    tpl = _template(name)
    match = match_in_region(frame, tpl, region)
    height, width = tpl.image.shape[:2]
    at = match.location
    diff = difference(frame, tpl, match)
    return match.score, diff, Point(at.x + width // 2, at.y + height // 2)


def _found(
    frame: Frame, name: str, region: Region, score: float = MIN_SCORE, diff: float = MAX_DIFF
) -> Point | None:
    seen, off, middle = _match(frame, name, region)
    return middle if seen >= score and off <= diff else None


# --- the buttons ---------------------------------------------------------------------------
def war_button(frame: Frame) -> Point | None:
    """The crossed swords in the home village. That it IS the village is the caller's check."""
    return _found(_require(frame), "button_swords", WAR_BUTTON, BUTTON_SCORE, BUTTON_DIFF)


def return_home(frame: Frame) -> Point | None:
    return _found(_require(frame), "return_home", RETURN_HOME)


def view_map(frame: Frame) -> Point | None:
    """The green "View Map" of the result window."""
    if war_screen(frame) is not WarScreen.RESULTS:
        return None
    return _found(frame, "view_map", VIEW_MAP)


def to_enemy(frame: Frame) -> Point | None:
    """The arrow "Enemy" of the own map."""
    if war_screen(frame) is not WarScreen.MAP_OWN:
        return None
    return _found(frame, "to_enemy", ARROW)


def to_own(frame: Frame) -> Point | None:
    """The arrow "Home" of the enemy map."""
    if war_screen(frame) is not WarScreen.MAP_ENEMY:
        return None
    return _found(frame, "to_own", ARROW)


def details_x(frame: Frame) -> Point | None:
    """The red X of the War Details."""
    if war_screen(frame) is not WarScreen.DETAILS:
        return None
    return _found(frame, "details_x", DETAILS_X)


def war_details(frame: Frame) -> Point | None:
    """The button "War Details" of the own map."""
    if war_screen(frame) is not WarScreen.MAP_OWN:
        return None
    return _found(frame, "war_details", WAR_DETAILS)


# --- the screen ----------------------------------------------------------------------------
def war_screen(frame: Frame) -> WarScreen | None:
    _require(frame)
    if _found(frame, "details_x", DETAILS_X) is not None:
        tabs = sum(_found(frame, name, at) is not None for name, at in DETAILS_TABS.items())
        return WarScreen.DETAILS if tabs >= MIN_TABS else None
    if _found(frame, "return_home", RETURN_HOME) is None:
        return None
    if _found(frame, "view_map", VIEW_MAP) is not None:
        said = _found(frame, "destruction", DESTRUCTION, WORDS_SCORE, WORDS_DIFF)
        return WarScreen.RESULTS if said is not None else None
    if _found(frame, "war_details", WAR_DETAILS) is None:
        return None
    if _found(frame, "to_enemy", ARROW) is not None:
        return WarScreen.MAP_OWN
    if _found(frame, "to_own", ARROW) is not None:
        return WarScreen.MAP_ENEMY
    return None


def _phase(frame: Frame) -> WarPhase:
    words = {
        WarPhase.ENDED: ("war_ended", WAR_ENDED),
        WarPhase.PREPARATION: ("preparation", PREPARATION),
        # Against the words of the two others 0.42 at most.
        WarPhase.BATTLE: ("battle_day", BATTLE),
    }
    said = [
        phase
        for phase, (name, region) in words.items()
        if _found(frame, name, region, WORDS_SCORE, WORDS_DIFF) is not None
    ]
    return said[0] if len(said) == 1 else WarPhase.UNKNOWN


def _spectator(frame: Frame) -> bool | None:
    said = _found(frame, "spectator", SPECTATOR, WORDS_SCORE, WORDS_DIFF)
    return True if said is not None else None


# --- the bases -----------------------------------------------------------------------------
def _number_shown(frame: Frame, number: int, label: Point) -> bool:
    """Whether the label at ``label`` begins with ``number``, and with no other number."""
    area = Region(
        label.x - NUMBER_LEFT, label.y - NUMBER_HALF, NUMBER_LEFT - NUMBER_RIGHT, 2 * NUMBER_HALF
    )
    name = f"number_{number}"
    score, diff, middle = _match(frame, name, area)
    if score < NUMBER_SCORE or diff > NUMBER_DIFF:
        return False
    height, width = _template(name).image.shape[:2]
    left, top = middle.x - width // 2, middle.y - height // 2
    # In a scaled picture its own outline may reach the column beside it.
    clear = NUMBER_BEFORE - scaled.active()
    before = Region(left - NUMBER_BEFORE, top, clear, height).crop(frame)
    if int((before.max(axis=2) < OUTLINE).sum()) >= OUTLINE_PIXELS:
        return False  # the end of a longer number
    others = (_match(frame, f"number_{n}", area)[0] for n in BASES if n != number)
    return score - max(others) >= NUMBER_LEAD


def _star(frame: Frame, at: Point) -> bool | None:
    """True: earned (silver), False: not earned (black), None: no star is certain here."""
    area = Region(at.x - STAR_HALF, at.y - STAR_HALF, 2 * STAR_HALF, 2 * STAR_HALF)
    if _found(frame, "star_full", area, STAR_SCORE, STAR_DIFF) is not None:
        return True
    if _found(frame, "star_empty", area, STAR_SCORE, STAR_DIFF) is not None:
        return False
    return None


def _stars(frame: Frame, label: Point) -> int | None:
    seen = [_star(frame, Point(label.x + off.x, label.y + off.y)) for off in STARS]
    # They fill from the left: anything else was misread.
    if None in seen or seen != sorted(seen, reverse=True):  # type: ignore[type-var]
        return None
    return seen.count(True)


def _no_stars_yet(frame: Frame) -> bool:
    """Whether our clan's bar ends with "0" and nothing before it."""
    if _found(frame, "stars_none", OUR_STARS, ZERO_SCORE, WORDS_DIFF) is None:
        return False
    # A digit before it: "10" ends with the same 0.
    drawn = np.flatnonzero((white_ink(OUR_STARS.crop(frame)) >= 1).any(axis=0))
    return len(drawn) > 0 and int(drawn[-1] - drawn[0]) < 12


def _bases(frame: Frame) -> tuple[EnemyBase, ...]:
    return tuple(
        EnemyBase(number, _stars(frame, label))
        for number, label in BASES.items()
        if _number_shown(frame, number, label)
    )


def war_look(frame: Frame) -> WarLook | None:
    """The war screen of ``frame`` and what it says; None when it is none for certain."""
    screen = war_screen(frame)
    if screen is None:
        return None
    if screen not in (WarScreen.MAP_OWN, WarScreen.MAP_ENEMY):
        return WarLook(screen)
    phase = _phase(frame)
    bases = _bases(frame) if screen is WarScreen.MAP_ENEMY else ()
    if phase is WarPhase.BATTLE and bases and _no_stars_yet(frame):
        # Nobody has earned a star, so no base has lost one. The map draws none then.
        bases = tuple(replace(base, stars=base.stars or 0) for base in bases)
    counts = phase in (WarPhase.PREPARATION, WarPhase.BATTLE)
    return WarLook(screen, phase, _spectator(frame), bases, time_left(frame) if counts else None)
