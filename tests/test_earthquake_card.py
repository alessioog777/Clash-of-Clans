"""The used-up Earthquake spell card of the dragon army (the live battles of 2026-12-21).

Its grey rim starts 3 pixels right of where its picture puts the card, one more than the
picture search allowed: the grey card was not named, and in a bar without an added card
(``with_known_units`` allows 2 pixels there) no unit was carried over either. The third
Earthquake spell went out unseen, the step ended with "not_readable", and "spells_left"
tried the card once more. tests/data/troop_bar/states/earthquake_spell_empty.png: the card
of captures/en/dragon2 (frame 20261221-082720-470), its untouched place at x 992.
"""

import frames
import pytest

from cocbot.attack_cards import readable, used, went_out
from cocbot.troop_bar import CardState, SlotKind, read_troop_bar, with_known_units
from cocbot.troop_cards import find_used

EQ_X = dict(frames.DRAGON_ARMY)["earthquake_spell"]


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_troop_bar_layout()


def dragon_bar(seed: int = 0):
    cards = [(frames.dragon_card(unit), x) for unit, x in frames.DRAGON_ARMY]
    return frames.bar_frame(seed, cards)


@pytest.mark.parametrize("seed", [0, 6])
def test_the_used_up_earthquake_card_keeps_its_name_where_it_was(layout, seed):
    reference = read_troop_bar(dragon_bar(seed), layout)
    frame = dragon_bar(seed)
    frames.put_state_card(frame, "earthquake_spell_empty", EQ_X)
    bar = read_troop_bar(frame, layout)
    assert bar is not None and bar.clean
    slot = bar.slot("earthquake_spell")
    assert slot is not None
    assert (slot.kind, slot.count, slot.state, slot.rect.x) == (
        SlotKind.SPELL,
        0,
        CardState.EMPTY,
        EQ_X,
    )
    known = with_known_units(bar, reference)
    assert known is not None and known.slot("earthquake_spell") is not None
    card = known.slot("earthquake_spell")
    # What the battle asks of the card after the last spell: it went out, nothing is left.
    assert readable(card) and used(card) and went_out(1)(card)


def test_the_grey_picture_is_found_three_pixels_left_of_the_rim(layout):
    frame = frames.put_state_card(
        frames.enemy_frame(2, battle=True), "earthquake_spell_empty", EQ_X
    )
    (card,) = find_used(frame, layout)
    assert (card.unit, card.rect.x, card.count) == ("earthquake_spell", EQ_X, 0)
