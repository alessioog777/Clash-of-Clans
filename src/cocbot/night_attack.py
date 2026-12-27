"""The battles of one trip (the hook ``NightFlow.battles``).

Starts in the night village and ends there, or in its star bonus window. A battle is
written to ``logs/night.json`` before "Find Now!" is tapped. No battle without the wanted
army (checked once per trip, and again when a battle showed other troops), over the limits,
after the star bonus of the day is earned (``until_star_bonus``), after two poor battles in a
row, after ``MAX_EMPTY`` searches that found no opponent, or once a stop was asked for.
"""

import logging
from collections.abc import Callable

from cocbot.geometry import Frame, Point
from cocbot.night_army import NightArmy
from cocbot.night_battle import BattleOutcome, NightBattle
from cocbot.night_hand import NightHand
from cocbot.night_layout import BATTLE_BUTTON, FIND_NOW, FIND_NOW_POINT
from cocbot.night_result import BattleSummary, NightEnd
from cocbot.night_vision import (
    green_button,
    night_village_shown,
    star_bonus_okay,
    star_counter,
    star_counter_gone,
    start_window,
)
from cocbot.state import Screen
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.night")

# Fewer stars than this is a poor battle: not even half of the first base fell.
POOR_STARS = 1
MAX_POOR = 2
# So often per trip the game may find no opponent. Each search takes a minute.
MAX_EMPTY = 3
EARNED = "the star bonus is earned"


def battle_button(frame: Frame) -> Point | None:
    return BATTLE_BUTTON if night_village_shown(frame) else None


def find_now(frame: Frame) -> Point | None:
    if start_window(frame) is None or not green_button(frame, FIND_NOW):
        return None
    return FIND_NOW_POINT


class NightAttacker:
    """One instance per trip; called with how many battles are allowed at most."""

    def __init__(
        self,
        hand: NightHand,
        *,
        stop_wanted: Callable[[], bool] = lambda: False,
        fight: Callable[[], BattleOutcome | None] | None = None,
    ) -> None:
        self.hand = hand
        self._stop_wanted = stop_wanted
        self._fight = fight or (lambda: NightBattle(hand).fight())
        hand.army_unsure = True

    def __call__(self, limit: int) -> BattleSummary:
        hand, cfg = self.hand, self.hand.config
        fought = stars = poor = empty = 0
        while fought < limit:
            why = self._why_not(fought)
            if why:
                hand.note(f"battles: {why}")
                break
            if not self._start():
                break
            fought += 1
            log.info(format_event("night_fight", number=fought, limit=limit))
            try:
                outcome = self._fight()
            except NightEnd:
                # The trip ends here and no summary gets back: it was fought all the same.
                hand.result.battles += fought
                hand.result.stars += stars
                raise
            if outcome is None:
                fought, empty = fought - 1, empty + 1
                self._not_fought(empty)
                if empty >= MAX_EMPTY:
                    break
                continue
            stars += outcome.stars or 0
            log.info(format_event("night_attack", number=fought, limit=limit, stars=outcome.stars))
            self._back_in_village()
            poor = poor + 1 if (outcome.stars or 0) < POOR_STARS else 0
            if poor >= MAX_POOR:
                hand.note("battles: two poor ones in a row")
                break
            if cfg.max_battles_per_day <= hand.memory.battles_today():
                break
        return BattleSummary(fought, stars, no_opponent=empty >= MAX_EMPTY)

    def _not_fought(self, empty: int) -> None:
        """No opponent was found: the battle written down before the search was none."""
        log.warning(format_event("night_no_opponent", number=empty, limit=MAX_EMPTY))
        try:
            self.hand.memory.no_battle()
        except OSError as exc:
            # It counts for the limit of the day, nothing more.
            log.warning(format_event("night_log_failed") + f" - {exc}")
        self._back_in_village()

    def _why_not(self, fought: int) -> str:
        hand, cfg = self.hand, self.hand.config
        if self._stop_wanted():
            return "a stop is wanted"
        if hand.memory.battles_today() >= cfg.max_battles_per_day:
            return "the limit of the day is reached"
        if not cfg.until_star_bonus:
            return ""
        counter = star_counter(hand.frame())
        if counter is None:
            if hand.wait(star_counter_gone, 0.0)[1]:
                return EARNED
            # It is there and was not read: one battle at most.
            return "the star counter was not read" if fought else ""
        return EARNED if counter[0] >= counter[1] else ""

    def _open(self) -> None:
        """The window "Start Attack", from the village."""
        hand = self.hand
        if hand.press("battle", battle_button) is None:
            hand.lost(hand.frame(), "the Battle button is not shown")
        frame, there = hand.wait_screen(Screen.NIGHT_START_ATTACK)
        if not there:
            hand.lost(frame, "the window Start Attack did not open")

    def _start(self) -> bool:
        hand = self.hand
        self._open()
        if hand.army_unsure:
            why = NightArmy(hand).ensure()
            village = hand.screen(hand.frame()) is Screen.NIGHT_VILLAGE
            if why:
                hand.note(f"battles: {why}")
                if not village:
                    hand.close("x_start", start_window, Screen.NIGHT_VILLAGE)
                return False
            hand.army_unsure = False
            if village:
                self._open()
        if hand.press("find_now", find_now, before=hand.memory.battle) is None:
            hand.note("battles: Find Now is not offered")
            hand.close("x_start", start_window, Screen.NIGHT_VILLAGE)
            return False
        return True

    def _back_in_village(self) -> None:
        """The bonus window may come up a moment after the village."""
        hand = self.hand
        frame, there = hand.wait_screen(Screen.NIGHT_VILLAGE, Screen.NIGHT_STAR_BONUS)
        if there:
            hand.sleep(1.0)
            frame = hand.frame()
        if hand.screen(frame) is Screen.NIGHT_STAR_BONUS:
            hand.close("bonus_okay", star_bonus_okay, Screen.NIGHT_VILLAGE)
