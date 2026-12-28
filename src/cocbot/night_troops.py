"""Other troops for a night battle, chosen in the scouting time before the first one goes down.

The green button on a card of the bar opens the window "Change Troops"; a tap on a troop in it
changes the card and closes the window. ``night.troops`` names the wanted army. Whether a
change lasts into the next battle is not known, so every battle looks at its cards and changes
only what differs. With ``night.troops_every`` that army fights in every n-th battle only and
``night.troops_usual`` in the others.

Under the window lie "Boost Army" and "Boost Heroes", which cost gems or potions: a troop is
taken above them, and only right after the window was seen on two frames. Whatever goes wrong
is logged, and the battle is fought with the troops that are there. A window that stays open is
closed by ``NightPlacing``. After one that did not open no other card is changed: it may still
come, and would then be taken for the window of the next card.
"""

import logging
from collections.abc import Callable, Collection, Mapping

from cocbot import scaled
from cocbot.geometry import Frame, Point
from cocbot.night_cards import CardState, read_cards, slot_troop
from cocbot.night_hand import SAME_PX, NightHand, near
from cocbot.night_layout import TROOP_SWAPS, TROOP_WINDOW_CARDS
from cocbot.night_record import BattleRecord
from cocbot.night_swap import TAKE_Y, swap_button
from cocbot.night_vision import battle_phase, change_window, found
from cocbot.state import Screen
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.night")

LOOK_S = 0.2
# For one card, and for all of them.
CARD_S = 4.0
ALL_S = 25.0
# The game starts the battle by itself some 57 s after the base is shown; no change begins in
# the last 15 s of them.
STARTS_S = 57.0
LEFT_S = 15.0
# Frames of the open window without the wanted troop.
MAX_MISSING = 3
NOT_OPEN = "the window did not open"
# 0.94 and more on the pictures of two windows, the next troop 0.43; difference 15 at most.
SCORE, DIFF = 0.85, 25.0


def read_troops(frame: Frame, slots: Collection[int]) -> dict[int, str]:
    """The troops on these cards, without those that are not read (and the hero)."""
    if scaled.wide():
        return {}
    names = {slot: slot_troop(frame, slot) for slot in slots if slot > 0}
    return {slot: name for slot, name in names.items() if name is not None}


def same_army(kinds: Mapping[int, str], army: tuple[str, ...], slots: Collection[int]) -> bool:
    """The cards ``slots`` show the troops of ``army`` (slot 1 first)."""
    wanted = dict(enumerate(army, 1))
    return bool(army and slots) and all(kinds.get(s, "") == wanted.get(s) for s in slots)


def _plan(hand: NightHand) -> tuple[str, tuple[str, ...]]:
    """Which army fights this battle. Counts the battle."""
    config = hand.config
    due = True
    if config.troops_every > 1:
        try:
            due = hand.memory.troops_turn(config.troops_every)
        except OSError as exc:
            log.warning(format_event("night_troops_not_counted") + f" - {exc}")
            due = False
    return ("troops", config.troops) if due else ("usual", config.troops_usual)


def change_troops(
    hand: NightHand,
    settled: Callable[[], Frame],
    look: Callable[[], Frame],
    record: BattleRecord,
) -> dict[int, str]:
    """Bring the cards of the first stage to the wanted army. ``settled`` and ``look`` give a
    frame of the bar without a window over it. Returns the troops seen on the cards; empty
    when it did not look at them."""
    start = hand.clock()
    if scaled.wide() or not hand.config.troops:
        return {}
    record.army_plan, army = _plan(hand)
    log.info(format_event("night_troops", plan=record.army_plan, change=bool(army)))
    if not army:
        return {}
    frame = settled()
    kinds = read_troops(frame, range(1, len(army) + 1))
    late = False
    until = min(hand.clock() + ALL_S - CARD_S, start + STARTS_S - LEFT_S)
    for slot, name in enumerate(army, 1):
        state = read_cards(frame)[slot]
        before = slot_troop(frame, slot)
        if state is CardState.EMPTY or before == name:
            continue
        begun, unsure = hand.clock(), hand.army_unsure
        if battle_phase(frame) is not Screen.NIGHT_SCOUT:
            why = "not scouting"
        elif begun > until:
            why = "no time left"
        elif late:
            why = "the window of another card may still come"
        elif state is not CardState.READY or not swap_button(frame, TROOP_SWAPS[slot - 1]):
            why = "no button"
        else:
            why = _change(hand, slot, name)
            late = why == NOT_OPEN
            frame = look()
            shown = slot_troop(frame, slot)
            if why and shown == name:
                # Changed after all: only its window closed late, or ``look`` closed it.
                why, hand.army_unsure = "", unsure
            kinds.pop(slot, None)
            if not why or shown is not None:
                kinds[slot] = shown or name
        event = "night_troop_not_changed" if why else "night_troop_changed"
        text = format_event(
            event, slot=slot, before=before, troop=name, s=round(hand.clock() - begun, 1)
        )
        if why:
            record.army_failed[slot] = why
            log.warning(f"{text} - {why}")
        else:
            log.info(text)
    return kinds


def _change(hand: NightHand, slot: int, name: str) -> str:
    """One card; "" once it shows the troop, else why not."""
    until = hand.clock() + CARD_S
    hand.tapper.tap("swap_troop", TROOP_SWAPS[slot - 1].center())
    last: Point | None = None
    opened = missing = 0
    while True:
        frame = hand.frame()
        # Only a look that was taken in time is followed by a tap.
        if hand.clock() >= until:
            return "the window did not stand still" if opened else NOT_OPEN
        at = None
        if change_window(frame):
            opened += 1
            at = found(frame, f"card_{name}", TROOP_WINDOW_CARDS, SCORE, DIFF)
            missing = missing + 1 if at is None else 0
            if missing >= MAX_MISSING:
                return "the troop is not in the window"
        if at is not None and last is not None and near(at, last, SAME_PX):
            break
        last = at
        hand.sleep(LOOK_S)
    hand.tapper.tap("take_troop", Point(at.x, TAKE_Y))
    while True:
        frame = hand.frame()
        is_open = change_window(frame)
        shown = None if is_open else slot_troop(frame, slot)
        if shown == name:
            return ""
        if hand.clock() >= until:
            return "the window stayed open" if is_open else f"the card shows {shown}"
        hand.sleep(LOOK_S)
