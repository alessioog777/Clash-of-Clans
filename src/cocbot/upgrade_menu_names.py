"""The whitelist of names in the builder menu and the anchored matcher (no OCR).

The game runs in English. Every name the captures show has a letter mask
(``menu/name_<id>.png``: white letters of the row's upper line, 1 where the min channel
is 200 or more, from the first column of the name to its last; cut from
``captures/en/*_e01_menu_p1..p5``). The ids are those of the game data (``cocdata``). An
upgrade in progress (the low rows at the top of the list) shows its name in a smaller
font: ``menu/busy_<id>.png`` (the queen's from e01, the cannon's from p1_busy2, the archer
tower's, the king's, the Squad Barracks' and the warden's from live 22.12., the
Scattershot's and the Army Camp's from live 30.12., the Monolith's from th19_busy6). The queen's
idle row was cut on live 22.12. (``captures/en/more/20261222-080731-591_newrow``). A name
may have further cuts of the same letters, ``<prefix>_<id>@2.png`` and up: the plain
"Crafting Station" with a subtitle line (live 22.12., "Hero Hunter Hitpoints" below it)
scored 0.83 on the mask cut from the blue "New" row; its own cut is
``name_crafting_station@2``. A name scores the best of its cuts. A name whose mask was
never cut (every other busy name) is never matched: its row
is unknown (a busy row stays busy). A row's name is
the one mask that fits and that every rule below accepts; anything else is unknown,
never the closest name:

* anchor: the first letter column lies at x 875 (872 on "New" rows, 824 on a busy row)
  +-3. Left of it, from the start of the band on, there is nothing (that is what "first"
  means); so "Giant Bomb" or "Air Bomb" can never be read as "Bomb", "Squad Barracks"
  never as "Barracks": those would start further right.
* score: the mask's correlation at the anchor (+-2 px) is at least MIN_SCORE, and
  MIN_MARGIN more than that of every other mask.
* end: the name ends where its mask ends: letters in its last columns, then a gap of at
  least NAME_END_GAP empty columns (the gap between two words is 6..7, so a name of
  several words is one mask). "Archer Tower" can never pass for a longer name that
  starts alike.
* right: after the gap the line is empty up to the end of the band (one building: count
  1) or holds exactly "x N" in the game font (``count``); anything else rejects the name,
  so "Cannon x 6" is the cannon with count 6 and "Wall x 273" the wall with count 273.
* time: the upgrade time stands right-aligned before the clock on the same line. A wide one
  ("20H", live 22.12.) starts 2 px inside the band; its columns are left out, and only
  they: the last text of the line, ending where a time ends, short, after a wide gap
  (``_time_start``). Any other text there still rejects the name.
"""

import os
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from cocbot.counters import (
    _GLYPH_WIDTH,
    _candidates,
    _digit_sized,
    _digits_of,
    _evenly_spaced,
    _prepare,
    _similarities,
    load_digit_templates,
    load_glyph_template,
)
from cocbot.errors import VisionError
from cocbot.geometry import Frame
from cocbot.images import read_image
from cocbot.scaled_lines import COARSE, read_line
from cocbot.upgrade_menu_layout import (
    ANCHOR_TOLERANCE,
    BUSY_NAME_BAND,
    BUSY_NAME_X,
    NAME_BAND,
    NAME_END_GAP,
    NAME_X,
    RowKind,
)
from cocbot.vision import TEMPLATES_DIR

# id (the game data's) -> (the English name in the list, the kind of the row).
NAMES: dict[str, tuple[str, RowKind]] = {
    "archer_queen": ("Archer Queen", RowKind.HERO),
    "barbarian_king": ("Barbarian King", RowKind.HERO),
    "minion_prince": ("Minion Prince", RowKind.HERO),
    "grand_warden": ("Grand Warden", RowKind.HERO),
    "squad_barracks": ("Squad Barracks", RowKind.BUILDING),
    "crafting_station": ("Crafting Station", RowKind.BUILDING),
    "archer_tower": ("Archer Tower", RowKind.BUILDING),
    "cannon": ("Cannon", RowKind.BUILDING),
    "seeking_air_mine": ("Seeking Air Mine", RowKind.BUILDING),
    "skeleton_trap": ("Skeleton Trap", RowKind.BUILDING),
    "spring_trap": ("Spring Trap", RowKind.BUILDING),
    "giant_bomb": ("Giant Bomb", RowKind.BUILDING),
    "air_bomb": ("Air Bomb", RowKind.BUILDING),
    "bomb": ("Bomb", RowKind.BUILDING),
    "wall": ("Wall", RowKind.WALL),
    # From the list of a town hall 19 account (25.12.).
    "royal_champion": ("Royal Champion", RowKind.HERO),
    "dragon_duke": ("Dragon Duke", RowKind.HERO),
    "wizard_tower": ("Wizard Tower", RowKind.BUILDING),
    "monolith": ("Monolith", RowKind.BUILDING),
    "revenge_tower": ("Revenge Tower", RowKind.BUILDING),
    "spiky_tower": ("Spiky Tower", RowKind.BUILDING),
    "hero_hall": ("Hero Hall", RowKind.BUILDING),
    "pet_house": ("Pet House", RowKind.BUILDING),
    "spell_factory": ("Spell Factory", RowKind.BUILDING),
    "army_camp": ("Army Camp", RowKind.BUILDING),
    "dark_elixir_drill": ("Dark Elixir Drill", RowKind.BUILDING),
    "dark_elixir_storage": ("Dark Elixir Storage", RowKind.BUILDING),
    "gold_mine": ("Gold Mine", RowKind.BUILDING),
    "gold_storage": ("Gold Storage", RowKind.BUILDING),
    "longshot": ("Longshot", RowKind.BUILDING),
    "logger": ("Logger", RowKind.BUILDING),
    "smasher": ("Smasher", RowKind.BUILDING),
    "laboratory": ("Laboratory", RowKind.BUILDING),
    "blacksmith": ("Blacksmith", RowKind.BUILDING),
    "clan_castle": ("Clan Castle", RowKind.BUILDING),
    "air_defense": ("Air Defense", RowKind.BUILDING),
    "elixir_collector": ("Elixir Collector", RowKind.BUILDING),
    "elixir_storage": ("Elixir Storage", RowKind.BUILDING),
    "super_wizard_tower": ("Super Wizard Tower", RowKind.BUILDING),
    "multi_gear_tower": ("Multi-Gear Tower", RowKind.BUILDING),
    "multi_archer_tower": ("Multi-Archer Tower", RowKind.BUILDING),
    "firespitter": ("Firespitter", RowKind.BUILDING),
    "ricochet_cannon": ("Ricochet Cannon", RowKind.BUILDING),
    "builder_hut": ("Builder's Hut", RowKind.BUILDING),
    "scattershot": ("Scattershot", RowKind.BUILDING),
    "x_bow": ("X-Bow", RowKind.BUILDING),
    "spell_tower": ("Spell Tower", RowKind.BUILDING),
    "bomb_tower": ("Bomb Tower", RowKind.BUILDING),
    "hidden_tesla": ("Hidden Tesla", RowKind.BUILDING),
    "mortar": ("Mortar", RowKind.BUILDING),
    "giga_bomb": ("Giga Bomb", RowKind.BUILDING),
    "inferno_tower": ("Inferno Tower", RowKind.BUILDING),
    "firecracker_tower": ("Firecracker Tower", RowKind.BUILDING),
}
KIND_OF = {name_id: kind for name_id, (_, kind) in NAMES.items()}

# Letters: the min channel of a white letter's core (the rows' bodies stay below 190).
LETTER_MIN = 200
MIN_SCORE = 0.85
# White specks this small are no letter (see _without_specks).
SPECK_MAX = 3
MIN_MARGIN = 0.05
# The picture of a row may reach into the name line (the Smasher's, 25.12.: three bits of 5
# to 13 px at x 866..873): parts this small that end before the first letter are no text.
# The dot of an "i" is as small, but never the first part of a name.
PICTURE_MAX, PICTURE_WIDTH = 14, 5
# The mask is compared at the anchor shifted by up to this many pixels.
SHIFT = 2
# Letters in the last END_INK columns of the name prove it ends there; the list scrolls
# by fractions of a pixel, so the last letter may reach END_SLACK columns further.
END_INK = 3
END_SLACK = 2
# "x N": the gap between the sign and the number (7 seen), the most digits.
SIGN_GAP = (4, 10)
MAX_COUNT_DIGITS = 3
# The upgrade time ("3D", "8H", "20H"): on all 631 lit menus captured it ended at x 1164,
# started at 1138 ("20H") to 1148 and had 77 empty columns or more in front of it. Its
# letters lie at most TIME_LETTER_GAP apart. Long upgrades show two parts ("12d 12h",
# town hall 19, 25.12.): letters 1..2 columns apart, the parts 6, the first 17 wide or more.
TIME_END, TIME_SLACK = 1164, 2
TIME_LETTER_GAP, TIME_MIN_GAP = 12, 30
TIME_PART_WIDTH, TIME_INNER_GAP, TIME_PART_GAP = (14, 30), 3, (5, 7)
# In a scaled picture a row is compared in many sizes: after the first ones only with the
# names that fitted best so far (measured 26.12.: all of them took 8 s for one page).
LEADERS = 8
GLYPH_MIN_SCORE = 0.80
GLYPH_MIN_MARGIN = 0.05


@dataclass(frozen=True)
class NameMatch:
    name_id: str | None
    score: float
    # Instances of the row: 1 without "x N"; None when "x N" is there but not read.
    count: int | None = None
    reason: str = ""


def letter_mask(image: Frame) -> np.ndarray:
    """1.0 where ``image`` is white letter (min channel LETTER_MIN or more), else 0.0."""
    return (image.min(axis=2) >= LETTER_MIN).astype(np.float32)


@cache
def _load_mask(path: str) -> np.ndarray | None:
    if not os.path.isfile(path):
        return None
    image = read_image(path, cv2.IMREAD_GRAYSCALE)
    if image is None:
        return None
    mask = (image >= 128).astype(np.float32)
    if not (mask[:, 0].any() and mask[:, -1].any()):
        raise VisionError(f"name mask {path} must start and end with letters")
    return mask


def name_mask(name_id: str, busy: bool = False) -> np.ndarray | None:
    """The letter mask of ``name_id`` (``busy``: in the font of a busy row); None when it
    was never cut (the name is then never matched)."""
    prefix = "busy" if busy else "name"
    # TEMPLATES_DIR is looked up at each call (tests point it at a copy).
    return _load_mask(str(TEMPLATES_DIR / "menu" / f"{prefix}_{name_id}.png"))


def name_masks(name_id: str, busy: bool = False) -> tuple[np.ndarray, ...]:
    """Every cut of ``name_id``: ``name_mask`` first, then ``<prefix>_<id>@2.png`` and up
    (as long as they follow each other); () when the name was never cut."""
    first = name_mask(name_id, busy)
    if first is None:
        return ()
    prefix = "busy" if busy else "name"
    masks, number = [first], 2
    while True:
        mask = _load_mask(str(TEMPLATES_DIR / "menu" / f"{prefix}_{name_id}@{number}.png"))
        if mask is None:
            break
        masks.append(mask)
        number += 1
    return tuple(masks)


@cache
def _digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


@cache
def _sign() -> np.ndarray:
    return load_glyph_template(TEMPLATES_DIR / "troop_bar" / "times.png", "times template")


def _without_specks(band: np.ndarray) -> np.ndarray:
    """``band`` without white specks of SPECK_MAX pixels or fewer: the sparkle of a New
    row's glowing icon reaches into the name line (live 18.12.: 1..3 px at its left edge
    on every third frame). The smallest part of a letter in the masks has 4 pixels."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(band.astype(np.uint8), 8)
    specks = [i for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] <= SPECK_MAX]
    if not specks:
        return band
    return np.where(np.isin(labels, specks), 0.0, band).astype(band.dtype)


def _without_picture(band: np.ndarray, anchor: int) -> np.ndarray:
    """``band`` without the small parts of the row's picture left of the column ``anchor``."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(band.astype(np.uint8), 8)
    for i in range(1, count):
        left, _, width, _, area = stats[i]
        if left + width <= anchor and width <= PICTURE_WIDTH and area <= PICTURE_MAX:
            band = np.where(labels == i, 0.0, band).astype(band.dtype)
    return band


def _band(frame: Frame, top: int, busy: bool = False) -> np.ndarray:
    """The letter mask of the name line with SHIFT extra rows above and below."""
    (dy0, dy1), (x0, x1) = (BUSY_NAME_BAND, BUSY_NAME_X) if busy else (NAME_BAND, NAME_X)
    y0, y1 = top + dy0 - SHIFT, top + dy1 + SHIFT
    if y0 < 0 or y1 > frame.shape[0]:
        raise VisionError(f"the name line of a row at y {top} is outside the frame")
    return letter_mask(frame[y0:y1, x0:x1])


class _Leaders:
    """The names one row is still compared with: all, after ``COARSE`` the ``LEADERS`` best."""

    def __init__(self) -> None:
        self._looks = 0
        self._best: dict[str, float] = {}

    def names(self) -> Collection[str]:
        if self._looks < len(COARSE):
            return NAMES
        return sorted(self._best, key=self._best.__getitem__, reverse=True)[:LEADERS] or NAMES

    def note(self, scores: Mapping[str, tuple[float, int, int]]) -> None:
        self._looks += 1
        for name_id, (score, _, _) in scores.items():
            self._best[name_id] = max(score, self._best.get(name_id, 0.0))


def mask_scores(
    band: np.ndarray, anchor_col: int, busy: bool = False, among: Collection[str] = NAMES
) -> dict[str, tuple[float, int, int]]:
    """For every name of ``among``: its best correlation with ``band`` at ``anchor_col``
    (+-SHIFT) over its cuts (``name_masks``), the column (in ``band``) where it matched best
    and the width of the cut that did; 0.0 without a mask."""
    scores: dict[str, tuple[float, int, int]] = {}
    for name_id in among:
        scores[name_id] = (0.0, anchor_col, 0)
        for mask in name_masks(name_id, busy):
            found = _mask_score(band, anchor_col, mask)
            if found is not None and found[0] > scores[name_id][0]:
                scores[name_id] = (*found, mask.shape[1])
    return scores


def _mask_score(band: np.ndarray, anchor_col: int, mask: np.ndarray) -> tuple[float, int] | None:
    """(the best correlation of ``mask`` at ``anchor_col`` +-SHIFT, its column); None when
    it does not fit in ``band`` or the window has no contrast."""
    height, width = mask.shape
    left = max(anchor_col - SHIFT, 0)
    right = anchor_col + SHIFT + width
    if right > band.shape[1] or height > band.shape[0]:
        return None
    window = band[:, left:right]
    if float(window.std()) == 0.0:
        return None
    result = np.nan_to_num(cv2.matchTemplate(window, mask, cv2.TM_CCOEFF_NORMED))
    _, best, _, location = cv2.minMaxLoc(result)
    return float(best), left + int(location[0])


def _is_time(ink: np.ndarray) -> bool:
    """The letter columns ``ink`` stand as a time does: one part ("20H") or two ("12d 12h").
    "x 7" or letters in front of a time are more parts, other gaps or a wider part."""
    gaps = np.diff(ink) - 1
    cuts = np.nonzero(gaps > TIME_INNER_GAP)[0]
    if len(cuts) > 1 or any(not TIME_PART_GAP[0] <= gaps[i] <= TIME_PART_GAP[1] for i in cuts):
        return False
    parts = np.split(ink, cuts + 1)
    widths = [int(part[-1] - part[0]) + 1 for part in parts]
    return max(widths) <= TIME_PART_WIDTH[1] and (
        len(widths) == 1 or widths[0] >= TIME_PART_WIDTH[0]
    )


def _time_start(frame: Frame, top: int) -> int:
    """Where (x) the upgrade time of an idle row starts when it reaches into the name band;
    the end of the band when no text there is proven to be the time."""
    y0, y1 = top + NAME_BAND[0], top + NAME_BAND[1]
    line = _without_specks(letter_mask(frame[y0:y1, NAME_X[0] : TIME_END + TIME_SLACK + 1]))
    ink = np.nonzero(line.any(axis=0))[0]
    if len(ink) == 0 or abs(NAME_X[0] + int(ink[-1]) + 1 - TIME_END) > TIME_SLACK:
        return NAME_X[1]
    gaps = np.nonzero(np.diff(ink) - 1 > TIME_LETTER_GAP)[0]
    if len(gaps) == 0:
        return NAME_X[1]
    start, before = int(ink[gaps[-1] + 1]), int(ink[gaps[-1]])
    if not _is_time(ink[gaps[-1] + 1 :]) or start - before - 1 < TIME_MIN_GAP:
        return NAME_X[1]
    return min(NAME_X[0] + start, NAME_X[1])


def _name_end(frame: Frame, top: int) -> int:
    """Where (x) the part of an idle row's line ends that may hold its name: in front of the
    time, or with room for a time of one part when none is proven."""
    return min(_time_start(frame, top) - 2, NAME_X[1] - TIME_PART_WIDTH[1])


def _ranked(scores: Mapping[str, tuple[float, int, int]]) -> list[str]:
    """The names, the best first. "Bomb" fits a row "Bomb Tower" as well as its own: of two
    names that fit, one the start of the other, the longer is meant and the shorter out."""
    fits = [name_id for name_id in scores if scores[name_id][0] >= MIN_SCORE]
    starts = {
        short for short in fits for long in fits if NAMES[long][0].startswith(NAMES[short][0] + " ")
    }
    rest = [name_id for name_id in scores if name_id not in starts]
    return sorted(rest, key=lambda name_id: scores[name_id][0], reverse=True)


def match_name(frame: Frame, top: int, anchor: int, *, busy: bool = False) -> NameMatch:
    """The whitelisted name of the row whose box starts at ``top``; ``anchor`` is where
    its first letter must be (x in the frame); ``busy``: a row of an upgrade in progress
    (its smaller font, no count read: text after the name leaves it unknown)."""
    leaders = _Leaders()
    return read_line(
        frame,
        top,
        anchor,
        BUSY_NAME_X[1] if busy else _name_end(frame, top),
        lambda rows, y: _match_name(rows, y, anchor, busy, leaders),
        lambda match: (match.score, match.name_id and (match.name_id, match.count)),
        key=("menu", busy, TEMPLATES_DIR),
    )


def _match_name(frame: Frame, top: int, anchor: int, busy: bool, leaders: _Leaders) -> NameMatch:
    band = _band(frame, top, busy)
    x0 = BUSY_NAME_X[0] if busy else NAME_X[0]
    # Columns are judged on the name line itself, matching may shift into the margins.
    band = _without_picture(band, anchor - x0)
    columns = _without_specks(band)[SHIFT : band.shape[0] - SHIFT].any(axis=0)
    if not columns.any():
        return NameMatch(None, 0.0, reason="no name")
    first = int(np.argmax(columns))
    if abs(x0 + first - anchor) > ANCHOR_TOLERANCE:
        return NameMatch(None, 0.0, reason=f"text starts at x {x0 + first}")
    scores = mask_scores(band, first, busy, leaders.names())
    leaders.note(scores)
    ranked = _ranked(scores)
    best, second = ranked[0], ranked[1]
    score = scores[best][0]
    if score < MIN_SCORE:
        return NameMatch(None, score, reason="no name fits")
    if score - scores[second][0] < MIN_MARGIN:
        return NameMatch(None, score, reason=f"{best} or {second}")
    end = scores[best][1] + scores[best][2]
    ink = np.nonzero(columns[end - END_INK : end + END_SLACK])[0]
    if len(ink) == 0:
        return NameMatch(None, score, reason=f"{best} does not end there")
    end = end - END_INK + int(ink[-1]) + 1
    if columns[end : end + NAME_END_GAP].any():
        return NameMatch(None, score, reason=f"{best} does not end there")
    limit = NAME_X[1] if busy else _time_start(frame, top)
    rest = columns[end + NAME_END_GAP : len(columns) if busy else limit - x0]
    if not rest.any():
        return NameMatch(best, score, count=1)
    found, count = (False, None) if busy else read_count(frame, top, x0 + end, limit)
    if not found:
        return NameMatch(None, score, reason=f"text after {best}")
    return NameMatch(best, score, count=count)


def read_count(frame: Frame, top: int, x: int, right: int = NAME_X[1]) -> tuple[bool, int | None]:
    """ "x N" between ``x`` and ``right`` on the name line: (whether the line holds
    exactly a sign and digit-sized glyphs, the number or None when a digit is not clearly read)."""
    y0, y1 = top + NAME_BAND[0] - SHIFT, top + NAME_BAND[1] + 1
    strip = np.ascontiguousarray(frame[y0:y1, x:right])
    glyphs = _candidates(strip)
    if any(glyph.w > _GLYPH_WIDTH[1] for glyph in glyphs):
        # Wider than any digit: two digits that touch. The list scrolls by fractions of a
        # pixel, and at some of them the foot of an "8" meets the "9" right of it at the
        # corner of one pixel ("x 89", live 22.12.: 21 px wide). Parted at such corners
        # only; every part must then pass all the checks below as a digit of its own.
        glyphs = _candidates(strip, connectivity=4)
    if len(glyphs) < 2 or len(glyphs) > 1 + MAX_COUNT_DIGITS:
        return False, None
    if any(glyph.edge or not _digit_sized(glyph) for glyph in glyphs[1:]):
        return False, None
    sign, number = glyphs[0], glyphs[1:]
    names = sorted(_digits())
    scores = _similarities(
        _prepare(sign.patch), np.stack([_sign(), *(_digits()[name] for name in names)])
    )
    if scores[0] < GLYPH_MIN_SCORE or scores[0] - scores[1:].max() < GLYPH_MIN_MARGIN:
        return False, None
    gap = number[0].x - (sign.x + sign.w)
    if not SIGN_GAP[0] <= gap <= SIGN_GAP[1]:
        return False, None
    if abs((sign.y + sign.h) - (number[0].y + number[0].h)) > 2:
        return False, None
    text = _digits_of(number, _digits(), GLYPH_MIN_SCORE, GLYPH_MIN_MARGIN)
    if text is None or not _evenly_spaced(number, text):
        return True, None
    return True, int(text)
