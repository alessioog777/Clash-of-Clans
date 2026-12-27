"""The health bar on a hero's card (hero_health), on cards cut out of recordings and, where the
name says so, out of lossless pictures."""

import cv2
import frames
import numpy as np
import pytest

from cocbot.hero_health import fallen, health

CARDS = frames.REPO_ROOT / "tests" / "data" / "hero_health"
# Where the crops were taken: this row, and this many columns left of the card.
TOP, MARGIN = 612, 5


def shown(name, left=470):
    card = cv2.imread(str(CARDS / f"{name}.png"))
    frame = np.full((750, 1200, 3), (60, 140, 110), np.uint8)
    height, width = card.shape[:2]
    frame[TOP : TOP + height, left - MARGIN : left - MARGIN + width] = card
    return frame


@pytest.mark.parametrize(
    "name",
    [
        "duke_100",
        "duke_95",
        "duke_used_42",
        "duke_used_06",
        "warden_36",
        "warden_06",
        "warden_used_68",
        # Darker than most, as after every use by the game itself.
        "warden_used_06",
        "king_used_lossless_85",
        "king_lossless_81",
        "warden_lossless_98",
        "warden_lossless_65",
        "warden_lossless_24",
    ],
)
@pytest.mark.parametrize("left", [118, 470, 1010])
def test_the_filled_share_is_read_wherever_the_card_is(name, left):
    wanted = int(name.rsplit("_", 1)[1]) / 100
    # The place of a card is known to a pixel, that of a grey one to two on the left.
    for off in (-2, -1, 0) if "used" in name else (-1, 0):
        near = 0.05 if off == -2 else 0.035
        assert health(shown(name, left), left + off) == pytest.approx(wanted, abs=near)
    assert not fallen(shown(name, left), left)


@pytest.mark.parametrize("name", ["duke_fallen", "warden_fallen", "minion_lossless_fallen"])
def test_a_fallen_hero_has_no_bar(name):
    assert health(shown(name), 470) is None
    assert fallen(shown(name), 470)


@pytest.mark.parametrize("name", ["duke_empty", "duke_grown", "duke_untouched"])
def test_what_is_no_clear_bar_is_not_read(name):
    # Nothing left but not fallen yet; the card larger for a moment; not put down.
    assert health(shown(name), 470) is None
    assert not fallen(shown(name), 470)


def test_no_card_and_the_ends_of_the_frame():
    frame = np.full((750, 1200, 3), (60, 140, 110), np.uint8)
    for left in (-20, 0, 600, 1130, 1190):
        assert health(frame, left) is None and not fallen(frame, left)


def test_a_wrong_colour_for_the_share_is_no_reading():
    frame = shown("duke_100")
    # Green at a tenth: the game shows that in red, so something covers the bar.
    frame[TOP : TOP + 20, 470 + 13 : 470 + 80] = 20
    assert health(frame, 470) is None
