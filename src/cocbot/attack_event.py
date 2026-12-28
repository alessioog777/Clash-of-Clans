"""The troops of an event in a battle (``troop_event``): put down beside the army.

No plan names them, and they are no reason to attack: an army that is not ready stays home."""

from dataclasses import replace
from itertools import cycle, islice

from cocbot.attack_plan import Action, Step
from cocbot.troop_bar import SlotKind, TroopBar
from cocbot.troop_bar_layout import EVENT_UNITS

# Points of an edge that every plan has, as for the rest of an army (``attack_rest``).
POINTS = (1, 6, 7)
# So long the 30 cards of the first event take at most; a spell with a time waits for nobody.
GAP_S = 10.0


def own_troops(bar: TroopBar) -> int:
    """The troops of the army itself."""
    troops = [slot for slot in bar.slots if slot.kind is SlotKind.TROOP]
    return sum(slot.count or 0 for slot in troops if slot.unit not in EVENT_UNITS)


def with_event_steps(steps: tuple[Step, ...], bar: TroopBar) -> tuple[Step, ...]:
    """``steps`` and one more for each event card, after the last troop of the army: in the
    first pause that is long enough, or at the end."""
    named = {step.unit for step in steps}
    cards = [slot for slot in bar.slots if slot.unit in EVENT_UNITS and slot.unit not in named]
    if not cards:
        return steps
    after = [n for n, step in enumerate(steps, start=1) if step.action is Action.DEPLOY]
    place = after[-1] if after else 0
    while place < len(steps):
        before = steps[place - 1].at_s if place else 0.0
        if steps[place].at_s - before >= GAP_S:
            break
        place += 1
    at_s = steps[place - 1].at_s if place else 0.0
    model = Step("", Action.DEPLOY, at_s=at_s)
    extra = tuple(
        replace(model, unit=slot.unit or "", points=tuple(islice(cycle(POINTS), slot.count or 1)))
        for slot in cards
    )
    return steps[:place] + extra + steps[place:]
