"""The scout view of a clan war (1200x750): its buttons and the number of the base shown.

The view was captured on 25.12.2026 for 18 bases. Its number stands as "8/15" at the bottom, and
the buttons stood still on all of them. "Attack!" (grey for a spectator) fills the bottom middle
of an enemy's view: ``ATTACK`` is never tapped, and "Scout" of a base panel is tapped where that
button is not, because a tap that arrives late meets the view behind it. Pictures are built by
``scripts/build_scout_looks.py``. Reads frames, sends nothing.
"""

from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np
import numpy.typing as npt

from cocbot import profile_layout, profile_units
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region
from cocbot.images import read_image
from cocbot.vision import TEMPLATES_DIR, difference, load_template, match_in_region
from cocbot.war_look import WarPhase, war_look

FOLDER = TEMPLATES_DIR / "war_scout"
MIN_SCORE, MAX_DIFF = 0.9, 25.0

WAR_MAP = Region(20, 628, 108, 106)
ARROW_LEFT, ARROW_RIGHT = Region(400, 636, 64, 84), Region(728, 636, 64, 84)
# Right of the player's name, so its place depends on how long that is.
PROFILE_ICON = Region(100, 24, 320, 42)
# Its edges take the shade of what is behind: 0.90 and more on all 18 pictures.
MIN_ICON = 0.85
# "Scout" in the open panel of a base, on our map and on the enemy's.
SCOUT_OWN, SCOUT_ENEMY = Region(535, 680, 132, 44), Region(604, 654, 134, 44)
# On the Preparation Day "Scout" is the only button of a panel, higher up (24.12.2026, an enemy
# base; one of ours was not seen then).
SCOUT_ALONE = Region(538, 606, 132, 42)
# "Attack!" of the scout view, with a margin.
ATTACK = Region(508, 640, 184, 70)
# From the middle of "Scout" to where it is tapped: the lower edge of ours, the right end of the
# enemy's. Both lie outside ``ATTACK``.
OWN_AT, ENEMY_AT = Point(0, 11), Point(42, 0)
# Its upper left part: above ``ATTACK``, and left of "Attack!" in a panel of the Battle Day,
# which begins at x 606 and may follow while the tap is on its way.
ALONE_AT = Point(-42, -6)

NUMBER = Region(552, 620, 92, 28)
BIG = 2
INKS = (150, 160, 170, 180, 190)
# So many of them outvote one that lost the first digit.
MOST_INKS = 3
DIGIT_SIZE = (16, 24)
SLASH = 10
# At twice the size every glyph begins at 14 to 17 and is 20 to 25 high.
GLYPH_TOP, GLYPH_HEIGHT, GLYPH_WIDTH = (13, 18), (20, 26), (5, 20)
MIN_GLYPH, MIN_GLYPH_LEAD = 0.8, 0.05
MOST_BASES = 50


@dataclass(frozen=True)
class ScoutView:
    """``number`` None: the view is shown but its number is not certain."""

    number: int | None
    total: int | None


@cache
def _template(name: str):
    return load_template(FOLDER / f"{name}.png")


def _found(frame: Frame, name: str, region: Region, least: float = MIN_SCORE) -> Point | None:
    template = _template(name)
    match = match_in_region(frame, template, region)
    if match.score < least or difference(frame, template, match) > MAX_DIFF:
        return None
    height, width = template.image.shape[:2]
    return Point(match.location.x + width // 2, match.location.y + height // 2)


def war_map(frame: Frame) -> Point | None:
    return _found(frame, "war_map", WAR_MAP)


def arrow(frame: Frame, right: bool) -> Point | None:
    if war_map(frame) is None:
        return None
    return _found(frame, "arrow_right" if right else "arrow_left",
                  ARROW_RIGHT if right else ARROW_LEFT)  # fmt: skip


def profile_icon(frame: Frame) -> Point | None:
    """The small blue button that opens the profile. Behind a profile the view is dark."""
    if war_map(frame) is None:
        return None
    return _found(frame, "profile_icon", PROFILE_ICON, MIN_ICON)


def scout_button(frame: Frame, own: bool) -> Point | None:
    """Where "Scout" of an open base panel may be tapped."""
    middle = _found(frame, "scout", SCOUT_OWN if own else SCOUT_ENEMY)
    if middle is None:
        return None
    off = OWN_AT if own else ENEMY_AT
    return Point(middle.x + off.x, middle.y + off.y)


def scout_alone(frame: Frame) -> Point | None:
    """The same on the Preparation Day, only while the header says so: "Attack!" has no place
    on any panel then."""
    middle = _found(frame, "scout", SCOUT_ALONE)
    if middle is None:
        return None
    look = war_look(frame)
    if look is None or look.phase is not WarPhase.PREPARATION:
        return None
    return Point(middle.x + ALONE_AT.x, middle.y + ALONE_AT.y)


def profile_x(frame: Frame) -> Point | None:
    """The red X of an open profile, only while the page of its home village is shown."""
    middle = _found(frame, "profile_x", profile_layout.CLOSE_X)
    if middle is None or profile_units.scrolled(frame) is None:
        return None
    return middle


# --- the number --------------------------------------------------------------------------------
def glyphs(frame: Frame, ink: int) -> list[npt.NDArray[np.uint8]]:
    """The light glyphs of the line "8/15" from left to right, each brought to one size."""
    light = np.ascontiguousarray(NUMBER.crop(frame)).min(axis=2)
    big = cv2.resize(light, None, fx=BIG, fy=BIG, interpolation=cv2.INTER_CUBIC)
    mask = (big >= ink).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
    found = []
    for x, y, w, h, _ in sorted(stats[1:].tolist()):
        if (
            GLYPH_TOP[0] <= y <= GLYPH_TOP[1]
            and GLYPH_HEIGHT[0] <= h <= GLYPH_HEIGHT[1]
            and GLYPH_WIDTH[0] <= w <= GLYPH_WIDTH[1]
        ):
            wide = max(w, round(h * DIGIT_SIZE[0] / DIGIT_SIZE[1]))
            patch = np.zeros((h, wide), np.uint8)
            left = (wide - w) // 2
            patch[:, left : left + w] = big[y : y + h, x : x + w]
            found.append(cv2.resize(patch, DIGIT_SIZE, interpolation=cv2.INTER_AREA))
    return found


@cache
def _known() -> tuple[npt.NDArray[np.int64], npt.NDArray[np.float32]]:
    """Row n of the sheet shows the digit n, row 10 the stroke."""
    sheet = read_image(FOLDER / "number.png", cv2.IMREAD_GRAYSCALE)
    width, height = DIGIT_SIZE
    if sheet is None or sheet.shape[0] != 11 * height or sheet.shape[1] % width:
        raise VisionError("cannot read the digits of the scout view")
    cells = sheet.reshape(11, height, -1, width).swapaxes(1, 2)
    of = [(n, profile_units.unit_vector(c)) for n in range(11) for c in cells[n] if c.any()]
    return np.array([n for n, _ in of]), np.array([v for _, v in of])


def _glyph(patch: npt.NDArray[np.uint8]) -> int | None:
    of, vectors = _known()
    scores = vectors @ profile_units.unit_vector(patch)
    best = int(of[scores.argmax()])
    other = float(scores[of != best].max())
    sure = scores.max() >= MIN_GLYPH and scores.max() - other >= MIN_GLYPH_LEAD
    return best if sure else None


def _lost_first(short: tuple[int, int], whole: tuple[int, int]) -> bool:
    """Whether ``short`` is ``whole`` without its first digit: 3/15 for 13/15."""
    return short[1] == whole[1] and whole[0] >= 10 and short[0] == whole[0] % 10


def read_number(frame: Frame) -> tuple[int, int] | None:
    """(number, bases of the war) as two inks read it alike; None when they do not.

    A light wall behind a digit grows together with it in the darkest ink, and the digit is
    lost: "13/15" was read as 3/15 once and as 13/15 four times (28.12.). So a number without
    its first digit is no contradiction to one that ``MOST_INKS`` inks read."""
    said: list[tuple[int, int]] = []
    for ink in INKS:
        read = [_glyph(patch) for patch in glyphs(frame, ink)]
        if None in read or read.count(SLASH) != 1:
            continue
        cut = read.index(SLASH)
        parts = [read[:cut], read[cut + 1 :]]
        if any(not 1 <= len(part) <= 2 or part[0] == 0 for part in parts):
            continue
        number, total = (int("".join(map(str, part))) for part in parts)
        if number <= total <= MOST_BASES:
            said.append((number, total))
    if not said:
        return None
    whole = max(set(said), key=said.count)
    others = [read for read in said if read != whole]
    if others and said.count(whole) < MOST_INKS:
        return None
    sure = said.count(whole) >= 2 and all(_lost_first(read, whole) for read in others)
    return whole if sure else None


def scout_view(frame: Frame) -> ScoutView | None:
    """None when this is no scout view of a war for certain."""
    if war_map(frame) is None or arrow(frame, True) is None or arrow(frame, False) is None:
        return None
    number = read_number(frame)
    return ScoutView(*(number or (None, None)))
