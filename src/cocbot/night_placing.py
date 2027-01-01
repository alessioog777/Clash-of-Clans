"""How the troops of one stage of a night battle go down (``night_battle`` has the rest).

The hero, the boxer giants and the P.E.K.K.As go first: the witches live only as long as those
take the fire, and a witch that is alive at the end of the first stage fights on in the second.
So nobody is left alone in front of the base: when the game refused the front ones and takes
another troop, they are tried again there at once.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

import cv2

from cocbot.geometry import Frame, Point
from cocbot.night_army import GIANT, wanted
from cocbot.night_cards import (
    HERO,
    Cards,
    CardState,
    card_count,
    card_point,
    chosen,
    counted,
    front_slots,
    in_hand,
    read_cards,
)
from cocbot.night_config import TROOP_SLOTS, WITCHES_AFTER_S
from cocbot.night_first import FEW, elsewhere, first_places, next_out, on_button
from cocbot.night_ground import MIDDLE, find_outline
from cocbot.night_hand import NightHand
from cocbot.night_layout import CHANGE_CLOSE, POTION_X
from cocbot.night_record import BattleRecord
from cocbot.night_second import next_place, second_places
from cocbot.night_troops import read_troops, same_army
from cocbot.night_vision import battle_phase, boost_window, change_window
from cocbot.state import Screen
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.night")

SETTLE_S = 6.0
MAP_DIFF = 2.0
MAX_TRIES = 6
# Taps on the ground for one card: a squad with a count needs one for each troop.
MAX_GROUND = 16
# The window "Change Troops" is closed so often in one battle at most.
MAX_CLOSES = 12
MAX_BOOST_CLOSES = 2
LOOK_S = 0.3
# Troops that go first besides the giants, who are known by their picture.
FRONT_TROOPS = frozenset({"power_pekka"})
# In place of a number in the order: first where another troop went down.
PROVEN = -1


@dataclass
class Stage:
    """What is known about the stage that goes on. A new one starts with nothing."""

    number: int
    placed_at: float = 0.0
    # The first time troops went down; a later try does not move it.
    first_at: float | None = None
    rounds: int = 0
    # The hero, the giants and the P.E.K.K.As.
    front: set[int] = field(default_factory=set)
    # "Battle ends in" was seen: from then on "Battle starts in" is the next stage.
    began: bool = False
    scouts: int = 0
    # Frames in a row with every troop on the field; at 2 the speed button is free.
    complete: int = 0
    # Per slot: how often its ability was tapped, and when last.
    abilities: dict[int, tuple[int, float]] = field(default_factory=dict)
    # Where a troop went down, and where the game refused one.
    good: list[Point] = field(default_factory=list)
    refused: list[Point] = field(default_factory=list)
    # Per slot: when its troop went down.
    down: dict[int, float] = field(default_factory=dict)
    speed_taps: int = 0
    speed_at: float = 0.0
    speed_done: bool = False


class NightPlacing:
    """The hands of ``NightBattle``: one instance per battle."""

    def __init__(self, hand: NightHand) -> None:
        self.hand = hand
        self._stage = Stage(1)
        self.record = BattleRecord(hand.config.hero_hold_s, by_life=hand.config.ability_by_life)
        self._closed = 0
        # When the header of the battle was read last.
        self._known_at = 0.0
        # Per slot the name of its troop, where it could be read.
        self.kinds: dict[int, str] = {}

    def _hero_hold(self) -> float:
        """How long the ability of the hero waits in this battle. Counts the battle."""
        config = self.hand.config
        if config.hero_hold_every <= 1:
            return config.hero_hold_s
        try:
            due = self.hand.memory.hold_turn(config.hero_hold_every)
        except OSError as exc:
            log.warning(format_event("night_hold_not_counted") + f" - {exc}")
            due = False
        return config.hero_hold_s if due else config.hero_hold_usual_s

    # -- placing -----------------------------------------------------------------------
    def _settled(self) -> Frame:
        """The first frame on which map and cards stand still (or the last one looked at)."""
        hand = self.hand
        until = hand.clock() + SETTLE_S
        last: tuple[Cards, Frame] | None = None
        while True:
            frame = self._frame()
            cards = read_cards(frame)
            area = cv2.cvtColor(frame[80:530], cv2.COLOR_BGR2GRAY)
            small = cv2.resize(area, (120, 45), interpolation=cv2.INTER_AREA)
            still = (
                last is not None
                and cards == last[0]
                and CardState.UNKNOWN not in cards.values()
                # Later rounds: the troops on the field never stand still.
                and (
                    self._stage.rounds > 1 or float(cv2.absdiff(small, last[1]).mean()) <= MAP_DIFF
                )
            )
            if still or hand.clock() >= until:
                return frame
            last = cards, small
            hand.sleep(LOOK_S)

    def _deploy(self) -> None:
        """Every troop in the hand goes down once, or is left for the next round."""
        hand, stage = self.hand, self._stage
        stage.rounds += 1
        frame = self._settled()
        waiting = in_hand(read_cards(frame))
        self.kinds.update(read_troops(frame, waiting))
        first = front_slots(frame) | {s for s in waiting if self.kinds.get(s) in FRONT_TROOPS}
        stage.front |= first
        if stage.number == 1 and stage.rounds == 1:
            self.record.army = tuple(self.kinds.get(s + 1) for s in range(TROOP_SLOTS))
            self._check_cards(frame, waiting)
        order = sorted(waiting, key=lambda slot: (slot not in first, slot == HERO, slot))
        place = self._second(frame, order) if stage.number == 2 else self._first(frame, order)
        queue, left, before = list(enumerate(order)), [], None
        again: set[int] = set()
        opening = stage.number == 1 and stage.rounds == 1
        while queue:
            index, slot = queue.pop(0)
            if before in first and slot not in first:
                # Only once, and only behind a front that is there with no witch beside it.
                alone = bool(stage.down) and stage.down.keys() <= first
                hand.sleep(self._witches_wait() if opening and alone else WITCHES_AFTER_S)
            before = slot
            point = place(index, slot)
            if point is not None:
                stage.down[slot] = hand.clock()
                self.record.placed(slot, point, stage.down[slot])
                if slot not in first and self.record.witches_wait_s is not None:
                    if self.record.witches_gap_s is None:
                        front = max(at for s, at in stage.down.items() if s in first)
                        self.record.witches_gap_s = stage.down[slot] - front
                # The front ones follow at once to where the game takes a troop.
                queue[:0], left = left, []
                continue
            log.warning(format_event("night_not_placed", stage=stage.number, slot=slot))
            if slot in first and slot not in again:
                again.add(slot)
                left.append((PROVEN, slot))
        stage.placed_at = hand.clock()
        if stage.first_at is None:
            stage.first_at = stage.placed_at

    def _witches_wait(self) -> float:
        """The seconds between the front ones and the witches of this battle. Counts it, once."""
        if self.record.witches_wait_s is not None:
            return WITCHES_AFTER_S
        config, due = self.hand.config, True
        if config.witches_every > 1:
            try:
                due = self.hand.memory.witches_turn(config.witches_every)
            except OSError as exc:
                log.warning(format_event("night_witches_not_counted") + f" - {exc}")
                due = False
        self.record.witches_wait_s = config.witches_after_s if due else WITCHES_AFTER_S
        return self.record.witches_wait_s

    def _first(self, frame: Frame, order: list[int]) -> Callable[[int, int], Point | None]:
        """How the troops of the first stage are placed: outside the red line, further out
        when the game refuses it, then where another one went down or on what is left. A
        refused point is not tried again."""
        stage = self._stage
        outline = find_outline(frame)
        points, spare = first_places(frame, outline, len(order))
        if stage.good:
            # Later rounds stay on the side that worked: the own troops look like buildings.
            points, spare = list(stage.good), [*points, *spare]

        def usable(p: Point) -> bool:
            """The button "Boost Heroes" is there until a troop landed or the battle began."""
            return bool(stage.good) or stage.began or not on_button(p)

        def left(among: list[Point]) -> list[Point]:
            return [p for p in among if p not in stage.refused and usable(p)]

        if not stage.good and len(left([*points, *spare])) < FEW:
            more = left(elsewhere(frame))
            log.info(format_event("night_elsewhere", places=len(more)))
            # The troops stay together: ``points`` are all in one part of the floor.
            if left(points) or not more:
                spare = [*spare, *more]
            else:
                points, spare = more, [*spare, *points]
        if all(p in stage.refused or not usable(p) for p in (*points, *spare)):
            stage.refused.clear()
        log.info(
            format_event(
                "night_deploy",
                stage=1,
                troops=len(order),
                ground=outline.source if outline else "fixed",
                side="left" if points[0].x < MIDDLE.x else "right",
            )
        )

        def following(at: Point, tried: list[Point]) -> Point | None:
            used = [*stage.refused, *tried]
            out = next_out(at)
            if out is not None and out not in used and usable(out):
                return out
            left = (*stage.good, *spare)
            return next((p for p in left if p not in used and usable(p)), None)

        def place(index: int, slot: int) -> Point | None:
            turn = 0 if index == PROVEN else index % len(points)
            wanted = (*points[turn:], *points[:turn], *stage.good, *spare)
            if index == PROVEN:
                wanted = (*stage.good, *wanted)
            free = (p for p in wanted if p not in stage.refused and usable(p))
            point = next(free, None)
            done = None if point is None else self._place(slot, point, following)
            if done is not None and done not in stage.good:
                stage.good.insert(0, done)
            return done

        return place

    def _second(self, frame: Frame, order: list[int]) -> Callable[[int, int], Point | None]:
        """How those of the second stage are placed: each at its own place, after a refusal
        where another one went down or at the next place nobody was refused at."""
        stage = self._stage
        places, spare = second_places(frame)
        if stage.good:
            # Later rounds stay on the side that worked.
            def side(p: Point) -> tuple[bool, bool]:
                return p.x < MIDDLE.x, p.y < MIDDLE.y

            found = [p for p in (*places, *spare) if p not in stage.good]
            same = side(stage.good[0])
            places = [*stage.good, *(p for p in found if side(p) == same)]
            spare = [p for p in found if side(p) != same]
        if all(p in stage.refused for p in (*places, *spare)):
            stage.refused.clear()  # the taps may have been lost: better again than never
        log.info(format_event("night_deploy", stage=2, troops=len(order), places=len(places)))

        def following(_: Point, tried: list[Point]) -> Point | None:
            used = [*stage.refused, *tried]
            proven = next((p for p in stage.good if p not in used), None)
            return proven or next_place(places, used) or next_place(spare, used)

        def place(index: int, slot: int) -> Point | None:
            turn = index % len(places) if places and index != PROVEN else 0
            wanted = [*places[turn:], *places[:turn]]
            point = next_place(stage.good, stage.refused) if index == PROVEN else None
            point = point or next_place(wanted, stage.refused)
            point = point or next_place(spare, stage.refused)
            done = None if point is None else self._place(slot, point, following)
            if done is not None and done not in (*stage.good, *stage.refused):
                stage.good.append(done)
            return done

        return place

    def _frame(self) -> Frame:
        """A fresh frame without the window "Change Troops": nothing else is tapped while it
        is open, and the army is checked before the next battle. Nor with "Boost Troops and
        Spells?" (1.1.2027: it stayed open for the whole battle)."""
        hand = self.hand
        frame = hand.frame()
        while change_window(frame) and self._closed < MAX_CLOSES:
            self._closed += 1
            hand.army_unsure = True
            log.warning(format_event("night_change_troops"))
            hand.tapper.tap("change_close", CHANGE_CLOSE)
            hand.sleep(LOOK_S)
            frame = hand.frame()
        # Not counted in ``_closed``: the place beside the button is not tried again.
        for _ in range(MAX_BOOST_CLOSES):
            if not boost_window(frame):
                break
            log.warning(format_event("night_boost_window"))
            hand.tapper.tap("boost_close", POTION_X)
            hand.sleep(LOOK_S)
            frame = hand.frame()
        return frame

    def _hand_card(self, slot: int) -> tuple[bool | None, Frame]:
        """Whether the card is in the hand on a fresh frame of the battle; None: unsure."""
        for _ in range(3):
            frame = self._frame()
            cards, phase = read_cards(frame), battle_phase(frame)
            state = cards[slot]
            if phase is not None:
                self._known_at = self.hand.clock()
            if phase is Screen.NIGHT_BATTLE:
                self.record.look(cards, self.hand.clock())  # the hero may be out already
            if state is not CardState.UNKNOWN and phase is not None:
                # "0x" is blue for a moment before the card turns grey.
                return state is CardState.READY and card_count(frame, slot) != 0, frame
            self.hand.sleep(LOOK_S)
        return None, frame

    def _choose(self, slot: int, frame: Frame) -> None:
        """Tap the card, unless it is chosen already."""
        if chosen(frame, slot):
            return
        self.hand.tapper.tap("card", card_point(slot))
        if battle_phase(frame) is Screen.NIGHT_SCOUT:
            # Until the battle begins there is a button on the card: no tap on the ground
            # before it is seen that it was not hit.
            self.hand.sleep(LOOK_S)
            self._frame()

    def _place(
        self, slot: int, point: Point, following: Callable[[Point, list[Point]], Point | None]
    ) -> Point | None:
        """Tap the card and the ground until the card shows the troop on the field, for a
        squad with a count until nobody of it is left in the hand. A card that is out already
        is never tapped here: that would use its ability. ``following`` gives the next try
        after a refused point and all that were tried."""
        tried: list[Point] = []
        landed: Point | None = None
        at: Point | None = point
        for _ in range(MAX_GROUND):
            if at is None or len(tried) >= MAX_TRIES:
                break
            ready, frame = self._hand_card(slot)
            if ready is not True:
                return landed or (tried[-1] if tried else None)
            count, closed = card_count(frame, slot), self._closed
            self._choose(slot, frame)
            self.hand.tapper.tap("ground", at)
            still, frame = self._hand_card(slot)
            if still and card_count(frame, slot) == count:
                self.hand.sleep(LOOK_S)  # the card may be late
                still, frame = self._hand_card(slot)
            if still is False:
                return at
            left = card_count(frame, slot)
            if count is not None and left is not None and left < count:
                landed = at
                continue
            if self._closed > closed:
                continue  # the window took the tap: that says nothing about the ground
            tried.append(at)
            log.info(format_event("night_refused", slot=slot, x=at.x, y=at.y))
            if still:
                self._stage.refused.append(at)
            at = following(at, tried)
        return landed

    def _check_cards(self, frame: Frame, waiting: list[int]) -> None:
        """Other troops than the wanted ones: the army is checked before the next battle."""
        squads = {slot for slot in waiting if slot != HERO}
        config = self.hand.config
        if any(same_army(self.kinds, a, squads) for a in (config.troops, config.troops_usual)):
            return
        giants = len(front_slots(frame) & squads)
        other = any(counted(frame, s) for s in squads) or giants != wanted(len(squads))[GIANT]
        if other or self.record.army_failed:
            self.hand.army_unsure = True
            log.warning(format_event("night_other_troops", squads=len(squads), giants=giants))
