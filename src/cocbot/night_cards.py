"""The troop bar of a night battle: what each card says about its squad. Pure, no input.

A squad on the field lifts its card by some 16 px. Its body is green while the ability
waits and grey once it was used; a card in the hand is blue and a fallen squad is grey on
the lower place. The hero has a life bar above the card instead, only on the field. Colours
(mean BGR) measured on the recorded battles 3 to 6 of 23.12.2026.
"""

from collections.abc import Mapping
from dataclasses import replace
from enum import StrEnum

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import _candidates, _digits_of
from cocbot.geometry import Frame, Point, Region
from cocbot.night_config import TROOP_NAMES
from cocbot.night_layout import CARD_LEFTS, CARD_POINTS
from cocbot.night_vision import digits, require, template

HERO = 0
SLOTS = (1, 2, 3, 4, 5, 6, 7, 8)
EMPTY_MAX = 125.0
GREY_SPREAD = 14.0
# Darkest 5 % of the hero's upper left: 145 under the veil, 26 at most without it.
VEIL_MIN = 45.0
# 0.94 on the giant, 0.41 at most on the witch.
GIANT_SCORE = 0.8
# A survivor of the first stage has a life bar over the top of its portrait. Without these rows:
# 0.91 and more on the giant in both stages, 0.31 at most on the others (133 cards, 28.12.2026).
GIANT_TOP = 14
# The face of any troop (``card_<name>.png``, cut from "Change Troops"): 0.79 and more on its own
# card in the hand, 0.54 at most on another (51 cards, 28.12.2026).
TROOP_SCORE = 0.7
# The life bar of a survivor covers these rows of the face. Below them 0.73 and more for its own
# troop (0.50 with them), 0.47 at most for another one.
FACE_TOP, SURVIVOR_SCORE = 18, 0.6
# The frame of the chosen card is white: 215 and more on its left side, 133 at most on a card
# in the hand that is not chosen (battles 954 to 979 of 27.12.2026).
CHOSEN_MIN = 180.0
# "4x" at the upper right of a squad of several troops. Its digits are a little larger than
# those of the counters; the score of a right one is 0.7 and more.
COUNT_SCALE = 0.9
COUNT_SCORE, COUNT_MARGIN = 0.6, 0.03


class CardState(StrEnum):
    # In the hand: not placed in this stage.
    READY = "ready"
    # On the field, the ability waits.
    PLACED = "placed"
    # On the field, the ability was used (the hero's: is loading).
    USED = "used"
    DEAD = "dead"
    EMPTY = "empty"
    UNKNOWN = "unknown"


ON_FIELD = frozenset({CardState.PLACED, CardState.USED})
Cards = Mapping[int, CardState]


def _left(slot: int) -> int:
    return CARD_LEFTS[slot - 1]


def card_point(slot: int) -> Point:
    return CARD_POINTS[slot]


def _mean(frame: Frame, region: Region) -> np.ndarray:
    return region.crop(frame).reshape(-1, 3).astype(np.float32).mean(axis=0)


def troop_name(area: Frame) -> str | None:
    """The troop whose face is in ``area``; None: none of the twelve."""
    scores = {
        name: cv2.matchTemplate(area, template(f"card_{name}").image, cv2.TM_CCOEFF_NORMED).max()
        for name in TROOP_NAMES
    }
    best = max(scores, key=lambda name: scores[name])
    return best if scores[best] >= TROOP_SCORE else None


def survivor_waits(frame: Frame, slot: int) -> bool:
    """Whether a troop is on this card with a life bar over the top of its face."""
    area = Region(_left(slot) - 4, 635, 84, 80).crop(require(frame))
    faces = (template(f"card_{name}").image[FACE_TOP:] for name in TROOP_NAMES)
    best = max(cv2.matchTemplate(area, face, cv2.TM_CCOEFF_NORMED).max() for face in faces)
    return float(best) >= SURVIVOR_SCORE


def slot_troop(frame: Frame, slot: int) -> str | None:
    """The troop on the card of ``slot``, chosen or not."""
    return troop_name(Region(_left(slot) - 4, 635, 84, 80).crop(require(frame)))


def _rim(frame: Frame, slot: int) -> CardState | None:
    """The state by the lower edge of the card, which no portrait covers: blue in the hand,
    green on the field, grey once the ability was used or the squad fell."""
    blue, green, red = (float(v) for v in _mean(frame, Region(_left(slot) + 12, 737, 28, 3)))
    if blue >= 150 and blue >= red + 90 and blue >= green + 60:
        return CardState.READY
    if green >= 100 and green >= blue + 25 and green >= red + 20:
        return CardState.PLACED
    if max(blue, green, red) - min(blue, green, red) <= GREY_SPREAD and 75 <= green <= 120:
        return CardState.USED
    return None


def _squad(frame: Frame, slot: int) -> CardState:
    """Beside most portraits the background is free. A dragon or a wing covers it: then the
    edge of the card tells, if a troop is on it at all."""
    state = _background(frame, slot)
    if state not in (CardState.EMPTY, CardState.UNKNOWN):
        return state
    rim = _rim(frame, slot)
    if rim is None:
        return state
    if slot_troop(frame, slot) is None:
        waits = rim is CardState.READY and survivor_waits(frame, slot)
        return CardState.READY if waits else state
    if rim is CardState.USED and not _lifted(frame, slot):
        return CardState.DEAD
    return rim


def _lifted(frame: Frame, slot: int) -> bool:
    badge = _mean(frame, Region(_left(slot) + 4, 623, 18, 10))
    return float(badge.max()) >= 120 and float(np.ptp(badge)) >= 40


def _background(frame: Frame, slot: int) -> CardState:
    left = _left(slot)
    # Right of every portrait the background of the card is free (the giant fills the left).
    blue, green, red = (float(v) for v in _mean(frame, Region(left + 70, 666, 4, 24)))
    if max(blue, green, red) <= EMPTY_MAX:
        return CardState.EMPTY
    lifted = _lifted(frame, slot)
    if blue >= 200 and blue >= red + 90 and blue >= green + 60:
        return CardState.READY
    if lifted and green >= 150 and green >= blue + 70 and green >= red + 25:
        return CardState.PLACED
    if max(blue, green, red) - min(blue, green, red) <= GREY_SPREAD and green >= 125:
        if lifted:
            return CardState.USED
        low = _mean(frame, Region(left + 4, 640, 18, 12))
        return CardState.DEAD if float(np.ptp(low)) <= GREY_SPREAD else CardState.UNKNOWN
    return CardState.UNKNOWN


def _hero(frame: Frame) -> CardState:
    """On the field the portrait stands higher, so its lit lower part fills ``body``."""
    body = _mean(frame, Region(124, 700, 60, 14))
    if float(np.ptp(body)) <= 6:
        return CardState.DEAD
    # 81 on the Battle Copter, the machine is brighter.
    if 70 <= body[0] <= 125 and body[2] >= 80:
        return CardState.READY
    if body[0] < 160:
        return CardState.UNKNOWN
    # The ability loads: a white veil goes round clockwise and is gone at the upper left last.
    corner = Region(122, 630, 33, 35).crop(frame).max(axis=2)
    return CardState.USED if np.percentile(corner, 5) >= VEIL_MIN else CardState.PLACED


def read_cards(frame: Frame) -> dict[int, CardState]:
    """The state of the hero (0) and of the cards 1 to 8."""
    require(frame)
    return {HERO: _hero(frame), **{slot: _squad(frame, slot) for slot in SLOTS}}


def front_slots(frame: Frame) -> set[int]:
    """Who goes first: the hero and every boxer giant."""
    giant = template("troop_giant").image[GIANT_TOP:]
    slots = {HERO}
    for slot in SLOTS:
        portrait = Region(_left(slot) + 2, 645, 72, 80).crop(require(frame))
        if cv2.matchTemplate(portrait, giant, cv2.TM_CCOEFF_NORMED).max() >= GIANT_SCORE:
            slots.add(slot)
    return slots


def chosen(frame: Frame, slot: int) -> bool:
    """The card is chosen already: the next tap on the ground places its troop."""
    side = Region(111, 650, 7, 65) if slot == HERO else Region(_left(slot) - 7, 655, 6, 60)
    white = side.crop(require(frame)).min(axis=2)
    return float(np.percentile(white, 15, axis=0).max()) >= CHOSEN_MIN


def counted(frame: Frame, slot: int) -> bool:
    """A squad in the hand whose troops go down one by one: its upper part is blue, that of a
    squad which goes down as a whole is purple."""
    if slot == HERO:
        return False
    blue, _, red = (float(v) for v in _mean(require(frame), Region(_left(slot) + 26, 640, 12, 10)))
    return blue >= 200 and red <= 120


def card_count(frame: Frame, slot: int) -> int | None:
    """How many troops of a counted squad are still in the hand; None: not read, or the squad
    has no count."""
    if not counted(frame, slot):
        return None
    return _count(np.ascontiguousarray(Region(_left(slot) + 32, 631, 41, 28).crop(frame)))


@scaled.agreed
def _count(crop: Frame) -> int | None:
    strip = cv2.resize(crop, None, fx=COUNT_SCALE, fy=COUNT_SCALE, interpolation=cv2.INTER_AREA)
    glyphs = [glyph for glyph in _candidates(strip) if not glyph.edge]
    # The digit and the "x". The background is blue: the shadow below them says nothing.
    if len(glyphs) != 2:
        return None
    text = _digits_of([replace(glyphs[0], shadow=glyphs[0].w)], digits(), COUNT_SCORE, COUNT_MARGIN)
    return None if text is None else int(text)


def in_hand(cards: Cards) -> list[int]:
    return [slot for slot, state in cards.items() if state is CardState.READY]


def all_placed(cards: Cards) -> bool:
    """Every troop of the stage is out: none in the hand, none unsure, one on the field."""
    states = set(cards.values())
    return not states & {CardState.READY, CardState.UNKNOWN} and bool(states & ON_FIELD)
