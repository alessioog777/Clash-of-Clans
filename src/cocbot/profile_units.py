"""The troops, spells, heroes, pets and siege machines of a player, from his public profile.

``read_profile`` takes the frames of one profile, scrolled once and twice (more do no harm). A
header tells how far a frame is scrolled, then every icon has its place (``profile_layout``). An
icon is only believed when it looks like its stored picture; it is not unlocked when it is grey,
and its level is the number on its badge. A golden badge is the highest level the game has. What
is not certain is None ("unknown") and never guessed; two frames that disagree make None too.

Measured on three members (town hall 13, 18 and 19), read by eye for comparison: see
``tests/test_profile_units.py``. The profile says no town hall in words. ``at_least`` is what the
units prove (a hero level, a troop or a pet needs its town hall) and may be too low; ``hall`` is
set only when its picture is one of the three that were seen. Reads frames, sends nothing.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cache

import cv2
import numpy as np
import numpy.typing as npt

from cocbot import profile_layout as at
from cocbot.errors import VisionError
from cocbot.geometry import Frame
from cocbot.images import read_image
from cocbot.vision import TEMPLATES_DIR, load_template

Floats = npt.NDArray[np.float32]
FOLDER = TEMPLATES_DIR / at.TEMPLATE_DIR
# A page swiped to rest between two pixels shows its header blurred: 0.918 live on 26.12.2026.
# Without a profile 0.57 at most.
MIN_HEADER = 0.8
# Moved by 0.2 pixels the badges are still read as they are, by 0.35 not.
CLEAR_HEADER = 0.98
# The part of an icon that is compared: above the badge, without its rim. In grey, so that one
# picture serves both states.
FACE = (slice(4, 27), slice(4, 46))
FACE_SIZE = (21, 12)
# An icon against its own picture 0.81 and more, against any other 0.80 or less.
MIN_FACE = 0.7
MIN_FACE_LEAD = 0.05
# The colour of an icon (its 80th percentile): grey ones have 0 to 14, all others 49 and more.
GREY, COLOURED = 20, 40
# The badge in the lower left corner, looked at four times enlarged.
BADGE = (slice(28, 47), slice(1, 30))
BIG = 4
# The digits touch the light rim of a golden badge at the first of these limits now and then.
INKS = (165, 190, 215)
DIGIT_TOP, DIGIT_BOTTOM, DIGIT_HEIGHT, DIGIT_WIDTH = (18, 30), (50, 62), (26, 40), (5, 34)
FIRST_X, MAX_GAP = 42, 11
SHARP = 1.0, 2.0
# The left rim of the badge can look like a 1 and begins at 4, but so does the 1 of "108". Behind
# the rim the next digit follows after 9 and more, behind that 1 after 4.
RIM_X, RIM_GAP = 8, 6
# The number stands in the middle of its badge (31 to 40): one that does not misses a digit.
MIDDLE = (28, 44)
DIGIT_SIZE = (16, 24)
MIN_DIGIT, MIN_DIGIT_LEAD = 0.80, 0.04
MIN_HALL, HALL_SIZE = 0.75, (65, 51)
# A swipe ends a little elsewhere each time (-11 live on 26.12.2026: 0.95 for the right hall,
# 0.15 at most for the others). From -25 to 30 the right one had 0.95 and more, others 0.31.
HALL_SHIFTS = -25, 30
# What unlocks at which town hall, beside the heroes. Guardians: release notes of town hall 18
# (Supercell, November 2025). Spells: bloxodes.com/wiki/clash-of-clans/spells, 25.12.2026.
UNLOCKS = {"longshot": 18, "smasher": 18, "heroic_spell": 17, "totem_spell": 16,
           "revive_spell": 15, "angry_spell": 15, "ice_block_spell": 14,
           "recall_spell": 13}  # fmt: skip
# Buildings that unlock one unit per level, in the order of the profile. Each has as many levels
# as units here, and what the three members of 25.12.2026 have fits the town halls of cocdata.
ONE_PER_LEVEL = {
    "barracks": at.TROOPS[: at.TROOPS.index("minion")],
    "dark_barracks": at.TROOPS[at.TROOPS.index("minion") : at.TROOPS.index("barch_squad")],
    "workshop": at.SIEGES,
    "pet_house": at.PETS,
}


@dataclass(frozen=True)
class Unit:
    """``unlocked`` None: the icon was not recognised or not seen. ``level`` None: not read."""

    name: str
    unlocked: bool | None = None
    level: int | None = None
    maxed: bool | None = None  # a golden badge


@dataclass(frozen=True)
class Profile:
    units: Mapping[str, Unit] = field(default_factory=dict)
    hall: int | None = None
    at_least: int | None = None

    def unit(self, name: str) -> Unit:
        return self.units.get(name, Unit(name))

    def level(self, name: str) -> int | None:
        """None also for a unit that is not unlocked."""
        return self.unit(name).level

    def section(self, key: str) -> list[Unit]:
        return [self.unit(name) for name in at.SECTIONS[key].names]

    @property
    def unknown(self) -> list[str]:
        """What could not be read at all, or whose level could not."""
        return [
            unit.name
            for key in at.SECTIONS
            for unit in self.section(key)
            if unit.unlocked is None or (unit.unlocked and unit.level is None)
        ]


# --- the stored pictures ------------------------------------------------------------------------
def _sheet(name: str, size: tuple[int, int]) -> npt.NDArray[np.uint8]:
    """The cells of a grey sheet, (rows, columns, height, width)."""
    sheet = read_image(FOLDER / f"{name}.png", cv2.IMREAD_GRAYSCALE)
    width, height = size
    if sheet is None or sheet.shape[0] % height or sheet.shape[1] % width:
        raise VisionError(f"cannot read the profile pictures {FOLDER / name}.png")
    rows, columns = sheet.shape[0] // height, sheet.shape[1] // width
    return sheet.reshape(rows, height, columns, width).swapaxes(1, 2)


def unit_vector(patch: np.ndarray) -> Floats:
    """A patch as a vector of mean 0 and length 1: products are scores."""
    flat = patch.astype(np.float32).ravel()
    flat = flat - flat.mean()
    return flat / (np.linalg.norm(flat) + 1e-3)


@cache
def _faces() -> tuple[tuple[str, ...], Floats]:
    names = tuple(at.SECTION_OF)
    cells = _sheet("faces", FACE_SIZE)
    cells = cells.reshape(-1, *cells.shape[2:])
    if len(cells) < len(names):
        raise VisionError("the sheet of the profile icons is too short")
    return names, np.array([unit_vector(cell) for cell in cells[: len(names)]])


@cache
def _digits() -> tuple[npt.NDArray[np.int64], Floats]:
    """Row n of the sheet shows the digit n in several ways; empty cells are black."""
    cells = _sheet("digits", DIGIT_SIZE)
    if len(cells) != 10:
        raise VisionError("the sheet of the profile digits needs ten rows")
    of = [(n, unit_vector(cell)) for n in range(10) for cell in cells[n] if cell.any()]
    return np.array([n for n, _ in of]), np.array([vector for _, vector in of])


@cache
def _halls() -> tuple[tuple[int, ...], tuple[Frame, ...]]:
    levels, pictures = [], []
    for path in sorted(FOLDER.glob("hall_*.png")):
        levels.append(int(path.stem.split("_")[1]))
        pictures.append(load_template(path).image)
    return tuple(levels), tuple(pictures)


# --- one icon -----------------------------------------------------------------------------------
def face(icon: Frame) -> npt.NDArray[np.uint8]:
    grey = cv2.cvtColor(np.ascontiguousarray(icon[FACE]), cv2.COLOR_BGR2GRAY)
    return cv2.resize(grey, FACE_SIZE, interpolation=cv2.INTER_AREA)


def _is(name: str, icon: Frame) -> bool:
    """Whether the icon at the place of ``name`` really is that one."""
    names, faces = _faces()
    scores = faces @ unit_vector(face(icon))
    own = names.index(name)
    best = float(np.delete(scores, own).max())
    return bool(scores[own] >= MIN_FACE and scores[own] - best >= MIN_FACE_LEAD)


def digit_patches(icon: Frame, ink: int) -> list[npt.NDArray[np.uint8]]:
    """The digits of the badge from left to right, each brought to one size."""
    light = icon[BADGE].min(axis=2)
    big = cv2.resize(light, None, fx=BIG, fy=BIG, interpolation=cv2.INTER_CUBIC)
    _, _, stats, _ = cv2.connectedComponentsWithStats((big >= ink).astype(np.uint8), connectivity=4)
    boxes: list[tuple[int, int, int, int]] = []
    for x, y, w, h, _ in sorted(stats[1:].tolist()):
        if not (
            DIGIT_TOP[0] <= y <= DIGIT_TOP[1]
            and DIGIT_BOTTOM[0] <= y + h <= DIGIT_BOTTOM[1]
            and DIGIT_HEIGHT[0] <= h <= DIGIT_HEIGHT[1]
            and DIGIT_WIDTH[0] <= w <= DIGIT_WIDTH[1]
        ):
            continue
        rim = len(boxes) == 1 and boxes[0][0] < RIM_X
        gap = x - boxes[-1][0] - boxes[-1][2] if boxes else 0
        if not boxes and x > FIRST_X or (not rim and gap > MAX_GAP):
            break
        if rim and gap > RIM_GAP:
            boxes.pop()
        boxes.append((x, y, w, h))
    if not boxes or not MIDDLE[0] <= (boxes[0][0] + boxes[-1][0] + boxes[-1][2]) / 2 <= MIDDLE[1]:
        return []
    return [_digit_patch(big, *box) for box in boxes]


def _digit_patch(big: np.ndarray, x: int, y: int, w: int, h: int) -> npt.NDArray[np.uint8]:
    """The digit in the middle of a frame of one shape, so that a 1 stays narrow."""
    wide = max(w, round(h * DIGIT_SIZE[0] / DIGIT_SIZE[1]))
    patch = np.zeros((h, wide), np.uint8)
    patch[:, (wide - w) // 2 : (wide - w) // 2 + w] = big[y : y + h, x : x + w]
    return cv2.resize(patch, DIGIT_SIZE, interpolation=cv2.INTER_AREA)


def _digit(patch: np.ndarray) -> int | None:
    of, vectors = _digits()
    scores = vectors @ unit_vector(patch)
    best = int(of[scores.argmax()])
    other = float(scores[of != best].max())
    sure = scores.max() >= MIN_DIGIT and scores.max() - other >= MIN_DIGIT_LEAD
    return best if sure else None


def sharpened(icon: Frame, much: float) -> Frame:
    """The icon with the blur of a page between two pixels taken back, up and down only."""
    soft = cv2.GaussianBlur(icon, (1, 3), 0.8).astype(np.float32)
    return np.clip(icon * (1 + much) - much * soft, 0, 255).astype(np.uint8)


def read_level(icon: Frame, blurred: bool = False) -> int | None:
    """The number on the badge; None unless every digit of it is certain.

    On a ``blurred`` page read sharpened, in two strengths that must not contradict each other.
    Three members moved by 0.35 to 0.65 pixels, 849 badges: none wrong and 2 unread; as they are
    66 wrong and 87 unread."""
    if not blurred:
        return _level(icon)
    weak, strong = (_level(sharpened(icon, much)) for much in SHARP)
    if weak is not None and strong is not None and weak != strong:
        return None
    return strong if weak is None else weak


def _level(icon: Frame) -> int | None:
    for ink in INKS:
        digits = [_digit(patch) for patch in digit_patches(icon, ink)]
        if 1 <= len(digits) <= 3 and None not in digits and digits[0] != 0:
            return int("".join(map(str, digits)))
    return None


def _golden(icon: Frame) -> bool:
    """The share of orange on the badge: 0.28 and more on golden ones, 0.16 at most on black."""
    badge = icon[30:46, 5:19].astype(int)
    orange = (badge[:, :, 2] > 190) & (badge[:, :, 2] - badge[:, :, 0] > 90)
    return float(orange.mean()) > 0.22


def read_unit(name: str, icon: Frame, blurred: bool = False) -> Unit:
    if not _is(name, icon):
        return Unit(name)
    colour = icon.max(axis=2).astype(int) - icon.min(axis=2)
    much = float(np.percentile(colour, 80))
    if much <= GREY:
        return Unit(name, False)
    if much < COLOURED:
        return Unit(name)
    return Unit(name, True, read_level(icon, blurred), _golden(icon))


# --- the frames ---------------------------------------------------------------------------------
def scrolled(frame: Frame) -> int | None:
    """What is added to a place on the page to get it on ``frame``; None: no profile."""
    return _header(frame)[1]


def _header(frame: Frame) -> tuple[float, int | None]:
    """The score of the best header of the page, and what ``scrolled`` says."""
    if frame.shape != (at.FRAME.height, at.FRAME.width, 3) or frame.dtype != np.uint8:
        raise VisionError(f"the profile reader needs a uint8 BGR frame of {at.FRAME}")
    best = MIN_HEADER, None
    for name, place in at.HEADERS.items():
        header = load_header(name)
        height, width = header.shape[:2]
        strip = frame[at.VIEW_TOP : at.VIEW_BOTTOM, place.x - 2 : place.x + width + 2]
        _, score, _, (_, y) = cv2.minMaxLoc(cv2.matchTemplate(strip, header, cv2.TM_CCOEFF_NORMED))
        if score >= best[0]:
            best = float(score), at.VIEW_TOP + y - place.y
    return best


@cache
def load_header(name: str) -> Frame:
    return load_template(FOLDER / f"{name}.png").image


def icons(frame: Frame, shift: int) -> Iterable[tuple[str, Frame]]:
    """Every icon in full view. The strip the upper edge hides is repeated from below it."""
    for key in at.SECTIONS:
        for name, x, y in at.places(key):
            top = y + shift
            if top < at.VIEW_TOP - at.CUT or top + at.ICON > at.VIEW_BOTTOM:
                continue
            icon = frame[top : top + at.ICON, x : x + at.ICON].copy()
            hidden = max(0, at.VIEW_TOP - top)
            icon[:hidden] = icon[hidden]
            yield name, icon


def _merged(a: Unit | None, b: Unit) -> Unit:
    """Two readings of one unit: the one that says more, or nothing where they disagree."""
    if a is None or a.unlocked is None:
        return b
    if b.unlocked is None or a == b:
        return a
    if a.unlocked != b.unlocked:
        return Unit(a.name)
    if a.level is None or b.level is None:
        return a if b.level is None else b
    return replace(a, level=None, maxed=None) if a.level != b.level else a


def hall_picture(frame: Frame, shift: int) -> npt.NDArray[np.uint8] | None:
    """The town hall; its hidden top is left out. None: too much of it is hidden, or the button
    of the first view may lie over it."""
    region = at.HALL
    if not HALL_SHIFTS[0] <= shift <= HALL_SHIFTS[1]:
        return None
    top = region.y + shift
    seen = frame[max(top, at.VIEW_TOP) : top + region.h, region.x : region.x + region.w]
    size = HALL_SIZE[0], round(seen.shape[0] * HALL_SIZE[1] / region.h)
    return cv2.resize(np.ascontiguousarray(seen), size, interpolation=cv2.INTER_AREA)


def _hall(frame: Frame, shift: int) -> int | None:
    seen = hall_picture(frame, shift)
    levels, pictures = _halls()
    if seen is None or not levels:
        return None
    scores = []
    for picture in pictures:  # some were taken with their top hidden
        rows = min(len(seen), len(picture))
        scores.append(float(unit_vector(seen[-rows:]) @ unit_vector(picture[-rows:])))
    best = int(np.argmax(scores))
    return levels[best] if scores[best] >= MIN_HALL else None


@cache
def _hero_needs(hero: str) -> tuple[int, ...]:
    """The town hall each level of a hero needs, from level 1 on."""
    from cocdata import load_heroes

    return tuple(level.town_hall_required for level in load_heroes()[hero].levels)


@cache
def _unit_needs() -> Mapping[str, int]:
    """The town hall each unit of ``ONE_PER_LEVEL`` and ``UNLOCKS`` needs."""
    from cocdata import load_buildings

    buildings, needs = load_buildings(), dict(UNLOCKS)
    for building, names in ONE_PER_LEVEL.items():
        levels = buildings[building].levels
        if len(levels) == len(names):  # else a new unit came and the order is not certain
            needs |= {n: x.town_hall_required for n, x in zip(names, levels, strict=True)}
    return needs


def proven_hall(units: Mapping[str, Unit]) -> int | None:
    """The lowest town hall that can have these units; None when nothing says any."""
    needs = [hall for name, hall in _unit_needs().items() if name in units and units[name].unlocked]
    for hero in at.HEROES:
        level = units[hero].level if hero in units else None
        table = _hero_needs(hero)
        if level is not None and level <= len(table):
            needs.append(table[level - 1])
    return max(needs, default=None)


def read_profile(frames: Sequence[Frame]) -> Profile | None:
    """What ``frames`` of one profile show; None when no frame shows the units of a profile."""
    units: dict[str, Unit] = {}
    halls: set[int] = set()
    known = False
    for frame in frames:
        score, shift = _header(frame)
        if shift is None:
            continue
        known = True
        hall = _hall(frame, shift)
        if hall is not None:
            halls.add(hall)
        for name, icon in icons(frame, shift):
            units[name] = _merged(units.get(name), read_unit(name, icon, score < CLEAR_HEADER))
    if not known:
        return None
    least = proven_hall(units)
    hall = halls.pop() if len(halls) == 1 else None
    if hall is not None and least is not None and least > hall:
        hall = None  # the picture cannot be right
    return Profile(units, hall, least)
