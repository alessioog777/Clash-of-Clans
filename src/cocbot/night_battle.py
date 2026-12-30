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
from dataclasses import dataclass

from cocbot.battle_speed import FAST_LOOK, KNOWN_LOOK, find_speed, load_speed_looks
from cocbot.battle_speed import green_button as speed_button
from cocbot.geometry import Frame
from cocbot.night_ability import (
    IDLE_EVERY_S,
    MAX_IDLE_TAPS,
    ONCE_AFTER_S,
    ONCE_BELOW,
    ability_due,
    card_life,
    idle,
    once_due,
)
from cocbot.night_cards import (
    HERO,
    Cards,
    CardState,
    all_placed,
    card_point,
    in_hand,
    read_cards,
)
from cocbot.night_hand import NightHand
from cocbot.night_layout import RETURN_HOME, SPEED
from cocbot.night_placing import LOOK_S, NightPlacing, Stage
from cocbot.night_result import NightEnd, NightStatus
from cocbot.night_search import find_base
from cocbot.night_swap import swap_hero
from cocbot.night_troops import change_troops, read_troops
from cocbot.night_vision import battle_phase, result_screen
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_tap import OVERLAYS
from cocbot.vision import TEMPLATES_DIR

log = logging.getLogger("cocbot.night")

# The camera still moves right after the second stage came.
CAMERA_S = 1.2
# Troops that stayed in the hand are tried again after this, so often per stage.
AGAIN_S = 8.0
MAX_ROUNDS = 4
ABILITY_AFTER_S = 4.0
HERO_AFTER_S = 6.0
ABILITY_EVERY_S = 4.0
MAX_ABILITY_TAPS = 2
MAX_SPEED_TAPS = 2
SPEED_AGAIN_S = 1.5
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


class NightBattle(NightPlacing):
    """One instance per battle."""

    def __init__(self, hand: NightHand) -> None:
        super().__init__(hand)
        self._looks = load_speed_looks(TEMPLATES_DIR)
        self._results = 0

    def fight(self) -> BattleOutcome | None:
        """After "Find Now!" was tapped; ends in the night village or its bonus window. None:
        the game found no opponent, there was no battle."""
        try:
            return self._fight()
        finally:
            if self.record.started_at is not None:
                self.hand.memory.battle_record(self.record.line())

    def _fight(self) -> BattleOutcome | None:
        hand = self.hand
        if not find_base(hand):
            return None
        self.record.hero_hold_s = self._hero_hold()
        until = hand.clock() + BATTLE_S
        self._known_at = hand.clock()
        self.kinds.update(change_troops(hand, self._settled, self._frame, self.record))
        self._known_at = hand.clock()  # the changes may have taken half a minute
        self._deploy()
        while not self._watch(self._frame()):
            if hand.clock() >= until:
                hand.lost(hand.frame(), "the battle did not end")
            hand.sleep(LOOK_S)
        return self._home()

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
            if not stage.began and not stage.good:
                stage.rounds = 0  # nobody is down, and the button is gone: all tries again
            stage.began = True
        cards = read_cards(frame)
        if phase is Screen.NIGHT_BATTLE:
            self.record.look(cards, now)
            for slot, state in cards.items():
                if slot != HERO and state in (CardState.PLACED, CardState.USED):
                    self.record.life(slot, card_life(frame, slot))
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
            self._abilities(frame, cards, now)
        return False

    def _next_stage(self) -> None:
        log.info(format_event("night_stage", number=2))
        self._stage = Stage(2)
        self.record.next_stage(self.hand.clock())
        self.hand.sleep(CAMERA_S)
        if self.hand.config.swap_hero:
            self.record.second_hero = swap_hero(self.hand)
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

    def _abilities(self, frame: Frame, cards: Cards, now: float) -> None:
        stage = self._stage
        late = self._late(cards)
        for slot, state in cards.items():
            if state is not CardState.PLACED:
                continue
            if slot != HERO and slot not in self.kinds:
                self.kinds.update(read_troops(frame, [slot]))
            taps, last = stage.abilities.get(slot, (0, now - ABILITY_EVERY_S))
            if slot != HERO and idle(frame, slot):
                # A mortar with nothing in its reach, read or not: back to a cart.
                again = taps == 0 or now - last >= IDLE_EVERY_S
                if again and taps < MAX_IDLE_TAPS and not self._ability(slot, now, stuck=True):
                    return
                continue
            once = ONCE_AFTER_S.get(self.kinds.get(slot, ""))
            if once is not None:
                down = stage.down.get(slot, stage.placed_at)
                if taps == 0 and now - down >= once and not self._ability(slot, now):
                    return
                continue
            by_life = self.hand.config.ability_by_life and slot != HERO
            fast = stage.number in self.record.fast
            if by_life and (name := self.kinds.get(slot, "")) in ONCE_BELOW:
                due = taps == 0 and once_due(name, card_life(frame, slot), fast=fast)
                if due and not self._ability(slot, now):
                    return
                continue
            if now - last < ABILITY_EVERY_S:
                continue
            wait = HERO_AFTER_S if slot == HERO else ABILITY_AFTER_S
            if not by_life and now - stage.placed_at < wait:
                continue
            # Not from ``placed_at``: every new try of a refused troop would start it again.
            first_at = stage.placed_at if stage.first_at is None else stage.first_at
            if by_life:
                if not ability_due(
                    card_life(frame, slot),
                    now - first_at,
                    stage=stage.number,
                    giant=slot in stage.front,
                    late=slot in self._late_half(cards),
                    fast=fast,
                ):
                    continue
            elif slot in late and now - first_at < wait + self.hand.config.ability_spread_s:
                continue
            if slot == HERO and not self.record.hero_may(now):
                continue
            # With other troops a card that is not read may be a cannon cart: never twice.
            unread = bool(self.hand.config.troops) and slot not in self.kinds
            if slot != HERO and taps >= (1 if unread else MAX_ABILITY_TAPS):
                continue
            if not self._ability(slot, now):
                return

    def _ability(self, slot: int, now: float, stuck: bool = False) -> bool:
        """Tap the card. False: the squad has fallen, has a target again (``stuck``) or a new
        stage begun since the look before."""
        stage = self._stage
        fresh = self._frame()
        if (
            battle_phase(fresh) is not Screen.NIGHT_BATTLE
            or read_cards(fresh)[slot] is not CardState.PLACED
            or (stuck and not idle(fresh, slot))
        ):
            return False
        # Counted before the tap: that of a cannon cart must not come twice by mistake.
        stage.abilities[slot] = stage.abilities.get(slot, (0, now))[0] + 1, now
        self.hand.tapper.tap("card", card_point(slot))
        if slot == HERO:
            self.record.hero_tapped = True
            return True
        left = card_life(fresh, slot)
        self.record.abilities.append((slot, stage.number, now, left))
        shown = None if left is None else round(left, 2)
        log.info(format_event("night_ability", slot=slot, life=shown, idle=stuck))
        return True

    def _late(self, cards: Cards) -> set[int]:
        """The squads whose abilities wait for the second half of the base: the later half
        of them, until the first squad has fallen (a dead squad has no ability any more).
        Never a giant: he falls first (115 times in 393 battles before he used it). In the
        second stage a squad that fell in the first one counts: nobody waits."""
        squads = [s for s, state in cards.items() if s != HERO and state is not CardState.EMPTY]
        if any(cards[slot] is CardState.DEAD for slot in squads):
            return set()
        return self._late_half(cards)

    def _late_half(self, cards: Cards) -> set[int]:
        squads = [s for s, state in cards.items() if s != HERO and state is not CardState.EMPTY]
        return set(squads[(len(squads) + 1) // 2 :]) - self._stage.front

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
