"""The bubble detector on real bubble crops (tests/data/bubbles) in synthetic frames."""

from dataclasses import replace

import cv2
import frames
import numpy as np
import pytest

from cocbot.collect import (
    BUBBLE_SCALES,
    Bubble,
    annotate,
    detect_bubbles,
    is_covered,
    overlay_area,
    tap_order,
)
from cocbot.errors import VisionError
from cocbot.geometry import Point, Region

# Lowest score every positive crop must reach (measured on the live game).
POSITIVES = {
    "pos_gold_a": ("gold", 1.0),
    "pos_gold_b": ("gold", 0.94),
    "pos_gold_c": ("gold", 0.92),
    "pos_elixir_a": ("elixir", 1.0),
    "pos_elixir_b": ("elixir", 0.93),
    "pos_elixir_c": ("elixir", 0.89),
    "pos_elixir_d": ("elixir", 0.96),
    "pos_dark_elixir_a": ("dark_elixir", 1.0),
}
NEGATIVES = sorted(path.stem for path in (frames.DATA_DIR / "bubbles").glob("neg_*.png"))
AT = Point(500, 300)


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_layout().collect


@pytest.fixture(scope="module")
def small(layout):
    """The shipped layout with a small safe region around ``AT`` (faster to search)."""
    return replace(layout, safe_region=Region(400, 220, 260, 200), exclusions=())


def test_the_test_data_is_complete():
    names = {path.stem for path in (frames.DATA_DIR / "bubbles").glob("*.png")}
    assert set(POSITIVES) | set(NEGATIVES) == names
    assert len(NEGATIVES) == 8


@pytest.mark.parametrize("name", sorted(POSITIVES))
def test_a_real_bubble_is_found_with_its_kind(layout, name):
    kind, min_score = POSITIVES[name]
    (bubble,) = detect_bubbles(frames.village_frame(1, bubbles=[(name, AT)]), layout)
    assert bubble.kind == kind
    assert bubble.box == Region(AT.x, AT.y, 38, 36)
    assert bubble.score >= min_score - 0.005
    assert bubble.tappable is True and bubble.reason == ""
    assert bubble.center() == frames.bubble_tap_point(AT) == Point(519, 317)


@pytest.mark.parametrize("name", sorted(POSITIVES))
@pytest.mark.parametrize("factor", [0.976, 0.952])
def test_a_bubble_on_the_zoomed_out_village_is_found_with_its_kind(layout, name, factor):
    # `cocbot upgrade` leaves the village 2.5 to 5 % smaller than the default view.
    crop = frames.data(f"bubbles/{name}.png")
    size = (round(crop.shape[1] * factor), round(crop.shape[0] * factor))
    offset = frames.BUBBLE_OFFSETS.get(name, frames.BUBBLE_OFFSET)
    corner = Point(AT.x - round(offset.x * factor), AT.y - round(offset.y * factor))
    frame = frames.village_frame(1)
    frames.put(frame, cv2.resize(crop, size, interpolation=cv2.INTER_AREA), corner)
    (bubble,) = detect_bubbles(frame, layout)
    assert bubble.kind == POSITIVES[name][0]
    assert bubble.score >= 0.83
    assert abs(bubble.box.x - AT.x) <= 1 and abs(bubble.box.y - AT.y) <= 1
    assert bubble.tappable is True
    # The tap point lies within 2 pixels of the middle of the shrunk body.
    body = frames.bubble_tap_point(AT)
    centre = Point(AT.x + round((body.x - AT.x) * factor), AT.y + round((body.y - AT.y) * factor))
    assert abs(bubble.center().x - centre.x) <= 2 and abs(bubble.center().y - centre.y) <= 2
    assert BUBBLE_SCALES == (1.0, 0.95, 0.77)


@pytest.mark.parametrize("name", ["gold_a", "gold_b", "gold_c", "elixir_a", "elixir_b", "elixir_c"])
def test_a_bubble_on_the_fully_zoomed_out_village_is_found(small, name):
    frame = frames.village_frame(1)
    frames.put(frame, frames.data(f"bubbles_far/{name}.png"), AT)
    (bubble,) = detect_bubbles(frame, small)
    assert bubble.kind == name[:-2] and bubble.tappable is True
    middle = bubble.center()
    assert abs(middle.x - AT.x - 30) <= 4 and abs(middle.y - AT.y - 26) <= 6


@pytest.mark.parametrize("name", ["full_dark_elixir", "full_treasury"])
def test_a_red_bubble_of_a_full_storage_is_left_alone(small, name):
    frame = frames.village_frame(1)
    frames.put(frame, frames.data(f"bubbles_far/{name}.png"), AT)
    assert detect_bubbles(frame, small) == []


@pytest.mark.parametrize("name", NEGATIVES)
@pytest.mark.parametrize("seed", [1, 2])
def test_a_marker_that_is_no_bubble_yields_no_candidate(small, name, seed):
    frame = frames.village_frame(seed, bubbles=[(name, AT)])
    assert [bubble for bubble in detect_bubbles(frame, small) if bubble.tappable] == []


def test_texture_only_gives_no_candidates(layout):
    assert detect_bubbles(frames.texture(5), layout) == []
    assert detect_bubbles(frames.village_frame(6), layout) == []
    assert detect_bubbles(np.full((750, 1200, 3), 90, np.uint8), layout) == []


@pytest.mark.parametrize(
    ("at", "reason"),
    [
        (Point(980, 150), "excluded"),  # on the resource counters
        (Point(160, 590), "excluded"),  # on the event arrow beside the attack button
        (Point(122, 300), "border"),  # inside the safe region, but within the margin
        (Point(1040, 400), "border"),  # 2 px from the right border
        (Point(500, 116), "border"),
    ],
)
def test_a_real_bubble_where_no_tap_is_allowed_is_not_tappable(layout, at, reason):
    (bubble,) = detect_bubbles(frames.village_frame(1, bubbles=[("pos_gold_a", at)]), layout)
    assert bubble.kind == "gold" and bubble.score > 0.99
    assert bubble.tappable is False
    assert reason in bubble.reason
    assert tap_order([bubble], 3) == []


def test_a_bubble_across_the_safe_border_is_not_found_at_all(layout):
    # Half of the body lies in the left button column: the search never looks there.
    frame = frames.village_frame(1, bubbles=[("pos_gold_a", Point(100, 300))])
    assert detect_bubbles(frame, layout) == []


def test_the_margin_decides_exactly(layout):
    safe = layout.safe_region
    inside = Point(safe.x + layout.margin, 300)
    (bubble,) = detect_bubbles(frames.village_frame(1, bubbles=[("pos_gold_a", inside)]), layout)
    assert bubble.tappable is True
    outside = Point(safe.x + layout.margin - 1, 300)
    (bubble,) = detect_bubbles(frames.village_frame(1, bubbles=[("pos_gold_a", outside)]), layout)
    assert bubble.tappable is False


def test_a_bubble_with_a_grey_icon_fails_the_colour_gate(small):
    frame = frames.village_frame(1, bubbles=[("pos_gold_a", AT)])
    probe = small.icon_probe
    x, y = AT.x + probe.x, AT.y + probe.y
    icon = frame[y : y + probe.h, x : x + probe.w]
    grey = icon.mean(axis=2, keepdims=True).astype(np.uint8)
    icon[:] = grey
    assert detect_bubbles(frame, small) == []


def test_several_bubbles_come_best_first_and_one_per_place(layout):
    placed = [
        ("pos_elixir_b", Point(300, 200)),
        ("pos_gold_a", Point(500, 300)),
        ("pos_dark_elixir_a", Point(700, 450)),
        ("pos_gold_c", Point(820, 300)),
    ]
    bubbles = detect_bubbles(frames.village_frame(2, bubbles=placed), layout)
    assert sorted((bubble.kind, bubble.box.x, bubble.box.y) for bubble in bubbles) == [
        ("dark_elixir", 700, 450),
        ("elixir", 300, 200),
        ("gold", 500, 300),
        ("gold", 820, 300),
    ]
    scores = [bubble.score for bubble in bubbles]
    assert scores == sorted(scores, reverse=True)


def bubble(kind: str, score: float, tappable: bool = True, x: int = 500) -> Bubble:
    return Bubble(kind, Region(x, 300, 38, 36), score, tappable, "" if tappable else "no")


def test_tap_order_takes_the_best_tappable_bubble_of_every_kind():
    found = [
        bubble("gold", 0.90, x=200),
        bubble("gold", 0.99, tappable=False, x=300),
        bubble("gold", 0.95, x=400),
        bubble("elixir", 0.97, x=500),
        bubble("dark_elixir", 0.85, x=600),
    ]
    order = tap_order(found, 3)
    assert [(item.kind, item.box.x) for item in order] == [
        ("elixir", 500),
        ("gold", 400),
        ("dark_elixir", 600),
    ]
    assert [item.kind for item in tap_order(found, 2)] == ["elixir", "gold"]
    assert [item.kind for item in tap_order(found, 3, ["elixir"])] == ["gold", "dark_elixir"]
    assert tap_order(found, 0) == []
    assert tap_order([], 3) == []


def test_annotate_draws_on_a_copy(layout):
    frame = frames.village_frame(1, bubbles=[("pos_gold_a", AT), ("pos_elixir_a", Point(980, 150))])
    before = frame.copy()
    bubbles = detect_bubbles(frame, layout)
    image = annotate(frame, layout, bubbles)
    assert np.array_equal(frame, before)
    assert image.shape == frame.shape
    safe = layout.safe_region
    assert tuple(image[safe.y, safe.x + 50]) == (0, 0, 255)  # red: safe region
    assert tuple(image[AT.y - 1, AT.x + 10]) == (0, 200, 0)  # green: would be tapped
    assert tuple(image[150 - 1, 980 + 10]) == (0, 220, 255)  # yellow: verified, not tapped


def test_bad_frames_are_vision_errors(layout):
    with pytest.raises(VisionError):
        detect_bubbles(np.zeros((750, 1200), np.uint8), layout)
    with pytest.raises(VisionError, match="safe region"):
        detect_bubbles(np.zeros((300, 400, 3), np.uint8), layout)


def test_overlay_area_is_the_largest_patch_of_the_dialog_colour(layout):
    frame = frames.village_frame(3)
    assert overlay_area(frame, layout) < 20  # the texture has single pixels of that colour
    assert is_covered(frame, layout) is False
    frame[300:340, 500:540] = frames.DIALOG_FILL  # 1600 px
    frame[400:410, 500:510] = frames.DIALOG_FILL  # a second, separate patch
    assert 1600 <= overlay_area(frame, layout) < 1620
    assert is_covered(frame, layout) is True
    assert is_covered(frame, replace(layout, overlay_max_area=1600)) is False
    # Outside the safe region nothing counts.
    outside = frames.village_frame(3)
    outside[0:100, 0:100] = frames.DIALOG_FILL
    assert overlay_area(outside, layout) < 20


def test_the_inactivity_dialog_covers_the_village_whatever_the_classifier_says(layout):
    assert is_covered(frames.dialog_frame(1), layout) is True
    assert is_covered(frames.dialog_frame(1, title=False), layout) is True
    assert overlay_area(frames.dialog_frame(1), layout) > 50 * layout.overlay_max_area
    for seed in range(5):
        assert is_covered(frames.village_frame(seed), layout) is False
