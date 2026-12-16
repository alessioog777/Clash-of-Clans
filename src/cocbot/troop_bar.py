"""Reading the troop bar of an enemy village. Pure: no I/O besides templates, no input.

The bar is the row of cards at the bottom of an enemy village: troops, siege machine,
heroes, spells. The x position of a card depends on the army, so cards are found by their
shape: every untouched card ends in a light rim over a dark outline at one fixed height.
The colours of that rim tell the kind of the card, a picture of the card art the unit,
and the count "xN" is read with the digit templates of the village counters. The forms a
battle gives a card (selected, used up, deployed) are found by ``troop_cards``; every slot
says which form it has.

Whatever the reader is not sure of is ``None``. Known limits: a card that is drawn in a
form the reader does not know is not found at all, so the reader cannot tell a bar with
a hidden card from a shorter bar (see ``TroopBar.clean``). While a popup dims the frame
nothing is found. The unit of a deployed card is not read (``with_known_units``).
"""

import logging
from dataclasses import dataclass, replace

import numpy as np

from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.troop_bar_layout import (
    COUNTED_KINDS,
    KIND_ROWS,
    MAX_ICON_SLACK,
    STRAY_MIN,
    CardState,
    SlotKind,
    TroopBarLayout,
    UnitIcon,
    load_troop_bar_layout,
)
from cocbot.troop_cards import (
    FoundCard,
    count_of,
    find_selected,
    find_used,
    kind_of,
    rim_runs,
    unit_of,
)

__all__ = [
    "COUNTED_KINDS",
    "KIND_ROWS",
    "MAX_ICON_SLACK",
    "CardState",
    "Slot",
    "SlotKind",
    "TroopBar",
    "TroopBarLayout",
    "UnitIcon",
    "confirm_bar",
    "format_slot",
    "format_troop_bar",
    "load_troop_bar_layout",
    "read_troop_bar",
    "with_known_units",
]

log = logging.getLogger("cocbot.troop_bar")

# Two reads of the same card may differ by this many pixels.
_CONFIRM_SHIFT = 2


@dataclass(frozen=True)
class Slot:
    """One card of the bar. None = not known (for ``count`` also: the kind has none)."""

    # 1 = leftmost card that was found. Not the place in the army: a card left of it that
    # the reader did not find shifts every index. Tell cards apart by unit and rect.
    index: int
    # The place of the card while it is untouched, in frame coordinates. A selected or a
    # deployed card is drawn larger than this; cards never move sideways.
    rect: Region
    kind: SlotKind | None
    unit: str | None
    count: int | None
    state: CardState | None = None

    @property
    def counted(self) -> bool:
        return self.kind in COUNTED_KINDS

    @property
    def selected(self) -> bool | None:
        """Whether the next tap on the map deploys this card; None when not known."""
        return None if self.state is None else self.state is CardState.SELECTED


@dataclass(frozen=True)
class TroopBar:
    slots: tuple[Slot, ...]  # left to right
    # False: something card-like was seen that is no card of a known shape, or two cards
    # were found at one place. The bar may hold more cards than ``slots``. True does not
    # mean that every card was found: a card whose rim is hidden (half-faded clouds,
    # something drawn over it) is missing without a trace. A caller needs the expected
    # screen and two agreeing reads as well.
    clean: bool = True

    def slot(self, unit: str) -> Slot | None:
        """The one slot of ``unit``; None when there is none or more than one."""
        found = [slot for slot in self.slots if slot.unit == unit]
        return found[0] if len(found) == 1 else None

    @property
    def complete(self) -> bool:
        """Nothing unclear: every slot has a kind and every counted slot a count."""
        return self.clean and all(
            slot.kind is not None and (slot.count is not None or not slot.counted)
            for slot in self.slots
        )


def _read_ready(frame: Frame, start: int, layout: TroopBarLayout) -> FoundCard:
    band = layout.band
    card = Region(start - layout.rim_inset, band.y, layout.card_width, band.h)
    kind = kind_of(frame, start, layout)
    unit = None
    match = unit_of(frame, Point(card.x, card.y), layout)
    # A picture of one kind on a card of another is a contradiction: no unit then.
    if match is not None and kind is not None and match[0].kind is kind:
        unit = match[0].unit
        # The picture is found to the pixel, the start of the rim only to one or two.
        card = Region(match[1], card.y, card.w, card.h)
    count = count_of(card.crop(frame), layout) if kind in COUNTED_KINDS else None
    return FoundCard(card, CardState.READY, kind, unit, count)


def read_troop_bar(frame: Frame, layout: TroopBarLayout) -> TroopBar | None:
    """One read of the bar. None when ``frame`` shows no card (no enemy village). Raises
    ``VisionError`` for a frame of the wrong type or size.
    """
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.ndim != 3
        or frame.shape[2] != 3
    ):
        raise VisionError("frame must be a uint8 BGR image of shape (height, width, 3)")
    if Size(frame.shape[1], frame.shape[0]) != layout.size:
        raise VisionError(
            f"the troop bar layout is for {layout.size} frames, "
            f"not {frame.shape[1]}x{frame.shape[0]}"
        )
    band = layout.band
    cards: list[FoundCard] = []
    clean = True
    for start, length in rim_runs(frame, layout):
        if length < STRAY_MIN:
            continue
        left = start - layout.rim_inset
        if (
            not layout.rim_length[0] <= length <= layout.rim_length[1]
            or left < band.x
            or left + layout.card_width > band.x + band.w
            or (cards and left < cards[-1].rect.x + layout.card_width)
        ):
            clean = False
            continue
        cards.append(_read_ready(frame, start, layout))
    cards.extend(find_selected(frame, layout))
    cards.extend(find_used(frame, layout))
    if not cards:
        return None
    cards.sort(key=lambda card: card.rect.x)
    slots: list[Slot] = []
    for card in cards:
        if slots and card.rect.x < slots[-1].rect.x + layout.card_width:
            # Two forms at one place: neither is believed.
            clean = False
            last = slots.pop()
            slots.append(Slot(last.index, last.rect, None, None, None, None))
            continue
        slots.append(Slot(len(slots) + 1, card.rect, card.kind, card.unit, card.count, card.state))
    return TroopBar(tuple(slots), clean)


def confirm_bar(previous: TroopBar | None, current: TroopBar | None) -> TroopBar | None:
    """What two reads in a row agree on. None unless both are clean and show the same
    number of cards at the same places; a kind, unit, count or state they read
    differently is None in the result. Two reads that miss the same card agree as well:
    the result is no proof that the bar holds no other card.
    """
    if previous is None or current is None or not (previous.clean and current.clean):
        return None
    if len(previous.slots) != len(current.slots):
        return None
    slots: list[Slot] = []
    for old, new in zip(previous.slots, current.slots, strict=True):
        if abs(old.rect.x - new.rect.x) > _CONFIRM_SHIFT:
            return None
        slots.append(
            Slot(
                new.index,
                new.rect,
                new.kind if old.kind is new.kind else None,
                new.unit if old.unit == new.unit else None,
                new.count if old.count == new.count else None,
                new.state if old.state is new.state else None,
            )
        )
    return TroopBar(tuple(slots))


def with_known_units(bar: TroopBar | None, reference: TroopBar | None) -> TroopBar | None:
    """``bar`` with the kind and unit of ``reference`` for the cards it could not name.

    The cards of a bar never move sideways, and the picture of a deployed card changes:
    ``reference`` is a read of the same bar from before the battle (untouched, confirmed).
    None unless both are clean and every card of ``bar`` lies at the place of a card of
    ``reference`` whose kind and unit do not contradict what ``bar`` itself read; cards of
    ``reference`` that ``bar`` does not show stay missing.
    """
    if bar is None or reference is None or not (bar.clean and reference.clean):
        return None
    slots: list[Slot] = []
    for slot in bar.slots:
        known = [
            other for other in reference.slots if abs(other.rect.x - slot.rect.x) <= _CONFIRM_SHIFT
        ]
        if len(known) != 1:
            return None
        other = known[0]
        if (slot.kind is not None and other.kind is not None and slot.kind is not other.kind) or (
            slot.unit is not None and other.unit is not None and slot.unit != other.unit
        ):
            return None
        slots.append(
            replace(
                slot,
                kind=other.kind if slot.kind is None else slot.kind,
                unit=other.unit if slot.unit is None else slot.unit,
            )
        )
    return TroopBar(tuple(slots))


def format_slot(slot: Slot) -> str:
    """``slot 1: troop archer x5 state=ready at 118,641``."""
    parts = [
        f"slot {slot.index}:",
        "unknown" if slot.kind is None else slot.kind.value,
        "unknown" if slot.unit is None else slot.unit,
    ]
    if slot.counted:
        parts.append("x?" if slot.count is None else f"x{slot.count}")
    parts.append(f"state={'unknown' if slot.state is None else slot.state.value}")
    parts.append(f"at {slot.rect.x},{slot.rect.y}")
    return " ".join(parts)


def format_troop_bar(bar: TroopBar | None) -> list[str]:
    """One line per slot; ``no troop bar`` when there is none."""
    if bar is None:
        return ["no troop bar"]
    lines = [format_slot(slot) for slot in bar.slots]
    if not bar.clean:
        lines.append("unclear: something card-like is no card of the known shape")
    return lines
