"""The step of a battle that changes the siege card from the clan castle's banner to the
Battle Blimp (``SiegeOut``, mixed into ``Battle``); ``siege_look`` finds the pictures.

A filled clan castle puts its banner on the siege card: deployed like that its troops walk
in from the edge, in the Battle Blimp they fly to the town hall. The change is made before
the first spell or troop, and only when it is needed. Whatever goes wrong is harmless: no
tap of this module can fall on the map (``AttackTapper.siege_swap``, ``siege_pick``), it
ends within ``SIEGE_S``, and the plan then puts the banner itself down.
"""

import logging
from collections.abc import Callable
from dataclasses import replace

from cocbot.attack_layout import SIEGE_CLOSES, SIEGE_TRIES
from cocbot.attack_plan import AttackPlan, Timing
from cocbot.attack_tap import AttackTapper, Outcome, Sight
from cocbot.siege_look import BANNER, BLIMP
from cocbot.supervisor import format_event
from cocbot.troop_bar import SlotKind, TroopBar

log = logging.getLogger("cocbot.attack")

# The change takes 6 s at most: the last input or look starts within this time.
SIEGE_S = 5.2
# How long one tap is tried, and how long it may take to show its effect.
TAP_S = 1.0
# A second try starts only with this much time left; the last part is for closing, with
# time for a second tap when the first one is lost.
TRY_S = 3.2
CLOSE_S = 2.2


def with_blimp(bar: TroopBar) -> TroopBar:
    """``bar`` with the banner's card named after the blimp."""
    slots = (replace(s, unit=BLIMP) if s.unit == BANNER else s for s in bar.slots)
    return replace(bar, slots=tuple(slots))


class SiegeOut:
    _tapper: AttackTapper
    _timing: Timing
    _sleep: Callable[[float], None]
    _clock: Callable[[], float]
    _sight: Callable[[], Sight]
    # The change was tried, and the card was not seen to show the blimp.
    _siege_failed = False

    def _change_siege(self, plan: AttackPlan) -> None:
        tapper, reference = self._tapper, self._tapper.reference
        sieges = [s for s in reference.slots if s.kind is SlotKind.SIEGE] if reference else []
        if (
            reference is None
            or tapper.committed
            or [slot.unit for slot in sieges] != [BANNER]
            or all(step.unit != BLIMP for step in plan.steps)
        ):
            return
        start = self._clock()
        changed = self._swap_siege(start + SIEGE_S)
        if changed:
            tapper.reference = with_blimp(reference)
        self._siege_failed = not changed
        seconds = f"{self._clock() - start:.1f}"
        log.info(format_event("attack_siege", changed=changed, seconds=seconds))

    def _swap_siege(self, end: float) -> bool:
        """Whether the card shows the blimp on a lit enemy village at the end."""
        tapper = self._tapper
        choosing = end - CLOSE_S
        picked = False
        for number in range(SIEGE_TRIES):
            if number and self._clock() > end - TRY_S:
                break
            sight = tapper.look()
            if self._is_blimp(sight):
                return True
            if not self._is_open(sight) and not (
                self._siege_tap(tapper.siege_swap, choosing)
                and self._siege_shows(self._is_open, choosing)
            ):
                continue
            if not self._siege_tap(lambda: tapper.siege_pick(BLIMP), choosing):
                # No blimp to choose: another try would not find one either.
                break
            picked = True
            if self._siege_shows(self._is_blimp, choosing):
                return True
        # The tap on the blimp may only be slow: the banner waits for it as long as it can.
        if picked and self._siege_shows(self._is_blimp, choosing, choosing - self._clock()):
            return True
        return self._close_siege(end, picked)

    def _close_siege(self, end: float, picked: bool) -> bool:
        """Close the window with its banner while it is open; whether the card shows the
        blimp after all. ``picked``: the blimp was tapped, and may still show up."""
        tapper = self._tapper
        closing = 0
        while True:
            sight = tapper.look()
            if self._is_blimp(sight):
                return True
            is_open = self._is_open(sight)
            if not is_open and (closing or not picked):
                return False
            if self._clock() >= end and (closing or not is_open):
                return False
            if is_open and closing < SIEGE_CLOSES:
                closing += 1
                if self._siege_tap(lambda: tapper.siege_pick(BANNER), end):
                    self._siege_shows(lambda now: now.clear, end)
            else:
                self._sleep(self._timing.poll_interval_s)

    def _late_blimp(self) -> None:
        """Name the card after the blimp when it shows it only now, after a change that
        seemed to fail: under the banner's name neither step of the plan would find it."""
        reference = self._tapper.reference
        if self._siege_failed and reference is not None and self._is_blimp(self._sight()):
            self._tapper.reference = with_blimp(reference)
            log.info(format_event("attack_siege_late", unit=BLIMP))

    def _is_open(self, sight: Sight) -> bool:
        return self._tapper.siege_choices(sight.frame) is not None

    @staticmethod
    def _is_blimp(sight: Sight) -> bool:
        return sight.clear and sight.bar is not None and sight.bar.slot(BLIMP) is not None

    def _siege_tap(self, action: Callable[[], Outcome], end: float) -> bool:
        """``action`` until it is sent; False when it stays refused."""
        end = min(end, self._clock() + TAP_S)
        while not action().sent:
            if self._clock() >= end:
                return False
            self._sleep(self._timing.poll_interval_s)
        return True

    def _siege_shows(self, done: Callable[[Sight], bool], end: float, wait: float = TAP_S) -> bool:
        end = min(end, self._clock() + wait)
        while True:
            self._sleep(self._timing.poll_interval_s)
            if done(self._tapper.look()):
                return True
            if self._clock() >= end:
                return False
