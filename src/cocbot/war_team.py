"""The enemy team of a clan war: the list in the War Details and the panel of one base.

Pure: no I/O besides templates, no input. The list ("Enemy Team" > "Defenses") names every
enemy with number and stars; the panel is what a tap on a base of the enemy map opens. What is
not certain is None and is never guessed.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from functools import cache

import cv2
import numpy as np

from cocbot.counters import _digits_of, _Glyph, _glyphs, load_digit_templates
from cocbot.geometry import Frame, Point, Region
from cocbot.vision import TEMPLATES_DIR
from cocbot.war_layout import (
    ATTACKS_TAB,
    CLAN_NAMES,
    DEFENSES_TAB,
    DETAILS_TABS,
    ENEMY_TAB_ON,
    LAST_ROW_TOP,
    PANEL_ATTACK,
    PANEL_ATTACK_DAY,
    PANEL_EDGE,
    PANEL_LEFT,
    PANEL_RIGHT,
    PANEL_SIDES,
    PANEL_TITLE,
    ROW_LINE_FROM,
    ROW_LINE_LEN,
    ROW_LINE_X,
    ROW_NAME,
    ROW_NUMBER,
    ROW_PITCH,
    ROW_STARS,
    TEAM_VIEW,
)
from cocbot.war_look import WarScreen, _found, war_screen
from cocbot.war_names import compare_list_names, red_ink, white_ink

MAX_NUMBER = 50
# Every war has a multiple of five players a side.
TEAM_STEP = 5
# These bring the digits to the size of the counter templates.
LIST_SCALE, TITLE_SCALE = 0.73, 0.9
# Seen: 0.88 and more, 0.11 and more before the second digit.
DIGIT_SCORE, DIGIT_LEAD = 0.82, 0.07
# The two shades of a sub-tab differ by 27 in the mean.
TAB_DIFF = 12.0
# Two frames of a list that stands still, mean difference.
STILL_DIFF = 1.0


# --- numbers: "N." ---------------------------------------------------------------------------
@cache
def _digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


def _is_dot(glyph: _Glyph, digit: _Glyph) -> bool:
    level = abs(glyph.y + glyph.h - digit.y - digit.h) <= 1
    return level and max(glyph.w, glyph.h) <= 4 and 0 <= glyph.x - digit.x - digit.w <= 4


def _ordinal(ink: np.ndarray, scale: float, alone: bool) -> int | None:
    """The number at the start of ``ink``, closed by its dot (no digit can be missing behind
    it); ``alone``: nothing may follow the dot."""
    grey = (255 * ink).astype(np.uint8)
    grey = cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    glyphs = [
        glyph
        for glyph in _glyphs(cv2.merge([grey, grey, grey]))
        if glyph.w >= 2 and glyph.area >= 4
    ]
    for count in (1, 2):
        if len(glyphs) <= count or not _is_dot(glyphs[count], glyphs[count - 1]):
            continue
        number = glyphs[:count]
        if any(glyph.edge for glyph in number) or (alone and len(glyphs) > count + 1):
            return None
        if count == 2 and not 0 <= number[1].x - number[0].x - number[0].w <= 4:
            return None
        # The ink holds glyphs only: the black shadow every digit must have is not in it.
        number = [replace(glyph, shadow=glyph.w) for glyph in number]
        text = _digits_of(number, _digits(), DIGIT_SCORE, DIGIT_LEAD)
        if text is None or text[0] == "0" or int(text) > MAX_NUMBER:
            return None
        return int(text)
    return None


# --- the list --------------------------------------------------------------------------------
class TeamTab(StrEnum):
    ATTACKS = "attacks"
    DEFENSES = "defenses"


@dataclass(frozen=True)
class TeamRow:
    number: int
    # 0..3; None: not certain.
    stars: int | None
    # Upper edge of the row in the frame.
    top: int = field(compare=False)
    # The name as a picture, without the badge behind it (``war_names``).
    name: Frame = field(compare=False, repr=False)


@dataclass(frozen=True)
class TeamPage:
    """One view of the scrolled list."""

    rows: tuple[TeamRow, ...]
    # Rows in full view whose number was not read, or does not follow the row above.
    unread: int
    # The last row stands where the last row of the whole list stands.
    at_end: bool
    # The list window in grey, to tell whether a swipe moved it.
    view: Frame = field(compare=False, repr=False)


@dataclass(frozen=True)
class TeamList:
    rows: tuple[TeamRow, ...]
    # Every enemy is there, once. Only then may the list be offered as the whole team.
    complete: bool
    # Why not: "empty", "unread", "conflict", "gap", "not_at_end" or "size".
    missing: str = ""


def team_tab(frame: Frame) -> TeamTab | None:
    """The sub-tab shown under "Enemy Team"; None on every other screen and tab."""
    if war_screen(frame) is not WarScreen.DETAILS:
        return None
    if _found(frame, "team_tab_on", ENEMY_TAB_ON) is None:
        return None

    def shown(name: str, region: Region) -> bool:
        return _found(frame, name, region, diff=TAB_DIFF) is not None

    attacks = shown("team_attacks_on", ATTACKS_TAB) and shown("team_defenses_off", DEFENSES_TAB)
    defenses = shown("team_attacks_off", ATTACKS_TAB) and shown("team_defenses_on", DEFENSES_TAB)
    if attacks == defenses:
        return None
    return TeamTab.ATTACKS if attacks else TeamTab.DEFENSES


def enemy_team_button(frame: Frame) -> Point | None:
    """The tab "Enemy Team" of the War Details while another tab is open."""
    if war_screen(frame) is not WarScreen.DETAILS:
        return None
    return _found(frame, "tab_enemy_team", DETAILS_TABS["tab_enemy_team"])


def defenses_button(frame: Frame) -> Point | None:
    """The sub-tab "Defenses" while "Attacks" is shown."""
    if team_tab(frame) is not TeamTab.ATTACKS:
        return None
    return _found(frame, "team_defenses_off", DEFENSES_TAB, diff=TAB_DIFF)


def _row_lines(frame: Frame) -> list[tuple[int, int]]:
    """(first y, length) of the dark line of every row, also of rows cut by the window."""
    top, bottom = TEAM_VIEW.y, TEAM_VIEW.y + TEAM_VIEW.h
    light = frame[top:bottom].min(axis=2).astype(int)
    left, line, right = light[:, ROW_LINE_X - 5], light[:, ROW_LINE_X], light[:, ROW_LINE_X + 6]
    # The clan info above the rows is dark, a row is not.
    drawn = (left >= 170) & (left - line >= 12) & (right - line >= 12)
    lines: list[tuple[int, int]] = []
    for y in np.flatnonzero(drawn).tolist():
        if lines and y - lines[-1][0] - lines[-1][1] <= 3:
            lines[-1] = (lines[-1][0], y - lines[-1][0] + 1)
        else:
            lines.append((y, 1))
    return [(top + y, length) for y, length in lines if length >= 4]


def _at(row: Region, top: int) -> Region:
    return Region(row.x, top + row.y, row.w, row.h)


def _star(crop: Frame) -> bool | None:
    """Earned: white in a black outline. Missing: plain grey, no outline."""
    dark = int((crop.min(axis=2) < 90).sum())
    white = int((crop.min(axis=2) >= 243).sum())
    grey = int(cv2.inRange(crop, (95, 95, 95), (155, 155, 155)).sum() // 255)
    if dark >= 45 and white >= 6:
        return True
    if dark <= 3 and grey >= 110:
        return False
    return None


def _row_stars(frame: Frame, top: int) -> int | None:
    seen = [_star(_at(place, top).crop(frame)) for place in ROW_STARS]
    if seen not in ([False] * 3, [True, False, False], [True, True, False], [True] * 3):
        return None
    return seen.count(True)


def _name(frame: Frame, top: int) -> Frame:
    """The name of a row; the green badge behind it is painted over."""
    crop = _at(ROW_NAME, top).crop(frame).copy()
    blue, green, red = cv2.split(crop.astype(np.int16))
    columns = ((green - np.maximum(blue, red)) >= 40).sum(axis=0) >= 5
    edges = np.flatnonzero(columns)
    if len(edges):
        # The last run of green columns; the badge has a white rim and a tip on its left.
        gaps = np.flatnonzero(np.diff(edges) > 6)
        first = int(edges[gaps[-1] + 1] if len(gaps) else edges[0])
        left = max(first - 9, 0)
        crop[:, left:] = crop[:, -1:]
    return crop


def team_page(frame: Frame) -> TeamPage | None:
    """The rows in view; None unless the "Defenses" of the enemy team are shown.

    A row cut by the window is not read: it comes with the next swipe.
    """
    if team_tab(frame) is not TeamTab.DEFENSES:
        return None
    rows: list[TeamRow] = []
    unread = 0
    lines = _row_lines(frame)
    for y, length in lines:
        if length < ROW_LINE_LEN - 2:
            continue
        top = y - ROW_LINE_FROM
        number = _ordinal(white_ink(_at(ROW_NUMBER, top).crop(frame)), LIST_SCALE, alone=True)
        if number is None:
            unread += 1
            continue
        if rows and round((top - rows[-1].top) / ROW_PITCH) != number - rows[-1].number:
            unread += 1
            continue
        rows.append(TeamRow(number, _row_stars(frame, top), top, _name(frame, top)))
    last = lines[-1][0] - ROW_LINE_FROM if lines else 0
    view = cv2.cvtColor(np.ascontiguousarray(TEAM_VIEW.crop(frame)), cv2.COLOR_BGR2GRAY)
    at_end = LAST_ROW_TOP[0] - 4 <= last <= LAST_ROW_TOP[1] + 4
    return TeamPage(tuple(rows), unread, at_end, view)


def same_page(first: TeamPage, second: TeamPage) -> bool:
    """Whether the list stood still between the two."""
    still = float(cv2.absdiff(first.view, second.view).mean()) <= STILL_DIFF
    return still and first.rows == second.rows


def merge_pages(pages: Sequence[TeamPage]) -> TeamList:
    """All pages, from the top of the list down, as one list.

    It is complete only when the numbers run from 1 without a gap, every row was read, and
    the last page was there twice: once more after a further swipe.
    """
    rows: dict[int, TeamRow] = {}
    disputed: set[int] = set()
    conflict = False
    for page in pages:
        for row in page.rows:
            known = rows.get(row.number)
            if known is None:
                rows[row.number] = row
                continue
            # Two pictures without anything to compare do not contradict the number.
            conflict = conflict or compare_list_names(known.name, row.name) is False
            if known.stars is None:
                rows[row.number] = row
            elif row.stars not in (None, known.stars):
                disputed.add(row.number)
    # One reading may fail; two that contradict each other prove nothing.
    for number in disputed:
        rows[number] = replace(rows[number], stars=None)
    found = tuple(rows[number] for number in sorted(rows))
    if not found:
        missing = "empty"
    elif any(page.unread for page in pages):
        missing = "unread"
    elif conflict:
        missing = "conflict"
    elif [row.number for row in found] != list(range(1, len(found) + 1)):
        missing = "gap"
    elif len(pages) < 2 or not pages[-1].at_end or not same_page(pages[-2], pages[-1]):
        missing = "not_at_end"
    elif len(found) % TEAM_STEP:
        missing = "size"
    else:
        missing = ""
    return TeamList(found, not missing, missing)


# --- the panel of a base ------------------------------------------------------------------------
class AttackButton(StrEnum):
    # Grey, as after the war or for a "War Spectator" on the Battle Day: it does nothing.
    INACTIVE = "inactive"
    # Anything else, also no button at all. The active button was never seen.
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class WarPanel:
    # The number before the name; None: not certain.
    number: int | None
    # Number and name as a picture (``war_names.same_title``).
    title: Frame = field(compare=False, repr=False)
    attack: AttackButton
    # The middle of the arrows to the base before and after; None: not there.
    left: Point | None
    right: Point | None


def _panel_edge(frame: Frame) -> int | None:
    band = PANEL_EDGE.crop(frame).min(axis=2)
    light = np.flatnonzero(np.percentile(band, 10, axis=1) >= 170)
    if not len(light):
        return None
    top = PANEL_EDGE.y + int(light[0])
    # Both sides go down from it.
    for x in PANEL_SIDES:
        side = frame[top + 30 : top + 90, x - 1 : x + 2].min(axis=2).max(axis=1)
        if float(np.percentile(side, 20)) < 170:
            return None
    return top


def war_panel(frame: Frame) -> WarPanel | None:
    """The panel of a tapped base on the enemy map; None when none is open."""
    if war_screen(frame) is not WarScreen.MAP_ENEMY:
        return None
    top = _panel_edge(frame)
    if top is None:
        return None
    left = _found(frame, "panel_left", PANEL_LEFT)
    right = _found(frame, "panel_right", PANEL_RIGHT)
    if left is None and right is None:
        return None
    title = _at(PANEL_TITLE, top).crop(frame).copy()
    grey = (
        _found(frame, "attack_inactive", PANEL_ATTACK) is not None
        or _found(frame, "attack_grey_day", PANEL_ATTACK_DAY) is not None
    )
    attack = AttackButton.INACTIVE if grey else AttackButton.UNKNOWN
    return WarPanel(_ordinal(red_ink(title), TITLE_SCALE, alone=False), title, attack, left, right)


def title_name(title: Frame) -> Frame | None:
    """The part of a panel title behind "N.", for ``war_names.list_title_likeness``."""
    drawn = np.flatnonzero((red_ink(title) >= 0.5).any(axis=0))
    gaps = np.flatnonzero(np.diff(drawn) >= 6)
    if not len(gaps):
        return None
    return title[:, int(drawn[gaps[0] + 1]) - 2 :]


# --- which war ----------------------------------------------------------------------------------
def clan_names(frame: Frame) -> tuple[Frame, Frame] | None:
    """Our clan's name and theirs, as pictures (``war_names.same_war``); None off the maps."""
    if war_screen(frame) not in (WarScreen.MAP_OWN, WarScreen.MAP_ENEMY):
        return None
    ours, theirs = (region.crop(frame).copy() for region in CLAN_NAMES)
    return ours, theirs
