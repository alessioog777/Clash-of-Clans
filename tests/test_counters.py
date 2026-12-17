"""The counter reader on real counter strips (tests/data/counters) and on damaged ones."""

import shutil
from pathlib import Path

import cv2
import frames
import numpy as np
import pytest

from cocbot import counters
from cocbot.counters import CounterSpec, load_digit_templates, read_counters, read_number
from cocbot.errors import VisionError
from cocbot.geometry import Point
from cocbot.vision import TEMPLATES_DIR

DIGITS_DIR = TEMPLATES_DIR / "digits"
STRIPS = sorted(path.stem for path in (frames.DATA_DIR / "counters").glob("*.png"))
READABLE = [name for name in STRIPS if "_unreadable_" not in name]
UNREADABLE = [name for name in STRIPS if "_unreadable_" in name]
SPECS = tuple(
    CounterSpec(name, frames.COUNTER_REGIONS[name], *frames.ICON_PROBES[name])
    for name in frames.COUNTER_REGIONS
)
BACKGROUND = (40, 40, 40)


@pytest.fixture(scope="module")
def digits():
    return load_digit_templates(DIGITS_DIR)


def test_the_test_data_is_complete():
    assert len(READABLE) == 24
    assert len(UNREADABLE) == 3
    assert {name.rsplit("_", 2)[0] for name in READABLE} == set(frames.COUNTER_REGIONS)


@pytest.mark.parametrize("name", READABLE)
def test_every_strip_reads_the_value_in_its_name(digits, name):
    assert read_number(frames.counter_strip(name), digits) == int(name.split("_")[-2])


@pytest.mark.parametrize("name", UNREADABLE)
def test_a_strip_with_a_particle_behind_the_digits_reads_none(digits, name):
    assert read_number(frames.counter_strip(name), digits) is None


def test_an_empty_strip_reads_none(digits):
    assert read_number(np.full((24, 120, 3), BACKGROUND, np.uint8), digits) is None
    assert read_number(frames.texture(1)[20:44, 1030:1150].copy(), digits) is None


def blank_glyphs(strip, indexes) -> int:
    """Paint over the white glyphs with these indexes (left to right); return the count."""
    white = (strip.min(axis=2) >= 200).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(white, connectivity=8)
    boxes = sorted(tuple(int(v) for v in stats[label][:4]) for label in range(1, count))
    for index in indexes:
        x, y, w, h = boxes[index]
        strip[max(0, y - 1) : y + h + 1, max(0, x - 1) : x + w + 1] = BACKGROUND
    return len(boxes)


def test_a_glyph_sized_blob_makes_the_number_unreadable(digits):
    strip = frames.counter_strip("gems_2524_1").copy()
    assert read_number(strip, digits) == 2524
    # Like the white cross of the plus button left of the gems: as tall as a digit.
    cv2.rectangle(strip, (20, 6), (27, 18), (255, 255, 255), -1)
    assert read_number(strip, digits) is None


def test_a_bright_bar_left_of_the_number_is_not_a_leading_one(digits, monkeypatch):
    # Something bright behind the bar: as tall as a digit, bottom-aligned and one group
    # gap left of the first digit. Its shape fits the digit 1, but it has no black font
    # shadow below it (the bar is there instead).
    strip = frames.counter_strip("dark_elixir_183900_1").copy()
    strip[6:19, 31:35] = 255
    assert read_number(strip, digits) is None
    # Without the shadow rule exactly this strip is read as a wrong number.
    monkeypatch.setattr("cocbot.counters._SHADOW_MAX", 255)
    assert read_number(strip, digits) == 1183900


@pytest.mark.parametrize("name", READABLE)
def test_every_real_glyph_has_the_font_shadow(name):
    from cocbot.counters import _glyphs

    glyphs = [glyph for glyph in _glyphs(frames.counter_strip(name)) if glyph.h >= 8]
    assert len(glyphs) == len(name.split("_")[-2])
    for glyph in glyphs:
        assert glyph.shadow >= 3
        assert glyph.shadow * 5 >= glyph.w * 3


def test_a_small_speck_is_ignored(digits):
    strip = frames.counter_strip("gems_2524_1").copy()
    strip[4:7, 20:23] = 255
    assert read_number(strip, digits) == 2524


def test_a_removed_middle_digit_breaks_the_gap_rule(digits):
    strip = frames.counter_strip("gold_5374895_1").copy()
    assert blank_glyphs(strip, [5]) == 7
    assert read_number(strip, digits) is None


def test_a_number_that_is_not_right_aligned_reads_none(digits):
    strip = frames.counter_strip("dark_elixir_75515_1")
    assert read_number(strip, digits) == 75515
    shifted = np.full_like(strip, BACKGROUND)
    shifted[:, :-15] = strip[:, 15:]
    assert read_number(shifted, digits) is None


def test_a_leading_zero_reads_none(digits):
    strip = frames.counter_strip("elixir_2407129_1").copy()
    blank_glyphs(strip, [0])
    assert read_number(strip, digits) == 407129
    blank_glyphs(strip, [0])
    assert read_number(strip, digits) is None  # "07129"


def test_read_counters_reads_all_four(digits):
    assert read_counters(frames.village_frame(3), SPECS, digits) == frames.DEFAULT_VALUES


def test_a_wrong_icon_colour_hides_that_counter_only(digits):
    frame = frames.village_frame(3)
    probe, _ = frames.ICON_PROBES["elixir"]
    frames.put(frame, np.full((12, 12, 3), (40, 200, 40), np.uint8), Point(probe.x, probe.y))
    expected = {**frames.DEFAULT_VALUES, "elixir": None}
    assert read_counters(frame, SPECS, digits) == expected
    # Inside the tolerance the row still counts.
    near = tuple(value - 25 if value > 100 else value + 25 for value in (255, 51, 223))
    frames.put(frame, np.full((12, 12, 3), near, np.uint8), Point(probe.x, probe.y))
    assert read_counters(frame, SPECS, digits) == frames.DEFAULT_VALUES


def test_an_empty_row_reads_none(digits):
    frame = frames.village_frame(3, counters={"gems": None})
    assert read_counters(frame, SPECS, digits)["gems"] is None


def test_a_region_outside_the_frame_is_a_vision_error(digits):
    small = frames.village_frame(3)[:, :1100].copy()
    with pytest.raises(VisionError, match="gold"):
        read_counters(small, SPECS, digits)


def test_bad_inputs_are_vision_errors(digits):
    with pytest.raises(VisionError):
        read_number(np.zeros((24, 120), np.uint8), digits)
    with pytest.raises(VisionError, match="ten digits"):
        read_number(frames.counter_strip("gems_2524_1"), {"0": digits["0"]})


def copy_digits(tmp_path: Path) -> Path:
    target = tmp_path / "digits"
    shutil.copytree(DIGITS_DIR, target)
    return target


def test_shipped_digit_templates_load(digits):
    assert sorted(digits) == list("0123456789")
    assert all(template.shape == (36, 32) for template in digits.values())


def test_a_missing_digit_template_is_a_vision_error(tmp_path):
    directory = copy_digits(tmp_path)
    (directory / "7.png").unlink()
    with pytest.raises(VisionError, match="cannot read digit template"):
        load_digit_templates(directory)


def test_a_wrong_digit_template_is_a_vision_error(tmp_path):
    directory = copy_digits(tmp_path)
    (directory / "3.png").write_bytes(b"not an image")
    with pytest.raises(VisionError, match="not a readable image"):
        load_digit_templates(directory)
    cv2.imwrite(str(directory / "3.png"), np.zeros((18, 16, 3), np.uint8))
    with pytest.raises(VisionError, match="16x18"):
        load_digit_templates(directory)
    cv2.imwrite(str(directory / "3.png"), np.zeros((18, 16), np.uint8))
    with pytest.raises(VisionError, match="empty"):
        load_digit_templates(directory)


def rolled_similarities(patch: np.ndarray, templates: np.ndarray) -> np.ndarray:
    """The reference: every shift built with np.roll, one by one."""
    shift = counters._MAX_SHIFT
    shifted = np.stack(
        [
            np.roll(np.roll(patch, dy, 0), dx, 1)
            for dy in range(-shift, shift + 1)
            for dx in range(-shift, shift + 1)
        ]
    )
    a = shifted.reshape(1, len(shifted), -1)
    b = templates.reshape(len(templates), 1, -1)
    overlap = np.minimum(a, b).sum(axis=2, dtype=np.float64)
    union = np.maximum(a, b).sum(axis=2, dtype=np.float64)
    ratio = np.divide(overlap, union, out=np.zeros_like(overlap), where=union > 0)
    return ratio.max(axis=1)


def test_the_shifted_comparison_is_exactly_the_one_built_with_roll():
    rng = np.random.default_rng(11)
    for _ in range(50):
        patch = rng.random((36, 32), dtype=np.float32) * (rng.random((36, 32)) > 0.4)
        templates = rng.random((10, 36, 32), dtype=np.float32)
        templates[3] = np.roll(patch, (2, -1), (0, 1))  # a perfect fit after a shift
        expected = rolled_similarities(patch, templates)
        assert np.array_equal(counters._similarities(patch, templates), expected)
        assert expected[3] == 1.0
