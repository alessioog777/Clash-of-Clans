"""The army of the night battles: the battle machine, four night witches and a boxer giant,
with a night witch as the reinforcement of the second stage (23.12.2026: 200 % twice).
A sixth army camp (``night.army_camps``, or seen in the window) holds a second giant.
The armies of ``night.troops`` and ``night.troops_usual`` may start as well: a change of the
last battle (``night_troops``) may still be there.

Read in the window "Choose Army", which shows the reinforcement too. A card that does not
fit is taken out by its red minus and the wanted troop is put in from the row below; every
step is proven on fresh frames. An army that is not exactly the wanted one never fights.
"""

import logging
from collections.abc import Collection
from dataclasses import dataclass, field

import cv2
import numpy as np

from cocbot.geometry import Frame, Point, Region
from cocbot.night_cards import troop_name
from cocbot.night_hand import NightHand
from cocbot.night_layout import (
    ARMY_CARDS,
    ARMY_MINUS,
    ARMY_POOL,
    ARMY_RESERVE,
    EDIT_ARMY,
    EDIT_ARMY_POINT,
)
from cocbot.night_vision import army_window, green_button, require, start_window, template
from cocbot.state import Screen
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.night")

WITCH, GIANT = "witch", "giant"
TROOPS = (WITCH, GIANT)
OTHER = "other"
EMPTY = None
WITCHES = 4
# The portraits score 0.97 and more on their own card, 0.48 at most on another.
CARD_SCORE = 0.85
# In the row below they are grey while the army is full: 0.90 (witch), 0.78 (giant); any
# other place 0.57 at most.
POOL_SCORE = 0.7
EMPTY_STD = 25.0
HERO_PORTRAIT = Region(158, 238, 64, 74)
# From the face of a troop in the row below to where it is tapped: the "i" at the upper right
# of the card answers down to the face (live 26.12.: it opened the troop's window).
POOL_TAP_DOWN = 28
# The mark before "Starting:", a white "!" on red while a camp there is empty.
START_MARK = Region(149, 204, 17, 17)


def wanted(camps: int) -> dict[str, int]:
    """The troops that start, one to each army camp."""
    return {WITCH: WITCHES, GIANT: camps - WITCHES}


@dataclass(frozen=True)
class ArmySeen:
    hero: bool
    # Per army camp a name of ``TROOPS``, "other" or None (nothing in it).
    start: tuple[str | None, ...]
    reserve: str | None
    # The starting ones by their names in ``night.troops`` (None: not read).
    names: tuple[str | None, ...] = field(default=(), compare=False)

    @property
    def fits(self) -> bool:
        want = wanted(len(self.start))
        counts = {name: self.start.count(name) for name in want}
        return self.hero and counts == want and self.reserve == WITCH

    def is_one_of(self, armies: Collection[tuple[str, ...]]) -> bool:
        size = len(self.names)
        known = size > 0 and any(self.names == army[:size] for army in armies)
        return known and self.hero and self.reserve == WITCH


def _score(area: Frame, image: Frame) -> float:
    return float(cv2.matchTemplate(area, image, cv2.TM_CCOEFF_NORMED).max())


def _troop(frame: Frame, at: Point) -> str | None:
    if float(Region(at.x - 20, at.y - 25, 40, 43).crop(frame).std()) <= EMPTY_STD:
        return EMPTY
    area = Region(at.x - 30, at.y - 22, 60, 46).crop(frame)
    scores = {name: _score(area, template(f"troop_{name}").image) for name in TROOPS}
    best = max(scores, key=lambda name: scores[name])
    return best if scores[best] >= CARD_SCORE else OTHER


def _camp_empty(frame: Frame) -> bool:
    blue, green, red = START_MARK.crop(frame).reshape(-1, 3).mean(axis=0)
    return bool(red >= green + 60 and red >= blue + 60)


def read_army(frame: Frame, camps: int) -> ArmySeen | None:
    """The cards of "Choose Army", of the starting ones the first ``camps``, or all six when
    the sixth camp shows; None when that window is not open."""
    if army_window(require(frame)) is None:
        return None
    hero = _score(HERO_PORTRAIT.crop(frame), template("troop_hero").image) >= CARD_SCORE
    start = tuple(_troop(frame, at) for at in ARMY_CARDS)
    if start[-1] is EMPTY and not (EMPTY not in start[:-1] and _camp_empty(frame)):
        start = start[:camps]
    faces = (Region(at.x - 42, at.y - 37, 84, 80) for at in ARMY_CARDS[: len(start)])
    names = tuple(troop_name(face.crop(frame)) for face in faces)
    return ArmySeen(hero, start, _troop(frame, ARMY_RESERVE), names)


def pool_card(frame: Frame, name: str) -> Point | None:
    """Where to tap the troop ``name`` in the row below, grey or not."""
    if army_window(require(frame)) is None:
        return None
    area = cv2.cvtColor(ARMY_POOL.crop(frame), cv2.COLOR_BGR2GRAY)
    image = cv2.cvtColor(template(f"troop_{name}").image, cv2.COLOR_BGR2GRAY)
    scores = np.nan_to_num(cv2.matchTemplate(area, image, cv2.TM_CCOEFF_NORMED))
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < POOL_SCORE:
        return None
    height, width = image.shape[:2]
    return Point(ARMY_POOL.x + x + width // 2, ARMY_POOL.y + y + height // 2 + POOL_TAP_DOWN)


def edit_button(frame: Frame) -> Point | None:
    if start_window(frame) is None or not green_button(frame, EDIT_ARMY):
        return None
    return EDIT_ARMY_POINT


@dataclass(frozen=True)
class Edit:
    """One tap: take the card at ``at`` out, or (``at`` None) put ``name`` in."""

    name: str = ""
    at: Point | None = None


def next_edit(army: ArmySeen) -> Edit | None:
    """What brings the army closer to the wanted one; None when nothing is left to do (or a
    card is free and no troop is wanted for it).
    The starting cards first: a troop goes into the first free card."""
    left = wanted(len(army.start))
    free = False
    for at, name in zip(ARMY_CARDS[: len(army.start)], army.start, strict=True):
        if name is EMPTY:
            free = True
        elif left.get(name, 0) > 0:
            left[name] -= 1
        else:
            return Edit(at=at)
    if free:
        missing = next((name for name in (GIANT, WITCH) if left[name] > 0), None)
        return None if missing is None else Edit(missing)
    if army.reserve is EMPTY:
        return Edit(WITCH)
    return None if army.reserve == WITCH else Edit(at=ARMY_RESERVE)


class NightArmy:
    def __init__(self, hand: NightHand) -> None:
        self.hand = hand

    def ensure(self) -> str:
        """From "Start Attack" and out of the army window again: its X leads to the village
        (live 24.12.). "" once the wanted army was seen, else why there is no battle."""
        hand = self.hand
        if hand.press("edit_army", edit_button) is None:
            return "the button Edit Army is not shown"
        frame, there = hand.wait_screen(Screen.NIGHT_ARMY)
        if not there:
            hand.lost(frame, "the window Choose Army did not open")
        why = self._edit()
        log.info(format_event("night_army", ok=not why) + (f" - {why}" if why else ""))
        hand.close("x_army", army_window, Screen.NIGHT_START_ATTACK, Screen.NIGHT_VILLAGE)
        return why

    def _read(self) -> ArmySeen | None:
        """The same army on two fresh frames in a row."""
        seen: list[ArmySeen | None] = []

        def same(frame: Frame) -> bool:
            seen.append(read_army(frame, self.hand.config.army_camps))
            return seen[-1] is not None and seen[-1] == seen[-2 if len(seen) > 1 else -1]

        return seen[-1] if self.hand.wait(same, 4.0)[1] else None

    def _edit(self) -> str:
        hand = self.hand
        army = self._read()
        # Every card, the reinforcement too, out and in again, and the look after the last tap.
        for _ in range(2 * (len(ARMY_CARDS) + 1) + 1):
            if army is None:
                return "the army could not be read"
            if army.fits or army.is_one_of((hand.config.troops, hand.config.troops_usual)):
                return ""
            if not army.hero:
                return "the battle machine is not in the army"
            edit = next_edit(army)
            if edit is None:
                break
            if edit.at is not None:
                minus = Point(edit.at.x + ARMY_MINUS[0], edit.at.y + ARMY_MINUS[1])
                hand.press("army_minus", lambda f, at=minus: at if army_window(f) else None)
            elif hand.press("army_pool", lambda f, name=edit.name: pool_card(f, name)) is None:
                return f"{edit.name} is not among the troops"
            before, army = army, self._read()
            if army == before:
                return "a change of the army did not work"
        return "the army is not the wanted one"
