"""The step of a battle that changes the siege card (``SiegeOut``, mixed into ``Battle``);
``siege_look`` finds the pictures.

A filled clan castle may put its banner on the siege card: deployed like that its troops walk
in from the edge, the Stone Slammer flies to defenses and lets them out where it falls or
lands. The game also remembers the machine that was chosen last: a Battle Blimp left there by
the trial (``siege_trial``) or by the user is changed back, and so is the Flame Flinger, which
the game puts there when a donated machine is used up. While that trial is on, the window
is opened in each of its battles, and it says which of the two machines goes.

The change is made before the first spell or troop. Whatever goes wrong is harmless: no tap of
this module can fall on the map (``AttackTapper.siege_swap``, ``siege_pick``), it ends within
``SIEGE_S``, the window is closed without a change if possible (``_closing_tap``; also when a slow
game opens it only later: ``_close_late_window``), and the plan then puts down what the card shows:
the banner and each machine of ``CHOICES`` have a step.
"""

import logging
from collections.abc import Callable, Collection
from dataclasses import replace
from functools import partial

from cocbot.attack_cards import units_of
from cocbot.attack_layout import SIEGE_CLOSES, SIEGE_TRIES
from cocbot.attack_plan import AttackPlan, Timing
from cocbot.attack_tap import AttackTapper, Outcome, Sight
from cocbot.siege_look import BANNER, CHOICES, OUTSIDE, SLAMMER, siege_card
from cocbot.siege_trial import LATE, NO_WINDOW, SIDES, SiegeTrial
from cocbot.supervisor import format_event
from cocbot.troop_bar import TroopBar

log = logging.getLogger("cocbot.attack")

# The change takes 6 s at most: the last input or look starts within this time.
SIEGE_S = 5.2
# How long one tap is tried, and how long it may take to show its effect.
TAP_S = 1.0
# A second try starts only with this much time left; the last part is for closing, with
# time for a second tap when the first one is lost.
TRY_S = 3.2
CLOSE_S = 2.2
# So long after the last tap on the green button its window may still open. A second tap would
# close it again, or open it once more: only the banner is worth one.
OPEN_S = 2.0
# How long the choices of the open window are looked at until two looks agree.
OFFER_S = 1.0
# A machine is changed for another one only so soon after the village was found: the battle
# starts by itself after 30 s. On 30.12. the first troop went out 14 s after the troop bar was
# read, and the change takes up to 6 s more. (The banner is always changed.)
LATEST_S = 10.0


def with_siege(bar: TroopBar, old: str, new: str) -> TroopBar:
    """``bar`` with the card of ``old`` named ``new``."""
    slots = (replace(s, unit=new) if s.unit == old else s for s in bar.slots)
    return replace(bar, slots=tuple(slots))


class SiegeOut:
    _tapper: AttackTapper
    _timing: Timing
    _sleep: Callable[[float], None]
    _clock: Callable[[], float]
    _sight: Callable[[], Sight]
    _counted: bool
    # The comparison of two machines this battle may take part in, and the earliest time the
    # countdown of the village can have started (None: not known). ``Attack`` sets both.
    siege_trial: SiegeTrial | None = None
    enemy_at: float | None = None
    # The change was tried, and the card was not seen to show the machine.
    _siege_failed = False
    # The green button was tapped, how many taps were to close the window, and when the last was.
    _siege_asked = False
    _siege_closings = 0
    _siege_closed_at = 0.0
    # A tap on the machine that is chosen already did not close the window.
    _siege_dull = False
    # The window was closed with another machine than the one that was there before.
    _siege_other = False

    def _change_siege(self, plan: AttackPlan) -> None:
        reference = self._tapper.reference
        if reference is None or self._tapper.committed:
            return
        start = siege_card(reference)
        late = self.enemy_at is not None and self._clock() - self.enemy_at > LATEST_S
        trial = None if self._counted else self.siege_trial
        if trial is not None and not trial.begin(plan, units_of(reference), start):
            trial = None
        if trial is not None and late:
            trial.without(LATE)
            trial = None
        planned = any(step.unit == SLAMMER for step in plan.steps)
        if start is None or (
            trial is None and (start == SLAMMER or not planned or (start != BANNER and late))
        ):
            return
        begun = self._clock()
        shown = self._swap_siege(start, trial, begun + SIEGE_S)
        if shown is not None:
            self._name_siege(start, shown)
        self._siege_failed = shown is None
        fields = {"start": start, "card": shown or "-"}
        if trial is not None and trial.entry is not None:
            fields["trial"] = trial.entry.assigned or trial.entry.why
        seconds = f"{self._clock() - begun:.1f}"
        changed = shown is not None
        log.info(format_event("attack_siege", changed=changed, **fields, seconds=seconds))

    def _name_siege(self, old: str, new: str) -> None:
        assert self._tapper.reference is not None
        self._tapper.reference = with_siege(self._tapper.reference, old, new)
        if self.siege_trial is not None:
            self.siege_trial.shows(new)

    def _swap_siege(self, start: str, trial: SiegeTrial | None, end: float) -> str | None:
        """What the card shows on a lit enemy village at the end when that is what was wanted:
        the Slammer, or the choice of ``trial``. Else None."""
        tapper = self._tapper
        wanted = None if trial is not None else SLAMMER
        if trial is not None:
            trial.without(NO_WINDOW)
        choosing = end - CLOSE_S
        picked = False
        # Until then something that was tapped may still show up.
        pending = self._clock()
        for number in range(SIEGE_TRIES):
            if number and self._clock() > end - TRY_S:
                break
            sight = tapper.look()
            if wanted is not None and self._is_card(wanted, sight):
                return wanted
            if not self._is_open(sight):
                if self._siege_asked and start != BANNER:
                    break
                if not self._siege_tap(partial(tapper.siege_swap, start), choosing):
                    continue
                self._siege_asked = True
                pending = min(end, self._clock() + OPEN_S)
                wait = TAP_S if start == BANNER else OPEN_S
                if not self._siege_shows(self._is_open, choosing, wait):
                    continue
            if wanted is None and trial is not None:
                offered = self._offered()
                if offered is None:
                    continue
                wanted = trial.choose(offered)
            assert wanted is not None
            if not self._siege_tap(partial(tapper.siege_pick, wanted), choosing):
                # No such machine to choose: another try would not find one either.
                break
            pending = end
            if self._siege_shows(partial(self._is_card, wanted), choosing):
                return wanted
            if wanted == start:
                # Nothing is to be changed: only the window has to go, in another way.
                self._siege_dull = True
                break
            picked = True
        # The tap on the machine may only be slow: the closing waits for it as long as it can.
        if picked and wanted is not None:
            wait = choosing - self._clock()
            if self._siege_shows(partial(self._is_card, wanted), choosing, wait):
                return wanted
        return self._close_siege(start, wanted, end, pending)

    def _offered(self) -> Collection[str] | None:
        """What the open window offers; None when it is gone. Its cards may still come in: so
        both machines, or what two looks in a row say."""
        end = self._clock() + OFFER_S
        before: set[str] | None = None
        while True:
            choices = self._tapper.siege_choices(self._tapper.look().frame)
            now = None if choices is None else set(choices)
            if now is not None and (now >= set(SIDES) or now == before):
                return now
            if self._clock() >= end:
                return now
            before = now
            self._sleep(self._timing.poll_interval_s)

    def _close_siege(
        self, start: str, wanted: str | None, end: float, pending: float
    ) -> str | None:
        """Close the window while it is open; what the card shows if that is ``wanted`` after
        all. Until ``pending`` it may still open or change."""
        tapper = self._tapper
        while True:
            sight = tapper.look()
            # After a tap on another machine the card may show the old one a little longer.
            old = self._siege_other and wanted == start
            if wanted is not None and not old and self._is_card(wanted, sight):
                return wanted
            choices = tapper.siege_choices(sight.frame)
            closing = self._siege_closings
            if choices is None and (closing or self._clock() >= pending):
                return None
            if choices is not None and closing and self._clock() >= end:
                return None
            if choices is not None and closing < SIEGE_CLOSES:
                unit = self._closing_tap(start, choices)
                self._siege_closings += 1
                if self._siege_tap(partial(tapper.siege_pick, unit), end):
                    self._closed_with(unit, start)
                    self._siege_shows(lambda now: now.clear, end)
            else:
                self._sleep(self._timing.poll_interval_s)

    def _closing_tap(self, shown: str, choices: Collection[str]) -> str:
        """Where the next tap goes that is to close the window: on the machine ``shown`` on the
        card, then beside the window (seen live on 30.12. to close it), and at last, before the
        whole battle is lost, on another machine."""
        same = [shown] if shown in choices else []
        other = [unit for unit in CHOICES if unit in choices and unit != shown]
        first = [] if self._siege_dull else same
        ways = [*first, OUTSIDE, OUTSIDE, *other[:1], *same, OUTSIDE]
        return ways[min(self._siege_closings, len(ways) - 1)]

    def _closed_with(self, unit: str, shown: str) -> None:
        self._siege_closed_at = self._clock()
        self._siege_other = self._siege_other or unit not in (shown, OUTSIDE)

    def _close_late_window(self, sight: Sight) -> None:
        """Close the window when it stands open while the battle waits for the village: also one
        that is not known by its title, as long as the frame stays dimmed."""
        shown = siege_card(self._tapper.reference)
        if not self._siege_asked or shown is None or self._siege_closings >= SIEGE_CLOSES:
            return
        if self._siege_closings and self._clock() - self._siege_closed_at < TAP_S:
            # The last tap may still work, and the next one may choose another machine.
            return
        choices = self._tapper.siege_choices(sight.frame)
        if choices is None and sight.dimmed is not True:
            return
        unit = OUTSIDE if choices is None else self._closing_tap(shown, choices)
        if self._tapper.siege_pick(unit).sent:
            self._siege_closings += 1
            self._closed_with(unit, shown)
            self._siege_failed = self._siege_failed or self._siege_other
            log.info(format_event("attack_siege_closed", unit=unit))

    def _late_siege(self) -> None:
        """Name the card after what it shows only now, after a change that seemed to fail:
        under the old name no step of the plan would find it."""
        old = siege_card(self._tapper.reference)
        if not self._siege_failed or old is None:
            return
        now = siege_card(self._sight().bar)
        if now is not None and now != old:
            self._name_siege(old, now)
            self._siege_failed = False
            log.info(format_event("attack_siege_late", unit=now))

    def _is_open(self, sight: Sight) -> bool:
        return self._tapper.siege_choices(sight.frame) is not None

    @staticmethod
    def _is_card(unit: str, sight: Sight) -> bool:
        return sight.clear and siege_card(sight.bar) == unit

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
