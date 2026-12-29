"""What the ranked card of the attack menu and the ranked army window say. Pure: no input.

Measured on the pictures of 21.12.2026 ("Sign Up!") and 26.12.2026 ("Find a Match 0/12", and the
army window behind it). Unsure is always ``UNKNOWN`` or None: a card that a tournament which is
over shows was never seen, nor was one with every attack used.
"""

from dataclasses import dataclass
from enum import StrEnum
from functools import cache

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import (
    _candidates,
    _digits_of,
    _Glyph,
    _to_white,
    load_digit_templates,
)
from cocbot.geometry import Frame, Region, Size
from cocbot.glyphs import _is_slash
from cocbot.vision import TEMPLATES_DIR, Template, difference, load_template, match_in_region

FRAME = Size(1200, 750)
MIN_SCORE, MAX_DIFF = 0.9, 18.0
# The words of the card: below its badge, on the button, and on the brown of the army window.
CARD_TITLE = Region(364, 440, 238, 44)
CARD_WORDS = Region(368, 492, 232, 66)
ARMY_TITLE = Region(74, 168, 184, 30)
# "Confirm Attack" and the green "Attack!" of the question behind the army window (live 26.12.).
CONFIRM_TITLE = Region(456, 199, 290, 50)
CONFIRM_ATTACK = Region(642, 452, 128, 48)
# "Confirm Attack" and the green "Okay" of the question a war asks first (live 29.12.).
STARS_TITLE = Region(456, 225, 290, 48)
STARS_OKAY = Region(666, 436, 108, 56)
# "0/12" in pale yellow, right of a little sword; both move to the left as the number grows,
# so the region holds the sword, too: its blade has more blue than any digit.
# "4/4", "340/340" and "11/11" in white.
ATTACKS = Region(426, 530, 116, 28)
BLADE_BLUE = 200
ATTACKS_TINT, ATTACKS_SCALES = (140, 255, 255), (0.8, 0.85)
HEROES = Region(104, 199, 64, 22)
CAMPS = Region(549, 203, 110, 22)
SPELLS = Region(557, 354, 64, 22)
# Behind a number that is not at its most stands a red box with a "!", in a thin white frame.
RED = (np.array((60, 60, 200)), np.array((130, 130, 255)))
RED_ROWS, BOX_FRAME = 8, 3
# A number is read at each size and cut off so many columns later: a thin slash is lost at one
# place of the pixels in eight. Two readings must agree, and none may differ.
SHIFTS, AGREE = (0, 1, 2, 3), 2
WINDOW_SCALES = (1.2, 1.1)
WHITE = (255, 255, 255)
# The digits of the camps touch at this size: a glyph this wide is two of them.
PAIR_WIDTH = (15, 26)
RATIO_GAP = (-2, 5)
MAX_BOTTOM_SPREAD = 2
MIN_GLYPH, MIN_LEAD = 0.75, 0.05
MOST_ATTACKS, MOST_HEROES, MOST_CAMPS, MOST_SPELLS = 60, 6, 500, 20


class CardState(StrEnum):
    # "Find a Match" with attacks left.
    OPEN = "open"
    # "Find a Match" with every attack of the tournament used.
    NONE_LEFT = "none_left"
    # "Sign Up!": the player is not in this tournament. The bot never signs up.
    SIGN_UP = "sign_up"
    # The card is there but says something no picture has shown, or its numbers are unclear.
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class RankedCard:
    state: CardState
    used: int | None = None
    total: int | None = None

    @property
    def left(self) -> int | None:
        return None if self.used is None or self.total is None else self.total - self.used


Ratio = tuple[int, int]


@dataclass(frozen=True)
class RankedArmy:
    """The army window of a ranked battle: what is there of what there is room for."""

    heroes: Ratio | None
    camps: Ratio | None
    spells: Ratio | None

    @property
    def missing(self) -> str:
        """What is not full, "" when nothing is known to be missing."""
        parts = (("heroes", self.heroes), ("troops", self.camps), ("spells", self.spells))
        return ", ".join(f"{name} {r[0]}/{r[1]}" for name, r in parts if r and r[0] < r[1])

    @property
    def full(self) -> bool:
        """Only when every number was read and is at its most."""
        return all(r is not None and r[0] == r[1] for r in (self.heroes, self.camps, self.spells))


@cache
def _template(name: str) -> Template:
    return load_template(TEMPLATES_DIR / "ranked" / f"{name}.png")


@cache
def _digits() -> dict[str, np.ndarray]:
    return load_digit_templates(TEMPLATES_DIR / "digits")


def _shows(frame: Frame, name: str, region: Region) -> bool:
    template = _template(name)
    match = match_in_region(frame, template, region)
    return match.score >= MIN_SCORE and difference(frame, template, match) <= MAX_DIFF


def _fits(frame: Frame) -> bool:
    return frame.shape == (FRAME.height, FRAME.width, 3)


def ranked_card(frame: Frame) -> RankedCard | None:
    """The card "Ranked Battle" of the attack menu; None when it is not shown, lit."""
    if not _fits(frame) or not _shows(frame, "card_title", CARD_TITLE):
        return None
    if _shows(frame, "sign_up", CARD_WORDS):
        return RankedCard(CardState.SIGN_UP)
    if not _shows(frame, "find_match", CARD_WORDS):
        return RankedCard(CardState.UNKNOWN)
    read = _ratio(_no_blade(ATTACKS.crop(frame)), ATTACKS_TINT, ATTACKS_SCALES, MOST_ATTACKS)
    if read is None:
        return RankedCard(CardState.UNKNOWN)
    return RankedCard(CardState.OPEN if read[0] < read[1] else CardState.NONE_LEFT, *read)


def ranked_window(frame: Frame) -> bool:
    """Whether the army window on ``frame`` is titled "Ranked Battle". The one of the farm has
    no title: its "Attack!" stands at the same place and starts another battle."""
    return _fits(frame) and _shows(frame, "army_title", ARMY_TITLE)


def confirm_shown(frame: Frame) -> bool:
    """The question "Confirm Attack": "Proceeding will use one of your remaining attacks.", or
    the one of ``stars_question``. While one of them stands there nothing has begun."""
    return (
        _fits(frame)
        and _shows(frame, "confirm_title", CONFIRM_TITLE)
        and _shows(frame, "confirm_attack", CONFIRM_ATTACK)
    ) or stars_question(frame)


def stars_question(frame: Frame) -> bool:
    """ "Your Clan has already won 1 star from this Village. Do you want to try for a better
    score?": a war asks it right behind "Attack!" of the base. Its buttons stand where those of
    the other question do."""
    return (
        _fits(frame)
        and _shows(frame, "stars_title", STARS_TITLE)
        and _shows(frame, "stars_okay", STARS_OKAY)
    )


def ranked_army(frame: Frame) -> RankedArmy | None:
    """The army of the ranked window; None when that window is not shown."""
    return army_counts(frame) if ranked_window(frame) else None


def army_counts(frame: Frame) -> RankedArmy | None:
    """The same numbers of any army window and of the army editor, which have them at the same
    places. That one of them is shown is the caller's look. None: another size of frame."""
    if not _fits(frame):
        return None
    return RankedArmy(
        _ratio(_number(HEROES.crop(frame)), WHITE, WINDOW_SCALES, MOST_HEROES),
        _ratio(_number(CAMPS.crop(frame)), WHITE, WINDOW_SCALES, MOST_CAMPS),
        _ratio(_number(SPELLS.crop(frame)), WHITE, WINDOW_SCALES, MOST_SPELLS),
    )


def _no_blade(crop: Frame) -> Frame:
    blade = cv2.dilate((crop[:, :, 0] > BLADE_BLUE).astype(np.uint8), np.ones((3, 3), np.uint8))
    crop = crop.copy()
    crop[blade > 0] = np.median(crop.reshape(-1, 3), axis=0)
    return crop


def _number(crop: Frame) -> Frame:
    """``crop`` up to the red box, without it when there is none."""
    red = np.all((crop >= RED[0]) & (crop <= RED[1]), axis=2).sum(axis=0) >= RED_ROWS
    if not red.any():
        return crop
    return crop[:, : max(int(np.argmax(red)) - BOX_FRAME, 1)]


def _ratio(
    crop: Frame, tint: tuple[int, int, int], scales: tuple[float, ...], most: int
) -> Ratio | None:
    """What several looks at the same number say alike; None when unsure."""
    seen: list[Ratio] = []
    for shift in SHIFTS:
        for scale in scales:
            read = _read(crop[:, shift:], tint, scale, most)
            if read is not None:
                seen.append(read)
            if len(set(seen)) > 1:
                return None
        if len(seen) >= AGREE:
            return seen[0]
    return None


@scaled.agreed
def _read(crop: Frame, tint: tuple[int, int, int], scale: float, most: int) -> Ratio | None:
    """ "F/T" and nothing else in ``crop``, with 0 <= F <= T <= most; None when unsure."""
    how = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    strip = cv2.resize(np.ascontiguousarray(crop), None, fx=scale, fy=scale, interpolation=how)
    glyphs = _apart(_to_white(strip, tint))
    if not 3 <= len(glyphs) <= 7 or any(glyph.edge for glyph in glyphs):
        return None
    cuts = [n for n, glyph in enumerate(glyphs) if _is_slash(glyph.patch)]
    if len(cuts) != 1:
        return None
    bottoms = [glyph.y + glyph.h for glyph in glyphs]
    if max(bottoms) - min(bottoms) > MAX_BOTTOM_SPREAD:
        return None
    for left, right in zip(glyphs, glyphs[1:], strict=False):
        if not RATIO_GAP[0] <= right.x - (left.x + left.w) <= RATIO_GAP[1]:
            return None
    values = []
    for part in (glyphs[: cuts[0]], glyphs[cuts[0] + 1 :]):
        text = _digits_of(part, _digits(), MIN_GLYPH, MIN_LEAD)
        if not text or (len(text) > 1 and text[0] == "0"):
            return None
        values.append(int(text))
    have, room = values
    return (have, room) if 0 <= have <= room <= most and room else None


def _apart(strip: Frame) -> list[_Glyph]:
    """The glyphs of ``strip``; two digits that touch are cut where the bridge is thinnest."""
    glyphs = _candidates(strip, 4)
    wide = [glyph for glyph in glyphs if PAIR_WIDTH[0] <= glyph.w <= PAIR_WIDTH[1]]
    if not wide:
        return glyphs
    strip = strip.copy()
    for glyph in wide:
        third = glyph.w // 3
        ink = strip[glyph.y : glyph.y + glyph.h, glyph.x : glyph.x + glyph.w].min(axis=2)
        columns = np.clip(ink.astype(np.int32) - 100, 0, None).sum(axis=0)
        cut = glyph.x + third + int(np.argmin(columns[third : glyph.w - third]))
        # Dark, but no shadow: the row below the digits decides about that and stays.
        strip[glyph.y : glyph.y + glyph.h, cut] = np.minimum(
            strip[glyph.y : glyph.y + glyph.h, cut], 150
        )
    return _candidates(strip, 4)
