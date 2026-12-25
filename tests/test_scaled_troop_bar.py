"""The troop bar in a scaled picture: a simulation, the cards of the other tests drawn at
1446x904 and back. The live bar of 25.12. was read the same way (not kept: it is large)."""

from dataclasses import replace

import cv2
import frames
import numpy as np
import pytest
from test_troop_bar import hazy
from test_troop_cards import STATES

from cocbot import scaled
from cocbot.troop_bar import CardState, SlotKind, TroopBar, read_troop_bar, with_known_units

READY, DEPLOYED, SPENT = CardState.READY, CardState.DEPLOYED, CardState.SPENT


def there_and_back(frame: np.ndarray) -> np.ndarray:
    large = cv2.resize(frame, (1446, 904), interpolation=cv2.INTER_CUBIC)
    return cv2.resize(large, (1200, 750), interpolation=cv2.INTER_CUBIC)


def both_reads(frame: np.ndarray):
    layout = frames.shipped_troop_bar_layout()
    exact = read_troop_bar(frame, layout)
    with scaled.reading_scaled():
        return exact, read_troop_bar(there_and_back(frame), layout)


@pytest.mark.parametrize("name", STATES)
def test_every_form_of_a_card_is_read_the_same(name):
    exact, soft = both_reads(frames.put_state_card(frames.bar_frame(1, ()), name, 400))
    assert len(soft.slots) == 1
    one, other = exact.slots[0], soft.slots[0]
    assert (one.kind, one.unit, one.count, one.state) == (
        other.kind,
        other.unit,
        other.count,
        other.state,
    )


@pytest.mark.parametrize("haze", (0.05, 0.12, 0.2))
def test_a_haze_never_makes_another_card(haze):
    cards = [(hazy(frames.troop_card(unit), haze), x) for unit, x in frames.ARMY]
    soft = both_reads(frames.bar_frame(1, cards))[1]
    clear = both_reads(frames.bar_frame(1))[0]
    for one, other in zip(clear.slots, soft.slots, strict=True):
        assert other.kind in (None, one.kind)
        assert other.unit in (None, one.unit)
        assert other.count in (None, one.count)


# The hero cards of three live bars of 25.12. (a 1446x904 window), from the untouched bar on.
LIVE = {
    "warden": (READY, READY, DEPLOYED, READY),
    "out": (DEPLOYED, DEPLOYED, SPENT, READY),
    "gone": (SPENT, SPENT, SPENT, SPENT),
}
LIVE_AT = (394, 479, 563, 647)
LIVE_X, LIVE_Y = 385, 610


def live_bar(name: str) -> np.ndarray:
    image = cv2.imread(str(frames.DATA_DIR / "scaled" / f"heroes_{name}.png"))
    frame = np.zeros((750, 1200, 3), np.uint8)
    frame[LIVE_Y : LIVE_Y + image.shape[0], LIVE_X : LIVE_X + image.shape[1]] = image
    return frame


@pytest.mark.parametrize("name", LIVE)
def test_the_heroes_that_are_out_are_seen_in_a_live_scaled_picture(name):
    # Without this every hero took 12 s: the bot did not see that its card had gone out.
    with scaled.reading_scaled():
        bar = read_troop_bar(live_bar(name), frames.shipped_troop_bar_layout())
    assert bar.clean
    assert tuple(slot.state for slot in bar.slots) == LIVE[name]
    assert all(slot.kind is SlotKind.HERO for slot in bar.slots)
    for slot, x in zip(bar.slots, LIVE_AT, strict=True):
        assert abs(slot.rect.x - x) <= 3


def test_the_heroes_that_are_out_keep_their_names():
    layout = frames.shipped_troop_bar_layout()
    with scaled.reading_scaled():
        reference = read_troop_bar(live_bar("warden"), layout)
        names = ("minion_prince", "dragon_duke", "grand_warden", "royal_champion")
        slots = zip(reference.slots, names, strict=True)
        reference = TroopBar(tuple(replace(slot, unit=name) for slot, name in slots))
        for name in LIVE:
            known = with_known_units(read_troop_bar(live_bar(name), layout), reference)
            assert tuple(slot.unit for slot in known.slots) == names


@pytest.mark.parametrize("name", LIVE)
def test_a_card_is_out_only_with_the_top_of_a_taller_card(name):
    frame = live_bar(name)
    frame[:641] = 60
    with scaled.reading_scaled():
        bar = read_troop_bar(frame, frames.shipped_troop_bar_layout())
    states = {slot.state for slot in bar.slots} if bar else set()
    assert not states & {DEPLOYED, SPENT}


def test_a_tree_above_an_untouched_card_makes_no_deployed_one():
    # Live 25.12.: the map above the card looked like the top edge of a taller one, no card
    # could be tapped and not one troop was put down.
    layout = frames.shipped_troop_bar_layout()
    frame = there_and_back(frames.bar_frame(1))
    with scaled.reading_scaled():
        before = read_troop_bar(frame, layout)
        frame[612:624] = 60
        frame[619:621] = 200
        assert read_troop_bar(frame, layout) == before
    assert before.clean and any(slot.kind is SlotKind.HERO for slot in before.slots)
