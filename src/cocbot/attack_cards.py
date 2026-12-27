"""What a read of one card of the troop bar says about it during a battle. Pure."""

from collections.abc import Callable

from cocbot.troop_bar import COUNTED_KINDS, CardState, Slot, SlotKind, TroopBar, is_clan_name

GONE = (CardState.EMPTY, CardState.DEPLOYED, CardState.SPENT)


def used(slot: Slot) -> bool:
    """Whether ``slot`` shows that nothing is left of it: grey, deployed, spent, or "x0"."""
    return slot.state in GONE or (slot.kind in COUNTED_KINDS and slot.count == 0)


def counted(slot: Slot) -> bool:
    """Whether the count of ``slot`` is known, or its kind has none."""
    return slot.kind not in COUNTED_KINDS or slot.count is not None


def went_out(before: int | None, late: int = 0) -> Callable[[Slot], bool]:
    """Whether a card shows that one of its units left it: the count ``before`` is one
    lower, or the card has changed its form (used up, deployed). Of ``late`` earlier taps
    without effect some may have been taken with it: so much lower still is right."""
    return lambda now: (
        now.state in GONE or (before is not None and units_gone(before, now, late + 1) > 0)
    )


def units_gone(before: int | None, now: Slot | None, most: int) -> int:
    """How many units left the card since it showed ``before``; 0 when that is not known, or
    not 1 to ``most``: then the count was misread."""
    left = None if now is None else 0 if used(now) else now.count
    gone = 0 if before is None or left is None else before - left
    return gone if 1 <= gone <= most else 0


def usable(slot: Slot) -> bool:
    """Whether a unit can be taken from ``slot``: something is left and its count known."""
    return not used(slot) and counted(slot)


def readable(slot: Slot) -> bool:
    """Whether ``slot`` says enough to go on: used up, or its count known."""
    return used(slot) or counted(slot)


def units_of(bar: TroopBar | None) -> list[str]:
    """The units of the named cards of ``bar``, left to right."""
    return [slot.unit for slot in ([] if bar is None else bar.slots) if slot.unit is not None]


def army_spells(bar: TroopBar | None) -> dict[str, int]:
    """How many of every spell the army brought: a second card of a spell, from the clan
    castle, does not count."""
    return {
        slot.unit: slot.count or 1
        for slot in ([] if bar is None else bar.slots)
        if slot.kind is SlotKind.SPELL and slot.unit is not None and not is_clan_name(slot.unit)
    }
