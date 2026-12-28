"""What a battle that counts (``cocbot run --ranked``) still has to put down (``RestOut``, mixed
into ``Battle``). At the farm nothing here does anything.

A step that was given up because the game ignored the taps, the bar could not be read or no point
took the unit stays to do: it is tried again after the next step, then after the next two, and so
on, so that one bad card does not hold up the army. Spells wait for the first troop. When no step
is left, the troop bar has the last word: while it shows a troop, a hero or a siege machine that
can still be put down, that is done, also without a step in the plan. The plan is done only when
two looks in a row show nothing of the kind.

Nothing here waits without an end: after ``MOST_IDLE`` failures in a row the plan is stopped, and
``attack._FightOn`` begins it again as long as the battle, and its time limit, lasts.
"""

import logging
from collections.abc import Callable
from dataclasses import replace
from itertools import cycle, islice
from typing import Any

from cocbot.attack_cards import used
from cocbot.attack_drag import map_shift
from cocbot.attack_event import without_locked_event
from cocbot.attack_plan import Action, Step, Timing
from cocbot.attack_tap import AttackTapper, Sight
from cocbot.attack_zoom import PlanStopped
from cocbot.supervisor import format_event
from cocbot.troop_bar import CardState, Slot, SlotKind, TroopBar

log = logging.getLogger("cocbot.attack")

# Why a step was given up before it was done (``_gave_up``).
NOT_READABLE = "not_readable"
NOT_SELECTED = "not_selected"
BLOCKED = "points_blocked"
# Before a step is tried again, in seconds.
PAUSE_S = 1.0
MOST_IDLE = 6
# A spell or an ability is given up for good after so many tries: only troops must go out.
SPELL_TRIES = 4
ZAP_TRIES = 4
# The map is dragged when so many cards in a row could not be selected, and at most so often.
STUCK, MOST_DRAGS = 2, 2
# How long the view takes to come to rest after that, in seconds.
DRAG_REST_S = 1.0
# The points of a unit the plan has no step for: the middle of the edge.
ANY_POINTS = (1, 6, 7)


class RestOut:
    _tapper: AttackTapper
    _timing: Timing
    _sleep: Callable[[float], None]
    _clock: Callable[[], float]
    _sight: Callable[[], Sight]
    _blocked: set[str]
    _strikes: dict[str, int]
    _started: float | None
    _paused: float
    _steps: list[Step] | None
    _all_steps: tuple[Step, ...]
    _points_left: list[int] | None
    _counted: bool
    _gave_up: str
    report: Any
    # The last troop bar that could be read.
    _seen: TroopBar | None = None
    # The bar has shown that everything is out.
    _all_out = False
    # Failures in a row, and cards in a row that could not be selected.
    _idle = 0
    _stuck = 0
    _drags = 0
    _zap_tries = 0
    # Steps were moved before the first troop was out.
    _shuffled = False
    _tries: dict[tuple[str, Action], int] | None = None

    @property
    def done(self) -> bool:
        """The plan was carried out to its last step, and something was put down; in a battle
        that counts, everything that can be."""
        whole = self._all_out or not self._counted
        return self._steps == [] and bool(self.report.deployed) and whole

    @property
    def left(self) -> str:
        """The troops, heroes and siege machines the bar showed last, "" without any."""
        return "" if self._seen is None else _names(self._not_out(self._seen))

    def can_lay(self, bar: TroopBar | None) -> bool:
        """Whether ``bar`` holds a troop with a name, for a battle that was done before."""
        cards = [] if bar is None else bar.slots
        return any(slot.unit is not None and _waits(slot) for slot in cards)

    def _went_on(self) -> None:
        """A unit went out."""
        self._idle = self._stuck = 0

    # -- steps that were given up ------------------------------------------------------

    def _troops_first(self) -> None:
        """While nothing is out the next step is a deployment: no spell on a village without
        troops because the taps on their cards were ignored."""
        steps = self._steps
        if not self._counted or not steps or self._points_left is not None:
            return  # the first step is half done: its points belong to it and to no other
        if self._started is not None:
            if self._shuffled:
                # The plan's times count from now on: what waited longest is due first.
                self._shuffled = False
                steps.sort(key=lambda step: step.at_s)
            return
        reference = self._tapper.reference
        for number, step in enumerate(steps):
            known = reference is not None and reference.slot(step.unit) is not None
            if step.action is Action.DEPLOY and known:
                steps.insert(0, steps.pop(number))
                return

    def _later(self) -> None:
        """The first step was given up: what it has not done goes behind some of the others."""
        steps = self._steps
        assert steps is not None
        step, points = steps.pop(0), self._points_left
        self._points_left = None
        if points:
            step = replace(step, points=tuple(points), each=1)
        self._tries = {} if self._tries is None else self._tries
        kind = (step.unit, step.action)
        tries = self._tries[kind] = self._tries.get(kind, 0) + 1
        if self._gave_up == BLOCKED:
            # What burned down since may have opened a point, and a tap may have been ignored.
            self._blocked.clear()
            self._strikes.clear()
        self._shuffled = self._shuffled or self._started is None
        if step.action is Action.DEPLOY or tries < SPELL_TRIES:
            steps.insert(self._place(steps, 2 ** min(tries - 1, 4)), step)
            log.info(format_event("attack_step_later", unit=step.unit, tries=tries))
        self._unstick()
        if step.action is Action.DEPLOY:
            self._idled(step.unit)
        else:
            self._sleep(PAUSE_S)

    def _place(self, steps: list[Step], most: int) -> int:
        """Behind ``most`` steps, but before every one whose time has not come."""
        place = 0
        for step in steps:
            if self._started is not None:
                if self._clock() - self._started - self._paused < step.at_s:
                    break
            elif step.action is not Action.DEPLOY:
                place += 1
                continue
            place += 1
            most -= 1
            if not most:
                break
        return place

    def _zap_again(self) -> bool:
        """Whether a spell on a building that was given up is tried once more."""
        if not self._counted or self._gave_up not in (NOT_READABLE, NOT_SELECTED):
            return False
        self._zap_tries += 1
        if self._zap_tries > ZAP_TRIES:
            return False
        self._unstick()
        self._sleep(PAUSE_S)
        return True

    def _idled(self, what: str) -> None:
        self._sleep(PAUSE_S)
        self._idle += 1
        if self._idle >= MOST_IDLE:
            self._idle = 0
            raise PlanStopped(f"could not be laid down yet: {what}")

    def _unstick(self) -> None:
        """One short drag of the map once the game seems to ignore every tap."""
        if self._gave_up != NOT_SELECTED:
            return
        self._stuck += 1
        if self._stuck < STUCK or self._drags >= MOST_DRAGS:
            return
        before = self._sight().frame
        if not self._tapper.unstick():
            return
        self._drags += 1
        self._stuck = 0
        self._sleep(DRAG_REST_S)
        shift = map_shift(before, self._sight().frame)
        log.info(format_event("attack_map_moved", by="-" if shift is None else (shift.x, shift.y)))
        if shift is not None and self._tapper.unstick(shift):
            self._sleep(DRAG_REST_S)

    # -- what the bar still shows --------------------------------------------------------

    def _more_steps(self) -> bool:
        """No step is left: whether the bar shows more to put down, which are the next steps."""
        self._all_out = False
        steps = self._steps
        if not self._counted or steps is None:
            return False
        cards = self._still_there()
        if not cards:
            self._all_out = True
            self._settle_report()
            return False
        self._idled(_names(cards))
        self._adopt()
        reference = self._tapper.reference
        known = [
            slot
            for slot in cards
            if slot.unit and reference is not None and reference.slot(slot.unit) is not None
        ]
        if not known:
            raise PlanStopped(f"still in the troop bar: {_names(cards)}")
        log.info(format_event("attack_rest", cards=_names(cards)))
        steps.extend(self._rest_step(slot) for slot in known)
        return True

    def _settle_report(self) -> None:
        """A unit that went out while the bar could not be read is counted now."""
        reference, bar = self._tapper.reference, self._seen
        for before in () if bar is None else _held(reference):
            now = None if before.unit is None or bar is None else bar.slot(before.unit)
            if before.unit is None or now is None:
                continue
            whole, left = before.count or 1, 0 if used(now) else now.count
            if left is not None and whole - left > self.report.deployed.get(before.unit, 0):
                self.report.deployed[before.unit] = whole - left

    def _still_there(self) -> list[Slot]:
        """What two looks in a row show alike."""
        deadline = self._clock() + 2 * self._timing.effect_timeout_s
        last: list[Slot] | None = None
        while True:
            bar = self._sight().bar
            now = None if bar is None else self._not_out(bar)
            if now is not None and last is not None and _names(now) == _names(last):
                return now
            last = now
            if self._clock() >= deadline:
                raise PlanStopped("the troop bar does not say whether everything is out")
            self._sleep(self._timing.poll_interval_s)

    def _not_out(self, bar: TroopBar) -> list[Slot]:
        """The cards with something to put down, and those of the start that ``bar`` does not
        show although not all of them were seen to go out."""
        before = _held(self._tapper.reference)
        out = {
            slot.unit
            for slot in before
            if slot.unit and self.report.deployed.get(slot.unit, 0) >= (slot.count or 1)
        }
        shown = {slot.unit for slot in bar.slots}
        return [
            *(slot for slot in bar.slots if _waits(slot, unclear=slot.unit not in out)),
            *(
                slot
                for slot in before
                if slot.unit and slot.unit not in shown | out and slot.kind is not SlotKind.SPELL
            ),
        ]

    def _adopt(self) -> None:
        """A troop with a name that the game has added during the battle becomes one of the
        cards that may be tapped, at the place where it is now."""
        reference, bar = self._tapper.reference, self._seen
        if reference is None or bar is None:
            return
        known = {slot.unit: slot for slot in reference.slots}
        units = [slot.unit for slot in bar.slots]
        added = [u for u in units if u is not None and u not in known and units.count(u) == 1]
        if not added or any(unit not in units for unit in known):
            return
        self._tapper.reference = TroopBar(
            tuple(
                replace(known[slot.unit], rect=slot.rect) if slot.unit in known else slot
                for slot in bar.slots
            )
        )
        log.info(format_event("attack_cards_added", units=",".join(added)))

    def _rest_step(self, slot: Slot) -> Step:
        unit = slot.unit or ""
        own = [
            point
            for step in self._all_steps
            if step.unit == unit and step.action is Action.DEPLOY
            for point in step.points
        ]
        points = islice(cycle(own or ANY_POINTS), slot.count or 1)
        return Step(unit, Action.DEPLOY, tuple(points))


def _held(reference: TroopBar | None) -> tuple[Slot, ...]:
    """The cards of the start that could be played."""
    return () if reference is None else without_locked_event(reference).slots


def _waits(slot: Slot, unclear: bool = False) -> bool:
    """Whether a card holds a troop, a hero or a siege machine. ``unclear``: what a card
    without a known form counts for."""
    if slot.kind is SlotKind.SPELL or used(slot):
        return False
    return slot.state in (CardState.READY, CardState.SELECTED) or unclear


def _names(cards: list[Slot]) -> str:
    return ", ".join(
        f"{slot.unit or 'unknown'}{'' if slot.count is None else f' x{slot.count}'}"
        for slot in cards
    )
