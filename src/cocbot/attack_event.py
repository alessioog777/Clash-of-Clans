"""The troops of an event in a battle (``troop_event``): put down beside the army.

No plan names them, and they are no reason to attack: an army that is not ready stays home."""

from dataclasses import replace
from itertools import cycle, islice

from cocbot.attack_plan import Action, Step
from cocbot.troop_bar import SlotKind, TroopBar
from cocbot.troop_bar_layout import EVENT_UNITS, CardState

# Points of an edge that every plan has, as for the rest of an army (``attack_rest``).
POINTS = (1, 6, 7)


def own_troops(bar: TroopBar) -> int:
    """The troops of the army itself."""
    troops = [slot for slot in bar.slots if slot.kind is SlotKind.TROOP]
    return sum(slot.count or 0 for slot in troops if slot.unit not in EVENT_UNITS)


def without_locked_event(bar: TroopBar) -> TroopBar:
    """``bar`` without event cards that cannot be played. The game may show them grey where the
    troops of an event are not allowed (a clan war); they must not keep the army waiting."""
    return replace(
        bar,
        slots=tuple(
            slot
            for slot in bar.slots
            if slot.unit not in EVENT_UNITS or slot.state is CardState.READY
        ),
    )


def with_event_steps(steps: tuple[Step, ...], bar: TroopBar) -> tuple[Step, ...]:
    """``steps`` and one more for each event card, at the end: taps that the game ignores
    must not keep the spells and abilities of the plan waiting."""
    named = {step.unit for step in steps}
    cards = [
        slot
        for slot in without_locked_event(bar).slots
        if slot.unit in EVENT_UNITS and slot.unit not in named
    ]
    if not cards:
        return steps
    at_s = steps[-1].at_s if steps else 0.0
    model = Step("", Action.DEPLOY, at_s=at_s)
    extra = tuple(
        replace(model, unit=slot.unit or "", points=tuple(islice(cycle(POINTS), slot.count or 1)))
        for slot in cards
    )
    return steps + extra
