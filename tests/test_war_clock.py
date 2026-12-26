"""The time left in the header of the war maps."""

import cv2
import numpy as np
import pytest
from war_game import map_frame

from cocbot import scaled
from cocbot.geometry import Region
from cocbot.war_clock import time_left

# The letters of "23H 48M" on our map, and where the digits before them begin.
H, M = Region(585, 80, 13, 18), Region(619, 80, 20, 18)
PLATE = (70, 80, 85)


def test_the_times_that_were_seen():
    assert time_left(map_frame(True, "battle")) == (23 * 60 + 56) * 60
    assert time_left(map_frame(False, "battle")) == (23 * 60 + 48) * 60
    assert time_left(map_frame(False, "preparation")) == (9 * 60 + 49) * 60


def test_no_time_is_none():
    assert time_left(map_frame(True, "ended")) is None
    assert time_left(map_frame(True, "strange")) is None


@pytest.mark.parametrize("cover", [H, M])
def test_a_missing_letter_makes_no_other_time(cover):
    frame = map_frame(False, "battle")
    cover.crop(frame)[:] = PLATE
    assert time_left(frame) is None


@pytest.mark.parametrize("x", range(565, 640))
def test_a_time_that_is_partly_covered_is_never_another_one(x):
    frame = map_frame(False, "battle")
    frame[76:98, x : x + 9] = PLATE
    assert time_left(frame) in (None, (23 * 60 + 48) * 60)


def test_words_in_the_place_of_the_time_are_none():
    frame = map_frame(True, "strange")
    cv2.putText(frame, "SOON", (560, 94), cv2.FONT_HERSHEY_DUPLEX, 0.6, (80, 100, 235), 2)
    assert time_left(frame) is None


@pytest.mark.parametrize("shift", [-0.4, 0.0, 0.4])
def test_a_scaled_picture_gives_the_same_time_or_none(shift):
    frame = map_frame(False, "battle")
    moved = cv2.warpAffine(
        frame, np.float32([[1, 0, shift], [0, 1, shift]]), (1200, 750), flags=cv2.INTER_CUBIC
    )
    with scaled.reading_scaled():
        assert time_left(moved) in (None, (23 * 60 + 48) * 60)
