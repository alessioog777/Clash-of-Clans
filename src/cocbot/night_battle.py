"""One night battle, from the scouted base to "Return Home".

Each of the two stages: every troop in the hand goes down at the lower left outside the
base, the giant and the hero first. A card that stays in the hand is tried again: further out
in the first stage (``night_first``), at another place in the second (``night_second``),
where a refused place is not tried twice. After that the squads' abilities once
(half of them later: ``ability_spread_s``), the hero's whenever it is loaded (or held back:
``hero_hold_s``), and the speed button.

The speed button "1x" is pressed only once ALL troops of the stage were seen on the field
on two frames in a row (the owner's rule), and never when it says anything but "1x".
"Surrender" and "End Battle" are outside of every band of the tapper.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

import cv2

from cocbot.battle_speed import FAST_LOOK, KNOWN_LOOK, find_speed, load_speed_looks
from cocbot.battle_speed import green_button as speed_button
from cocbot.geometry import Frame, Point
from cocbot.night_army import GIANT, wanted
from cocbot.night_cards import (
    HERO,
    Cards,
    CardState,
    all_placed,
    card_count,
    card_point,
    chosen,
    counted,
    front_slots,
    in_hand,
    read_cards,
)
from cocbot.night_first import first_places, next_out
from cocbot.night_ground import MIDDLE, find_outline
from cocbot.night_hand import NightHand
from cocbot.night_layout import CHANGE_CLOSE, RETURN_HOME, SPEED
from cocbot.night_record import BattleRecord
from cocbot.night_result import NightEnd, NightStatus
from cocbot.night_second import next_place, second_places
from cocbot.night_vision import battle_phase, change_window, result_screen
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_tap import OVERLAYS
from cocbot.vision import TEMPLATES_DIR

log = logging.getLogger("cocbot.night")

FIND_S = 60.0
SETTLE_S = 6.0
# The camera still moves right after the second stage came.
CAMERA_S = 1.2
MAP_DIFF = 2.0
# Between the giant with the hero and the witches behind them.
WITCHES_AFTER_S = 1.2
MAX_TRIES = 6
# Taps on the ground for one card: a squad with a count needs one for each troop.
MAX_GROUND = 16
# The window "Change Troops" is closed so often in one battle at most.
MAX_CLOSES = 12
# Troops that stayed in the hand are tried again after this, so often per stage.
AGAIN_S = 8.0
MAX_ROUNDS = 4
ABILITY_AFTER_S = 4.0
HERO_AFTER_S = 6.0
ABILITY_EVERY_S = 4.0
MAX_ABILITY_TAPS = 2
MAX_SPEED_TAPS = 2
SPEED_AGAIN_S = 1.5
LOOK_S = 0.3
# Both stages with their waits last at most 60 + 120 + 60 + 120 s.
BATTLE_S = 420.0
UNKNOWN_S = 60.0
# The stars of the result come one by one.
STARS_S = 3.0
NIGHT_AGAIN = (Screen.NIGHT_VILLAGE, Screen.NIGHT_STAR_BONUS)


@dataclass(frozen=True)
class BattleOutcome:
    # None: not read.
    stars: int | None
    stages: int


@dataclass
class Stage:
    """What is known about the stage that goes on. A new one starts with nothing."""

    number: int
    placed_at: float = 0.0
    # The first time troops went down; a later try does not move it.
    first_at: float | None = None
    rounds: int = 0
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
    speed_taps: int = 0
    speed_at: float = 0.0
    speed_done: bool = False


class NightBattle:
    """One instance per battle."""

    def __init__(self, hand: NightHand) -> None:
        self.hand = hand
        self._looks = load_speed_looks(TEMPLATES_DIR)
        self._stage = Stage(1)
        self.record = BattleRecord(hand.config.hero_hold_s)
        self._results = 0
        self._known_at = 0.0
        self._closed = 0

    def fight(self) -> BattleOutcome:
        """After "Find Now!" was tapped; ends in the night village or its bonus window."""
        try:
            return self._fight()
        finally:
            if self.record.started_at is not None:
                self.hand.memory.battle_record(self.record.line())

    def _fight(self) -> BattleOutcome:
        hand = self.hand
        frame, there = hand.wait_screen(Screen.NIGHT_SCOUT, timeout_s=FIND_S)
        if not there:
            hand.lost(frame, "no village to attack was found")
        until = hand.clock() + BATTLE_S
        self._known_at = hand.clock()
        self._deploy()
        while not self._watch(self._frame()):
            if hand.clock() >= until:
                hand.lost(hand.frame(), "the battle did not end")
            hand.sleep(LOOK_S)
        return self._home()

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
        first = front_slots(frame)
        if stage.number == 1 and stage.rounds == 1:
            self._check_cards(frame, waiting)
        order = sorted(waiting, key=lambda slot: (slot not in first, slot == HERO, slot))
        place = self._second(frame, order) if stage.number == 2 else self._first(frame, order)
        for index, slot in enumerate(order):
            if index and slot not in first and order[index - 1] in first:
                hand.sleep(WITCHES_AFTER_S)
            point = place(index, slot)
            if point is None:
                log.warning(format_event("night_not_placed", stage=stage.number, slot=slot))
            else:
                self.record.placed(slot, point, hand.clock())
        stage.placed_at = hand.clock()
        if stage.first_at is None:
            stage.first_at = stage.placed_at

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
        if all(p in stage.refused for p in (*points, *spare)):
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
            if out is not None and out not in used:
                return out
            return next((p for p in (*stage.good, *spare) if p not in used), None)

        def place(index: int, slot: int) -> Point | None:
            turn = index % len(points)
            wanted = (*points[turn:], *points[:turn], *stage.good, *spare)
            point = next((p for p in wanted if p not in stage.refused), None)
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
            turn = index % len(places) if places else 0
            point = next_place([*places[turn:], *places[:turn]], stage.refused)
            point = point or next_place(spare, stage.refused)
            done = None if point is None else self._place(slot, point, following)
            if done is not None and done not in (*stage.good, *stage.refused):
                stage.good.append(done)
            return done

        return place

    def _frame(self) -> Frame:
        """A fresh frame without the window "Change Troops": nothing else is tapped while it
        is open, and the army is checked before the next battle."""
        hand = self.hand
        frame = hand.frame()
        while change_window(frame) and self._closed < MAX_CLOSES:
            self._closed += 1
            hand.army_unsure = True
            log.warning(format_event("night_change_troops"))
            hand.tapper.tap("change_close", CHANGE_CLOSE)
            hand.sleep(LOOK_S)
            frame = hand.frame()
        return frame

    def _hand_card(self, slot: int) -> tuple[bool | None, Frame]:
        """Whether the card is in the hand on a fresh frame of the battle; None: unsure."""
        for _ in range(3):
            frame = self._frame()
            cards, phase = read_cards(frame), battle_phase(frame)
            state = cards[slot]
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
        giants = len(front_slots(frame) & squads)
        if any(counted(frame, s) for s in squads) or giants != wanted(len(squads))[GIANT]:
            self.hand.army_unsure = True
            log.warning(format_event("night_other_troops", squads=len(squads), giants=giants))

    # -- the fight ---------------------------------------------------------------------
    def _watch(self, frame: Frame) -> bool:
        """One look at the running battle; True once its result is shown."""
        hand, stage = self.hand, self._stage
        now = hand.clock()
        if result_screen(frame) is not None:
            self._known_at = now
            self._results += 1
            return self._results >= 2
        self._results = 0
        phase = battle_phase(frame)
        if phase is None:
            self._unknown(frame, now)
        else:
            self._known_at = now
        if phase is Screen.NIGHT_SCOUT and stage.began and stage.number == 1:
            stage.scouts += 1
            if stage.scouts >= 2:
                self._next_stage()
            return False
        stage.scouts = 0
        if phase is Screen.NIGHT_BATTLE:
            stage.began = True
        cards = read_cards(frame)
        if phase is Screen.NIGHT_BATTLE:
            self.record.look(cards, now)
        waiting = in_hand(cards)
        if phase is not None and waiting:
            stage.complete = 0
            if stage.rounds < MAX_ROUNDS and now - stage.placed_at >= AGAIN_S:
                self._deploy()
                return False
        elif stage.complete < 2:
            stage.complete = stage.complete + 1 if phase and all_placed(cards) else 0
        else:
            self._speed(frame, now)
        if phase is Screen.NIGHT_BATTLE:
            self._abilities(cards, now)
        return False

    def _next_stage(self) -> None:
        log.info(format_event("night_stage", number=2))
        self._stage = Stage(2)
        self.record.next_stage(self.hand.clock())
        self.hand.sleep(CAMERA_S)
        self._deploy()

    def _unknown(self, frame: Frame, now: float) -> None:
        if now - self._known_at < UNKNOWN_S / 10:
            return
        screen = self.hand.screen(frame)
        if screen in OVERLAYS or screen in NIGHT_AGAIN:
            raise NightEnd(NightStatus.SKIPPED, f"the battle was left: {screen.value}")
        if now - self._known_at >= UNKNOWN_S:
            self.hand.lost(frame, "the battle is not shown any more")

    def _speed(self, frame: Frame, now: float) -> None:
        """Only called while every troop of the stage is out."""
        stage = self._stage
        if not self.hand.config.speed_up or stage.speed_done:
            return
        seen = find_speed(frame, SPEED, self._looks)
        if stage.speed_taps and now - stage.speed_at < SPEED_AGAIN_S:
            return
        if seen.look != KNOWN_LOOK or seen.rect is None or seen.center is None:
            # Not readable on this frame: the next one may be, and only "1x" is tapped.
            if stage.speed_taps and seen.look == FAST_LOOK:
                stage.speed_done = True
                log.info(format_event("night_speed", stage=stage.number, look=seen.look))
            return
        self.record.fast.pop(stage.number, None)
        if stage.speed_taps >= MAX_SPEED_TAPS:
            stage.speed_done = True
            return
        if speed_button(frame, seen.rect):
            stage.speed_taps += 1
            stage.speed_at = now
            self.hand.tapper.tap("speed", seen.center)
            self.record.fast[stage.number] = now

    def _abilities(self, cards: Cards, now: float) -> None:
        stage = self._stage
        late = self._late(cards)
        for slot, state in cards.items():
            if state is not CardState.PLACED:
                continue
            taps, last = stage.abilities.get(slot, (0, now - ABILITY_EVERY_S))
            wait = HERO_AFTER_S if slot == HERO else ABILITY_AFTER_S
            if now - stage.placed_at < wait or now - last < ABILITY_EVERY_S:
                continue
            # Not from ``placed_at``: every new try of a refused troop would start it again.
            first_at = stage.placed_at if stage.first_at is None else stage.first_at
            if slot in late and now - first_at < wait + self.hand.config.ability_spread_s:
                continue
            if slot == HERO and not self.record.hero_may(now):
                continue
            if slot != HERO and taps >= MAX_ABILITY_TAPS:
                continue
            # A squad may have fallen or a new stage begun since the look before.
            fresh = self._frame()
            if (
                battle_phase(fresh) is not Screen.NIGHT_BATTLE
                or read_cards(fresh)[slot] is not CardState.PLACED
            ):
                return
            self.hand.tapper.tap("card", card_point(slot))
            stage.abilities[slot] = taps + 1, now
            if slot == HERO:
                self.record.hero_tapped = True

    @staticmethod
    def _late(cards: Cards) -> set[int]:
        """The squads whose abilities wait for the second half of the base: the later half
        of them, until the first squad has fallen (a dead squad has no ability any more).
        In the second stage a squad that fell in the first one counts: nobody waits."""
        squads = [s for s, state in cards.items() if s != HERO and state is not CardState.EMPTY]
        if any(cards[slot] is CardState.DEAD for slot in squads):
            return set()
        return set(squads[(len(squads) + 1) // 2 :])

    # -- the end -----------------------------------------------------------------------
    def _home(self) -> BattleOutcome:
        hand = self.hand
        hand.sleep(STARS_S)
        seen = result_screen(hand.frame())
        outcome = BattleOutcome(None if seen is None else seen.stars, self._stage.number)
        self.record.stars = outcome.stars
        log.info(format_event("night_battle", stars=outcome.stars, stages=outcome.stages))
        hand.close(
            "return_home",
            lambda frame: RETURN_HOME if result_screen(frame) is not None else None,
            *NIGHT_AGAIN,
        )
        return outcome
