"""Which kind of screen a 16:9 picture shows, told in a few milliseconds.

Before the frame can be drawn (``wide_view``) its layout has to be known, and nothing of an
earlier picture is trusted: a window may have opened, a battle may have begun. Each kind of
screen has a mark that is always drawn at one place at one size: the red X of a window, the
Build button, the red button of a battle. The marks are the templates the bot has anyway, cut
from 16:10 pictures. A mark counts as lit only as bright as its template: under a window
everything is drawn at half the brightness.

What no mark tells gets the plain middle of the picture (``WINDOW``).
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from cocbot import wide_layouts as at
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Region
from cocbot.images import read_image
from cocbot.wide_layouts import Layout, Part

_TEMPLATES = Path(__file__).parent / "assets" / "templates"
# As bright as the template (a dark hour of the game: 0.88) and dimmed by a window (0.5).
_LIT = (0.8, 1.25)
_DIM = (0.35, 0.65)


def warp(picture: Frame, part: Part, how: int = cv2.INTER_CUBIC) -> Frame:
    """What ``part`` shows of ``picture``, in one step from the captured pixels."""
    unit = picture.shape[0] / at.FRAME.height
    wide = picture.shape[1] / unit
    (kx, tx), (ky, ty) = part.x(wide), part.y(wide)
    box = part.box
    move = np.float32(
        [
            [kx * unit, 0, (kx * (box.x + 0.5) + tx) * unit - 0.5],
            [0, ky * unit, (ky * (box.y + 0.5) + ty) * unit - 0.5],
        ]
    )
    # A picture smaller than the frame or hardly larger: cubic is the sharpest way.
    return cv2.warpAffine(
        picture,
        move,
        (box.w, box.h),
        flags=how | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_CONSTANT,
    )


@dataclass(frozen=True)
class Mark:
    files: tuple[str, ...]
    part: Part
    score: float = 0.8
    light: tuple[float, float] = _LIT


def _mark(
    files: str | tuple[str, ...],
    box: tuple[int, int, int, int],
    like: Part,
    score: float = 0.8,
) -> Mark:
    files = (files,) if isinstance(files, str) else files
    return Mark(
        files,
        Part(Region(*box), like.side, like.scale, like.hold, like.dx, like.dy),
        score,
    )


_LEFT = Part(at.ALL, "L")
_RIGHT = Part(at.ALL, "R", dx=0.3)
_MIDDLE = Part(at.ALL, "C", dx=0.4)
_PANEL = Part(at.ALL, "R", at.PANEL, dx=0.45)
_PANEL_FOOT = Part(at.ALL, "R", at.PANEL, "B", dx=0.45)

# The box of each mark: its place on a 16:10 picture and a few pixels around it.
HAMMER = _mark("village/build_hammer.png", (1084, 632, 90, 80), _RIGHT)
# "Battle" of the home village, only looked for under a window (``village_behind``).
BATTLE = _mark(
    ("village/attack_sword.png", "village/attack_chest.png", "village/attack_cards.png"),
    (26, 630, 100, 86),
    _LEFT,
    0.75,
)
AXES = _mark("night/battle_axes.png", (26, 636, 96, 68), _LEFT)
# Words over the map: what lies between the letters may be brighter than on the template.
CLOCK_TOWER = replace(
    _mark("night/clock_title.png", (420, 512, 230, 50), _MIDDLE, 0.7), light=(0.8, 1.5)
)
PANEL_X = _mark("menu/close_x.png", (1158, 8, 38, 38), _PANEL)
NIGHT_LAB = _mark("night/tab_lab.png", (1078, 666, 48, 46), _PANEL_FOOT, 0.7)
SWORDS = _mark("attack/tab_swords.png", (8, 28, 50, 50), _LEFT)
ARMY_X = _mark("attack/army_close_x.png", (1084, 105, 44, 44), at.ARMY_WINDOW.base)
BAG_X = _mark("items/close_x.png", (1112, 114, 44, 44), at.BACKPACK.base)
START_X = _mark("night/start_x.png", (1020, 126, 48, 48), at.NIGHT_START.base)
NIGHT_ARMY_X = _mark("night/army_x.png", (1022, 131, 42, 42), at.NIGHT_ARMY.base)
NEXT = _mark("attack/next_magnifier.png", (1018, 534, 62, 72), _RIGHT)
# The red button, 31 pixels higher at night.
RED = ("attack/end_battle_en.png", "battle/surrender_en.png")
BATTLE_RED = _mark(RED, (14, 570, 134, 42), _LEFT)
HOME_BUTTON = _mark(
    ("battle/return_home_en.png", "battle/claim_reward_en.png"),
    (515, 605, 175, 70),
    at.RESULT.base,
    0.75,
)
# "Return Home" with a villager; that of the war is drawn a little differently (0.79). The
# clouds of the search for an opponent have the same button: they get this layout too, which
# shows their words in the middle just as well (the screen is told by its words).
ATTACKED_HOME = _mark(
    ("dialog/attacked_home_wide_en.png", "dialog/attacked_home_en.png"),
    (21, 621, 108, 114),
    _LEFT,
    0.87,
)
# Its font may be drawn a little larger or smaller: 0.62 when 2.4 % off, 0.26 on other screens.
WELCOME_TITLE = _mark("dialog/welcome_title_en.png", (380, 72, 440, 56), at.WELCOME.parts[0], 0.6)
WELCOME_OKAY = _mark("dialog/welcome_okay_en.png", (572, 588, 84, 54), at.WELCOME.base, 0.85)
NIGHT_DAMAGE = _mark("night/result_damage.png", (502, 266, 196, 44), at.NIGHT_RESULT.base, 0.6)
DEFENDER = _mark("night/defender.png", (50, 9, 78, 26), _LEFT, 0.75)
ENEMY_ARROW = _mark("war/to_enemy.png", (1084, 330, 76, 94), _RIGHT, 0.6)
OWN_ARROW = _mark("war/to_own.png", (1084, 330, 76, 94), _RIGHT, 0.6)
VIEW_MAP = _mark("war/view_map.png", (535, 640, 130, 46), _MIDDLE)
PASS_X = _mark("rewards/close_x.png", (1130, 17, 56, 56), _RIGHT)
# White words over the sky of the season: the X is the better half of the proof.
PASS_WORDS = replace(
    _mark("rewards/pass_rewards.png", (548, 12, 140, 62), _RIGHT, 0.5), light=(0.5, 2.0)
)
# Down to the lowest of the three, that of the dark elixir.
MAX = _mark("account/max_en.png", (860, 45, 115, 126), _RIGHT)
USE = _mark("items/treat_use.png", (500, 515, 690, 60), _RIGHT)

# The dark box every plain message of the game is written on, whatever lies below it.
_PADS = tuple(Part(Region(*box), "C", dx=0.4) for box in ((352, 312, 16, 128), (834, 312, 14, 128)))
_PAD_COLOR, _PAD_NEAR, _PAD_SHARE = (30, 28, 25), 8, 0.95
# The brown ground of a filter window of the panel, above and beside its buttons: it has no X.
_FILTER = at.MENU_FILTER.parts[-1]
_FILTER_PADS = tuple(
    Part(Region(*box), _FILTER.side, dx=_FILTER.dx, dy=_FILTER.dy)
    for box in ((690, 80, 175, 18), (380, 112, 10, 118), (866, 112, 8, 118))
)
_FILTER_COLOR, _FILTER_NEAR = (62, 92, 127), 14


@cache
def _template(name: str) -> Frame:
    image = read_image(_TEMPLATES / name)
    if image is None:
        raise VisionError(f"cannot read template {_TEMPLATES / name}")
    return image


def seen(picture: Frame, mark: Mark) -> tuple[float, float]:
    """(how well the mark fits, how bright it is by the brightness of its template)"""
    area = warp(picture, mark.part, cv2.INTER_LINEAR)
    best, light = 0.0, 0.0
    for name in mark.files:
        image = _template(name)
        result = cv2.matchTemplate(area, image, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(np.nan_to_num(result, posinf=0.0, neginf=0.0))
        if score > best:
            found = area[y : y + image.shape[0], x : x + image.shape[1]]
            best, light = float(score), float(found.mean()) / float(image.mean())
    return best, light


def _plain(picture: Frame, pads: tuple[Part, ...], color: tuple[int, ...], near: int) -> bool:
    low = tuple(max(c - near, 0) for c in color)
    high = tuple(c + near for c in color)
    return all(
        float(np.count_nonzero(cv2.inRange(warp(picture, pad), low, high)))
        >= _PAD_SHARE * pad.box.w * pad.box.h
        for pad in pads
    )


def message(picture: Frame) -> bool:
    """Whether a plain message lies over the game."""
    return _plain(picture, _PADS, _PAD_COLOR, _PAD_NEAR)


def filter_window(picture: Frame) -> bool:
    """Whether the filter of the panel is open: the only window that hangs on the panel. Every
    other one (a question, "Upgrade Locked", notifications) lies in the middle."""
    return _plain(picture, _FILTER_PADS, _FILTER_COLOR, _FILTER_NEAR)


def village_behind(picture: Frame) -> bool:
    """Whether the home village lies dimmed behind what the picture shows. No window reaches
    the buttons at the edges of a 16:9 screen."""
    for mark in (HAMMER, BATTLE):
        score, brightness = seen(picture, mark)
        if score < mark.score or not _DIM[0] <= brightness <= _DIM[1]:
            return False
    return True


def pick(picture: Frame) -> Layout:
    """The layout for ``picture``. Windows are asked for before what lies below them."""
    looks: dict[Mark, tuple[float, float]] = {}

    def shown(mark: Mark, light: tuple[float, float]) -> bool:
        if mark not in looks:
            looks[mark] = seen(picture, mark)
        score, brightness = looks[mark]
        return score >= mark.score and light[0] <= brightness <= light[1]

    if message(picture):
        return at.WINDOW
    layout = _decide(lambda mark: shown(mark, mark.light))
    if layout is at.WINDOW and shown(PANEL_X, _DIM):
        if filter_window(picture):
            return at.MENU_FILTER
        if shown(NIGHT_LAB, _DIM):
            return at.NIGHT_OFFER
    return layout


def _decide(lit: Callable[[Mark], bool]) -> Layout:
    if lit(HAMMER):
        if lit(AXES):
            return at.NIGHT_CLOCK if lit(CLOCK_TOWER) else at.NIGHT_VILLAGE
        return at.STORAGE_TIP if lit(MAX) else at.TREATS if lit(USE) else at.VILLAGE
    if lit(PANEL_X):
        return at.NIGHT_MENU if lit(NIGHT_LAB) else at.MENU
    if lit(BATTLE_RED) or lit(NEXT):
        return at.BATTLE
    for mark, layout in (
        (SWORDS, at.ATTACK_MENU),
        (ARMY_X, at.ARMY_WINDOW),
        (BAG_X, at.BACKPACK),
        (START_X, at.NIGHT_START),
        (NIGHT_ARMY_X, at.NIGHT_ARMY),
    ):
        if lit(mark):
            return layout
    if lit(DEFENDER):
        return at.NIGHT_RESULT if lit(NIGHT_DAMAGE) else at.NIGHT_BATTLE
    if lit(HOME_BUTTON):
        return at.RESULT
    if lit(ENEMY_ARROW) or lit(OWN_ARROW):
        return at.WAR_MAP
    if lit(VIEW_MAP):
        return at.WAR_RESULTS
    if lit(PASS_X) and lit(PASS_WORDS):
        return at.SEASON_PASS
    if lit(WELCOME_OKAY) and lit(WELCOME_TITLE):
        return at.WELCOME
    return at.ATTACKED if lit(ATTACKED_HOME) else at.WINDOW
