"""The ability of the Grand Warden as soon as a hero is in distress (``EarlyAbility``, mixed
into ``Battle``), instead of only at the time of the plan.

A step ``ability`` may say so (``attack_plan``): ``early_from_s`` and ``early_below``, the share
of health of each hero that is distress. ``early = "use"`` uses the ability then; ``"shadow"``
only logs when it would have been (``warden_would_fire``), and not one tap or look is different.
Both are logged at that moment, whatever comes of the tap: the two are compared by it.

Every look of the battle at a lit enemy village is checked (``Battle._sight``): between the
steps, while a step waits, while a tap takes effect and while a spell is aimed. Reading the bars
(``hero_health``) takes a few milliseconds. Two looks in a row must agree; a bar that
cannot be read is no distress. A hero who was out and has fallen is, but for the one with the
ability. Only a deployed card with the ability unused is tapped, once: when the game ignores
that tap, the step of the plan is still there.

The game takes the selection away from a selected card when an ability is used (seen in every
one of 30 battles, 27.12.), so that card is selected again before the battle goes on.
"""

import logging
from collections.abc import Callable
from typing import Any

from cocbot.attack_cards import usable
from cocbot.attack_plan import Early, Step, Timing
from cocbot.attack_tap import AttackTapper, Sight
from cocbot.geometry import Frame
from cocbot.hero_health import fallen, health
from cocbot.supervisor import format_event
from cocbot.troop_bar import CardState, Slot, TroopBar

log = logging.getLogger("cocbot.attack")

# So many looks in a row must show the distress.
LOOKS = 2
# Two cards beside each other that moved alike are at most this many pixels apart in it.
_ALIKE = 5
_OUT = (CardState.DEPLOYED, CardState.SPENT)


def card_left(bar: TroopBar, reference: TroopBar, unit: str) -> int | None:
    """Where the card of ``unit`` is, also in a look that did not find it (it flashes, or its
    hero has fallen): the cards beside it say how far the bar has moved since ``reference``."""
    slot, before = bar.slot(unit), reference.slot(unit)
    if slot is not None:
        return slot.rect.x
    if before is None or any(one.unit is None for one in bar.slots):
        return None
    moved = [
        (old.rect.x < before.rect.x, now.rect.x - old.rect.x)
        for old in reference.slots
        if old.unit is not None and (now := bar.slot(old.unit)) is not None
    ]
    beside = [by for left, by in moved if left][-1:] + [by for left, by in moved if not left][:1]
    if not beside or max(beside) - min(beside) > _ALIKE:
        return None
    # The game adds cards on the left: alone, the right one may have moved further.
    if not any(left for left, _ in moved) and beside[0] > _ALIKE:
        return None
    return before.rect.x + beside[0]


class Distress:
    """Whether a hero of ``step`` is in distress, look by look."""

    def __init__(self, step: Step) -> None:
        self.step = step
        self._in_a_row: dict[str, int] = {}
        self._was_out: set[str] = set()

    def cause(self, sight: Sight, reference: TroopBar | None, seconds: float) -> str:
        """The hero and his percent of health ("dragon_duke:42", or ":down"); "" without."""
        found = ""
        for unit, percent in self.step.early_below:
            how = self._how(sight.frame, sight.bar, reference, unit, percent)
            count = self._in_a_row.get(unit, 0) + 1 if how else 0
            self._in_a_row[unit] = count if seconds >= self.step.early_from_s else 0
            if self._in_a_row[unit] >= LOOKS and not found:
                found = f"{unit}:{how}"
        return found

    def _how(
        self, frame: Frame, bar: TroopBar | None, reference: TroopBar | None, unit: str, most: int
    ) -> str:
        if bar is None or reference is None:
            return ""
        slot = bar.slot(unit)
        if slot is not None and slot.state in _OUT:
            self._was_out.add(unit)
        elif slot is not None or unit not in self._was_out:
            return ""  # not put down yet
        left = card_left(bar, reference, unit)
        if left is None:
            return ""
        if unit != self.step.unit and fallen(frame, left):
            return "down"
        share = health(frame, left)
        return f"{100 * share:.0f}" if share is not None and 100 * share <= most else ""


class EarlyAbility:
    _tapper: AttackTapper
    _timing: Timing
    _started: float | None
    _paused: float
    _slot: Callable[[str], Slot | None]
    _select: Callable[[str], bool]
    _until: Callable[[str, Callable[[Slot], bool]], bool]
    _wasted: Callable[[str], None]
    report: Any
    # None: nothing to watch, or the ability is used.
    _distress: Distress | None = None
    # When the ability was used early.
    _early_at = float("-inf")

    def _watch_heroes(self, steps: tuple[Step, ...]) -> None:
        early = next((step for step in steps if step.early is not Early.OFF), None)
        self._distress = None if early is None else Distress(early)

    def _planned_ability(self, unit: str) -> None:
        """The time of the plan has come: the ability is used now anyway."""
        if self._distress is not None and self._distress.step.unit == unit:
            self._distress = None

    def _helped(self, sight: Sight) -> bool:
        """Whether the ability was used because of what ``sight`` shows, which is old then."""
        watch = self._distress
        if watch is None or self._started is None:
            return False
        seconds = sight.at - self._started - self._paused
        cause = watch.cause(sight, self._tapper.reference, seconds)
        unit = watch.step.unit
        slot = None if sight.bar is None else sight.bar.slot(unit)
        if slot is not None and slot.state is CardState.SPENT:
            self._distress = None  # the game uses it by itself for a hero who falls
            return False
        if not cause or slot is None or slot.state is not CardState.DEPLOYED:
            return False
        signal = f"{seconds:.1f}:{cause}"
        if watch.step.early is Early.SHADOW:
            self._distress, self.report.would_fire = None, signal
            log.info(format_event("warden_would_fire", at_s=f"{seconds:.1f}", cause=cause))
            return False
        return self._use_early(sight, unit, signal)

    def _use_early(self, sight: Sight, unit: str, signal: str) -> bool:
        tapper = self._tapper
        slots = () if sight.bar is None else sight.bar.slots
        chosen = next((s.unit for s in slots if s.state is CardState.SELECTED), None)
        last = tapper.taps[-1] if tapper.taps else None
        if last is not None and last.kind == "card" and last.target != chosen:
            if sight.at - last.at < self._timing.effect_timeout_s:
                return False  # that card is about to show as selected
        if not tapper.ability(unit).sent:
            return False
        self._distress, self._early_at = None, sight.at
        # Said before the effect shows: the battle may end first, and it counts all the same.
        self.report.early = signal
        at_s, cause = signal.split(":", 1)
        log.info(format_event("warden_early", at_s=at_s, cause=cause))
        if self._until(unit, lambda now: now.state is CardState.SPENT):
            self.report.abilities.append(unit)
        else:
            self._wasted(f"ability {unit}")
        card = None if chosen is None else self._slot(chosen)
        if chosen and card is not None and card.state is CardState.READY and usable(card):
            self._select(chosen)
        return True
