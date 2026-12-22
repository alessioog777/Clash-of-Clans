"""What a read of one card of the troop bar says about it during a battle. Pure."""

from collections.abc import Callable

from cocbot.troop_bar import COUNTED_KINDS, CardState, Slot

GONE = (CardState.EMPTY, CardState.DEPLOYED, CardState.SPENT)


def used(slot: Slot) -> bool:
    """Whether ``slot`` shows that nothing is left of it: grey, deployed, spent, or "x0"."""
    return slot.state in GONE or (slot.kind in COUNTED_KINDS and slot.count == 0)


def counted(slot: Slot) -> bool:
    """Whether the count of ``slot`` is known, or its kind has none."""
    return slot.kind not in COUNTED_KINDS or slot.count is not None


def went_out(before: int | None) -> Callable[[Slot], bool]:
    """Whether a card shows that one of its units left it: the count ``before`` is one
    lower, or the card has changed its form (used up, deployed)."""
    return lambda now: now.state in GONE or (before is not None and now.count == before - 1)


def usable(slot: Slot) -> bool:
    """Whether a unit can be taken from ``slot``: something is left and its count known."""
    return not used(slot) and counted(slot)


def readable(slot: Slot) -> bool:
    """Whether ``slot`` says enough to go on: used up, or its count known."""
    return used(slot) or counted(slot)
