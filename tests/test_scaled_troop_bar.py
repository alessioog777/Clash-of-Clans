"""The troop bar in a scaled picture: a simulation, the cards of the other tests drawn at
1446x904 and back. The live bar of 25.12. was read the same way (not kept: it is large)."""

import cv2
import frames
import numpy as np
import pytest
from test_troop_bar import hazy
from test_troop_cards import STATES

from cocbot import scaled
from cocbot.troop_bar import read_troop_bar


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
