"""The count "xN" of a card of the troop bar: ``read_count`` on real strips and damaged ones."""

import cv2
import frames
import numpy as np
import pytest

from cocbot.counters import load_digit_templates, load_glyph_template, read_count
from cocbot.errors import VisionError
from cocbot.geometry import Region
from cocbot.vision import TEMPLATES_DIR

# The count strip of the layout, relative to a card.
STRIP = Region(26, 2, 49, 20)


@pytest.fixture(scope="module")
def digits():
    return load_digit_templates(TEMPLATES_DIR / "digits")


@pytest.fixture(scope="module")
def times():
    return load_glyph_template(TEMPLATES_DIR / "troop_bar" / "times.png")


def strip_of(unit: str) -> np.ndarray:
    return STRIP.crop(frames.troop_card(unit)).copy()


def sign_patch() -> np.ndarray:
    """The "x" of the archer card with its outline and shadow (strip columns 24..33)."""
    return strip_of("archer")[2:19, 22:35]


def with_sign(counter: np.ndarray, gap: int = 2, lift: int = 0) -> np.ndarray:
    """A counter strip of the village with the "x" of a card in front of its number,
    ``lift`` pixels above the baseline of the number."""
    strip = counter.copy()
    white = (strip.min(axis=2) >= 200).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(white, connectivity=8)
    boxes = [tuple(int(v) for v in stats[i][:4]) for i in range(1, count) if stats[i][3] >= 8]
    left, top, _, height = min(boxes)
    bottom = top + height - 1
    patch = sign_patch()
    # In the patch the glyph is columns 2..11 and ends in row 12.
    x, y = left - gap - 12, bottom - 13 - lift
    strip[y : y + patch.shape[0], x : x + patch.shape[1]] = patch
    return strip


COUNTERS = sorted(
    path.stem
    for path in (frames.DATA_DIR / "counters").glob("*.png")
    if "_unreadable_" not in path.stem
)


@pytest.mark.parametrize(
    ("unit", "count"), [("archer", 5), ("pekka", 11), ("overgrowth_spell", 5), ("rage_spell", 1)]
)
def test_the_count_of_a_real_card(digits, times, unit, count):
    assert read_count(strip_of(unit), digits, times) == count


@pytest.mark.parametrize("unit", ["wall_wrecker", "barbarian_king", "archer_queen", "grand_warden"])
def test_a_card_without_a_count_reads_none(digits, times, unit):
    assert read_count(strip_of(unit), digits, times) is None


@pytest.mark.parametrize("name", COUNTERS)
def test_every_digit_is_read_behind_the_sign(digits, times, name):
    # Only 1 and 5 were seen in a real count; the other digits come from the counters of
    # the village, which are written in the same font.
    strip = frames.counter_strip(name)
    assert read_count(strip, digits, times) is None
    assert read_count(with_sign(strip), digits, times) == int(name.split("_")[-2])


def test_the_sign_must_be_close_to_the_number(digits, times):
    strip = frames.counter_strip("gems_2524_1")
    assert read_count(with_sign(strip, gap=3), digits, times) == 2524
    assert read_count(with_sign(strip, gap=5), digits, times) is None


def test_a_digit_is_no_sign_and_a_sign_is_no_digit(digits, times):
    # "11" without the x: the first 1 is not taken for the sign.
    eleven = strip_of("pekka")
    eleven[:, :31] = eleven[:, :1]
    assert read_count(eleven, digits, times) is None
    # "xx": the sign alone, and twice.
    alone = strip_of("archer")
    alone[:, 35:] = alone[:, :14]
    assert read_count(alone, digits, times) is None
    twice = strip_of("archer")
    twice[:, 35:48] = twice[:, 22:35]
    assert read_count(twice, digits, times) is None
    # A digit template in the place of the sign template reads nothing either.
    assert read_count(strip_of("archer"), digits, digits["5"]) is None


def test_a_count_that_touches_the_border_or_stands_left_is_not_read(digits, times):
    strip = strip_of("pekka")
    assert read_count(strip[:, 21:], digits, times) is None  # the x is cut
    assert read_count(strip[4:], digits, times) is None  # the digits reach the top
    wide = np.concatenate([strip, np.repeat(strip[:, :1], 9, axis=1)], axis=1)
    assert read_count(wide, digits, times) is None  # 14 pixels right of the last digit
    assert read_count(wide[:, :-2], digits, times) == 11
    assert read_count(wide[:, :-2], digits, times, max_right_slack=11) is None


def test_a_count_without_its_last_digit_is_not_a_shorter_count(digits, times):
    # "x11" ends 5 pixels before the edge of the strip. Without its last 1 (columns
    # 39..43) "x1" ends 12 before it: one digit and its gap further left.
    strip = strip_of("pekka")
    assert read_count(strip, digits, times, max_right_slack=5) == 11
    assert read_count(strip, digits, times, max_right_slack=4) is None
    for start in (37, 38, 39):
        cut = strip.copy()
        cut[:, start:] = cut[:, :1]
        assert read_count(cut, digits, times) == 1
        assert read_count(cut, digits, times, max_right_slack=11) is None
    # The slack of the layout takes every real count and none that lost a digit.
    for unit in ("archer", "pekka", "overgrowth_spell", "rage_spell"):
        assert read_count(strip_of(unit), digits, times, max_right_slack=7) is not None


def test_the_sign_has_the_size_and_the_shadow_of_a_glyph(digits, times):
    strip = strip_of("archer")  # the x: columns 24..33, rows 5..14, its shadow below
    assert read_count(strip, digits, times) == 5
    low = strip.copy()
    low[:6, 22:35] = low[:6, :13]  # the top row of the x is gone: too low for a glyph
    assert read_count(low, digits, times) is None
    flat = strip.copy()
    flat[15:, 22:35] = flat[15:, :13]  # the header instead of the shadow below the x
    assert read_count(flat, digits, times) is None


def test_the_sign_must_fit_its_template_and_no_digit(digits, times):
    strip = strip_of("archer")
    # A template the x fits only to 78 %; no digit comes close to the x either way.
    assert read_count(strip, digits, times * 0.9) == 5
    assert read_count(strip, digits, times * 0.8) is None
    # "11" with the 1 as the sign template: the first 1 fits it and the digit 1 alike.
    eleven = strip_of("pekka")
    eleven[:, :31] = eleven[:, :1]
    assert read_count(eleven, digits, digits["1"]) is None


def test_the_sign_stands_on_the_baseline_of_the_number(digits, times):
    strip = frames.counter_strip("gems_2524_1")
    assert read_count(with_sign(strip, lift=1), digits, times) == 2524
    assert read_count(with_sign(strip, lift=2), digits, times) is None


def test_the_digits_behind_the_sign_are_evenly_spaced(digits, times):
    # "x1 1": six more columns between the two digits.
    strip = strip_of("pekka")
    apart = np.concatenate([strip[:, :38], np.repeat(strip[:, :1], 6, axis=1), strip[:, 38:]], 1)
    assert read_count(apart[:, 6:], digits, times) is None
    assert read_count(np.concatenate([strip[:, :38], strip[:, 38:]], 1), digits, times) == 11


def test_something_bright_beside_the_count_makes_it_none(digits, times):
    strip = strip_of("archer")
    strip[6:16, 4:10] = 255
    assert read_count(strip, digits, times) is None


def test_bad_count_inputs_are_vision_errors(digits, times):
    with pytest.raises(VisionError):
        read_count(np.zeros((20, 49), np.uint8), digits, times)
    with pytest.raises(VisionError, match="ten digits"):
        read_count(strip_of("archer"), {"0": digits["0"]}, times)
