import battle_frames
import frames
import numpy as np
import pytest

from cocbot.dimming import COUNTER_AREA, FRAME_SIZE, is_dimmed


@pytest.mark.parametrize("builder", [frames.village_frame, frames.dialog_frame])
@pytest.mark.parametrize("seed", range(3))
def test_a_frame_with_lit_counters_is_not_dimmed(builder, seed):
    assert is_dimmed(builder(seed)) is False


@pytest.mark.parametrize("share", [0.55, 0.6, 0.63])
@pytest.mark.parametrize("seed", range(3))
def test_a_darkened_frame_is_dimmed(share, seed):
    assert is_dimmed(battle_frames.dimmed(frames.village_frame(seed), share)) is True


def test_the_windows_over_the_village_are_dimmed():
    assert is_dimmed(frames.popup_frame()) is True
    assert is_dimmed(frames.army_window_frame()) is True
    assert is_dimmed(battle_frames.notification_frame()) is True


@pytest.mark.parametrize("share", [0.72, 0.8, 0.9])
def test_a_brightness_in_between_gets_no_answer(share):
    # A frame caught while the game fades.
    assert is_dimmed(battle_frames.dimmed(frames.village_frame(), share)) is None


@pytest.mark.parametrize(
    "frame",
    [
        frames.texture(1),
        frames.loading_frame(),
        battle_frames.chest_frame(),
        np.zeros((750, 1200, 3), np.uint8),
        np.full((750, 1200, 3), 153, np.uint8),
        frames.village_frame()[:700],
        frames.village_frame()[:, :, 0],
    ],
)
def test_a_frame_without_counters_gets_no_answer(frame):
    assert is_dimmed(frame) is None


def test_white_all_over_is_lit():
    # The clouds of the attack search (every captured one reaches 253 and more).
    assert is_dimmed(np.full((750, 1200, 3), 255, np.uint8)) is False
    assert is_dimmed(np.full((750, 1200, 3), 253, np.uint8)) is False


def test_the_answer_does_not_depend_on_the_rest_of_the_frame():
    frame = frames.village_frame()
    area = COUNTER_AREA.crop(frame).copy()
    for share, expected in ((1.0, False), (0.6, True)):
        other = np.random.default_rng(5).integers(0, 256, frame.shape, dtype=np.uint8)
        COUNTER_AREA.crop(other)[:] = battle_frames.dimmed(area, share)
        assert is_dimmed(other) is expected
    assert (FRAME_SIZE.width, FRAME_SIZE.height) == (1200, 750)


def test_a_single_light_speck_does_not_make_dimmed_counters_lit():
    frame = battle_frames.dimmed(frames.village_frame())
    frame[40:43, 1040:1043] = 255
    assert is_dimmed(frame) is None
