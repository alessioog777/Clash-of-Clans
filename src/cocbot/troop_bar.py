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

from cocbot import scaled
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
    prefer_named,
    rim_runs,
    unit_of,
)
from cocbot.troop_event import find_event_cards, on_event_card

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
    "clan_name",
    "confirm_bar",
    "format_slot",
    "format_troop_bar",
    "is_clan_name",
    "load_troop_bar_layout",
    "name_doubles",
    "read_troop_bar",
    "with_known_units",
]

log = logging.getLogger("cocbot.troop_bar")

# Two reads of the same card may differ by this many pixels.
_CONFIRM_SHIFT = 2
# In a scaled picture the soft ends of a rim move by up to this many.
_SCALED_SHIFT = 4
# A card the game adds during a battle moves every card right of it this many pixels
# (84 and 85 were measured), give or take ``_SHIFT_SLACK`` (a grey card is placed by its
# rim, an untouched one by its picture: 3 apart were measured); at most ``MAX_ADDED``.
CARD_PITCH = 84
_SHIFT_SLACK = 3
MAX_ADDED = 2
# The states whose picture is no longer the unit's: only a card in one of them gets a
# unit carried over. A READY or SELECTED card shows its unit; one that read none (or
# whose state is unclear) stays unnamed, so a card the game added is never named.
_CARRIED = frozenset({CardState.DEPLOYED, CardState.EMPTY, CardState.SPENT})


# The name of the clan castle's card of a spell the army has too: the unit and this.
_CLAN = "_clan"


@dataclass(frozen=True)
class Slot:
    """One card of the bar. None = not known (for ``count`` also: the kind has none)."""

    # 1 = leftmost card that was found. Not the place in the army: a card left of it that
    # the reader did not find shifts every index. Tell cards apart by unit and rect.
    index: int
    # The place of the card while it is untouched, in frame coordinates. A selected or a
    # deployed card is drawn larger than this. A card the game adds during a battle moves
    # every card right of it one card to the right (``with_known_units``).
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

    @property
    def countable(self) -> bool:
        """``complete`` but for cards of an unknown kind: on a small 16:9 screen the rim of a
        card is too soft to tell it, and without a picture of the unit nothing else does. Such
        a card has no name either, so no step of a plan ever plays it."""
        return self.clean and all(slot.count is not None or not slot.counted for slot in self.slots)


def _read_ready(frame: Frame, start: int, layout: TroopBarLayout) -> FoundCard:
    band = layout.band
    card = Region(start - layout.rim_inset, band.y, layout.card_width, band.h)
    kind = kind_of(frame, start, layout)
    unit = None
    match = unit_of(frame, Point(card.x, card.y), layout)
    if kind is None and match is not None and scaled.wide():
        # A rim too soft to tell (small screens): the picture says it, no two kinds share one.
        kind = match[0].kind
    # A picture of one kind on a card of another is a contradiction: no unit then.
    if match is not None and kind is not None and match[0].kind is kind:
        unit = match[0].unit
        # The picture is found to the pixel, the start of the rim only to one or two.
        card = Region(match[1], card.y, card.w, card.h)
    count = count_of(card.crop(frame), layout) if kind in COUNTED_KINDS else None
    if scaled.active() and unit is None and count is None and kind in COUNTED_KINDS:
        kind = None  # soft colours alone: a hero behind a haze looks like a spell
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
    strays: list[tuple[int, int]] = []
    selected = find_selected(frame, layout)
    event = [
        card
        for card in find_event_cards(frame, layout)
        if not any(abs(card.rect.x - other.rect.x) < layout.card_width for other in selected)
    ]
    for start, length in rim_runs(frame, layout):
        if length < STRAY_MIN or on_event_card(event, start, length):
            continue
        left = start - layout.rim_inset
        if (
            not layout.rim_length[0] <= length <= layout.rim_length[1]
            or left < band.x
            or left + layout.card_width > band.x + band.w
            or (cards and left < cards[-1].rect.x + layout.card_width)
        ):
            if scaled.wide() and length < layout.rim_length[0]:
                strays.append((start, start + length))
            else:
                clean = False
            continue
        cards.append(_read_ready(frame, start, layout))
    cards.extend(event)
    used = find_used(frame, layout)
    if scaled.active():
        grown = [card for card in used if card.state in (CardState.DEPLOYED, CardState.SPENT)]
        used = [card for card in used if card not in grown]
        # A piece of the soft lower edge of a deployed card is no card of its own.
        strays = [
            (start, end)
            for start, end in strays
            if not any(c.rect.x <= start and end <= c.rect.x + c.rect.w for c in grown)
        ]
        cards = prefer_named(cards + selected, grown)
        selected = []
    clean = clean and not strays
    cards.extend(selected + used)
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


def _place_slack() -> int:
    return _SCALED_SHIFT if scaled.active() else _CONFIRM_SHIFT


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
        if abs(old.rect.x - new.rect.x) > _place_slack():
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


def clan_name(unit: str) -> str:
    """The name of the clan castle's card of the spell ``unit`` (``name_doubles``)."""
    return unit + _CLAN


def is_clan_name(unit: str) -> bool:
    return unit.endswith(_CLAN)


def name_doubles(bar: TroopBar) -> TroopBar:
    """``bar`` with a name of its own for the second of two cards of the same spell: the
    game puts the spells of the clan castle right of those of the army. Two cards of one
    name would be neither (``TroopBar.slot``). Troops on two cards stay as they are."""
    slots = list(bar.slots)
    for unit in {slot.unit for slot in slots if slot.unit and slot.kind is SlotKind.SPELL}:
        places = [number for number, slot in enumerate(slots) if slot.unit == unit]
        if len(places) == 2:
            slots[places[1]] = replace(slots[places[1]], unit=clan_name(unit))
    return replace(bar, slots=tuple(slots))


def with_known_units(bar: TroopBar | None, reference: TroopBar | None) -> TroopBar | None:
    """``bar`` with the kind and unit of ``reference`` for the cards it could not name.

    The picture of a deployed card changes, so its unit is carried over from
    ``reference``: a read of the same bar from before the battle (untouched, confirmed).
    The cards keep their order, but not always their place: the game may add a card
    during a battle (the first live battle with the dragon army: a red card "x2" in front
    of the Balloons), and every card right of it moves one card (``CARD_PITCH``) to the
    right. So every card of ``bar`` is matched to a card of ``reference`` that lies 0, 1
    or 2 cards (``MAX_ADDED``) left of it, the shift never smaller than that of a card
    further left, the order kept, and kind and unit not contradicting what ``bar`` read.
    A card whose unit is not one of ``reference`` may stay unmatched (a card that was
    added); a card that read a unit of ``reference`` must be matched to it, unless it is a
    spell or another card of the bar read the same unit (an added card of a unit of the
    army: the unit is then on two cards, and ``TroopBar.slot`` names neither). Only a card whose
    picture no longer shows its unit (``_CARRIED``) is matched without a unit of its own:
    an unnamed READY, SELECTED or unclear card stays unmatched and unnamed.

    A spell that ``reference`` has on two cards (``name_doubles``) reads the same on both:
    their places tell them apart. A further card of a spell of the army stays unmatched
    and loses its name, so that the card of the army keeps its own. That one may be used
    up and read no unit any more: the further card must not make the whole bar unreadable.

    Of the matchings, those with the most matched cards and then the smallest shifts
    win; where they disagree about a card, it keeps what ``bar`` read. None unless both
    bars are clean and some matching exists. The places in the result are those of
    ``bar``: where the cards are now.
    """
    if bar is None or reference is None or not (bar.clean and reference.clean):
        return None
    slots, cards = bar.slots, reference.slots
    # Per slot and shift: the indexes of the reference cards it may be.
    options = [
        [
            [
                index
                for index, card in enumerate(cards)
                if abs(slot.rect.x - shift * CARD_PITCH - card.rect.x)
                <= (_place_slack() if shift == 0 else max(_place_slack(), _SHIFT_SLACK))
                and _agrees(slot, card)
                and (slot.unit is not None or slot.state in _CARRIED)
            ]
            for shift in range(MAX_ADDED + 1)
        ]
        for slot in slots
    ]
    read = [slot.unit for slot in slots if slot.unit is not None]
    spells = {card.unit for card in cards if card.kind is SlotKind.SPELL}
    known = {card.unit for card in cards if card.unit is not None} - spells
    # A unit read on two cards may stay unmatched on one of them.
    known -= {unit for unit in read if read.count(unit) > 1}
    chosen = _best_matches(slots, options, len(cards), known)
    if chosen is None:
        return None
    result: list[Slot] = []
    for number, slot in enumerate(slots):
        index = next(iter(chosen[number])) if len(chosen[number]) == 1 else None
        if index is None:
            further = slot.kind is SlotKind.SPELL and slot.unit in spells
            result.append(replace(slot, unit=None) if further else slot)
            continue
        card = cards[index]
        result.append(
            replace(
                slot,
                kind=card.kind if slot.kind is None else slot.kind,
                unit=slot.unit if card.unit is None else card.unit,
            )
        )
    return TroopBar(tuple(result))


def _agrees(slot: Slot, card: Slot) -> bool:
    """Whether what ``slot`` read does not contradict the reference ``card``."""
    if slot.kind is not None and card.kind is not None and slot.kind is not card.kind:
        return False
    if slot.unit is None or card.unit is None or slot.unit == card.unit:
        return True
    return clan_name(slot.unit) == card.unit


# The cost of a matching: every matched card saves this much, every card of shift k costs
# k (more matched cards first, then the smaller shifts).
_MATCHED = 1000
_State = tuple[int, int]  # (shift of the last matched card, index of its reference card)


def _best_matches(
    slots: tuple[Slot, ...], options: list[list[list[int]]], cards: int, known: set[str]
) -> list[set[int | None]] | None:
    """Per slot: the reference cards (None: unmatched) it has in the best matchings; None
    when there is no matching at all."""
    count = len(slots)

    def steps(number: int, state: _State) -> list[tuple[int | None, _State, int]]:
        shift, last = state
        found: list[tuple[int | None, _State, int]] = []
        for later in range(shift, MAX_ADDED + 1):
            for index in options[number][later]:
                if index > last:
                    found.append((index, (later, index), later - _MATCHED))
        if slots[number].unit not in known:
            found.append((None, state, 0))
        return found

    states = [(shift, last) for shift in range(MAX_ADDED + 1) for last in range(-1, cards)]
    infinity = float("inf")
    after: list[dict[_State, float]] = [{} for _ in range(count + 1)]
    after[count] = {state: 0 for state in states}
    for number in range(count - 1, -1, -1):
        for state in states:
            after[number][state] = min(
                (cost + after[number + 1][then] for _, then, cost in steps(number, state)),
                default=infinity,
            )
    best = after[0][(0, -1)]
    if best == infinity:
        return None
    chosen: list[set[int | None]] = []
    before: dict[_State, float] = {(0, -1): 0}
    for number in range(count):
        here: set[int | None] = set()
        reached: dict[_State, float] = {}
        for state, spent in before.items():
            for index, then, cost in steps(number, state):
                total = spent + cost
                if total + after[number + 1][then] == best:
                    here.add(index)
                if total < reached.get(then, infinity):
                    reached[then] = total
        chosen.append(here)
        before = reached
    return chosen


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
