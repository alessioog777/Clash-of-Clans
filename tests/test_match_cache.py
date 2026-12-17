"""The test-suite memos of the template matchers return exactly what the real ones do."""

import numpy as np
import pytest
from fakes import make_frame, textured_patch
from match_cache import MatchCache, PeaksCache

from cocbot import collect, vision
from cocbot.errors import VisionError
from cocbot.geometry import Region, Size
from cocbot.vision import match_in_region, template_from_array

REAL_PEAKS = collect._peaks  # bound at import, before the session fixture patches it
SIZE = Size(320, 200)
REGION = Region(40, 30, 120, 90)


def counting(real):
    calls = []

    def wrapped(*args):
        calls.append(args)
        return real(*args)

    return wrapped, calls


def test_the_suite_runs_with_the_memos_and_this_module_with_the_real_function(
    cached_template_matching,
):
    match, peaks = cached_template_matching
    assert vision.match_in_region is match
    assert collect._peaks is peaks
    assert match_in_region is not match
    assert REAL_PEAKS is not peaks


def test_a_repeated_call_is_answered_from_the_memo_with_the_same_result():
    real, calls = counting(match_in_region)
    cache = MatchCache(real)
    frame = make_frame(SIZE, seed=1)
    template = template_from_array("t", frame[50:80, 60:100].copy())
    first = cache(frame, template, REGION)
    again = cache(frame.copy(), template_from_array("other", template.image.copy()), REGION)
    assert first == again == match_in_region(frame, template, REGION)
    assert first.score > 0.99
    assert len(calls) == 1
    assert (cache.hits, cache.misses) == (1, 1)


@pytest.mark.parametrize("change", ["pixel_in_region", "template", "region"])
def test_any_change_of_the_inputs_is_matched_for_real(change):
    real, calls = counting(match_in_region)
    cache = MatchCache(real)
    frame = make_frame(SIZE, seed=2)
    template = template_from_array("t", textured_patch(30, 20, seed=3))
    cache(frame, template, REGION)
    region = REGION
    if change == "pixel_in_region":
        frame = frame.copy()
        frame[REGION.y + REGION.h - 1, REGION.x] ^= 1
    elif change == "template":
        image = template.image.copy()
        image[0, 0] ^= 1
        template = template_from_array("t", image)
    else:
        region = Region(REGION.x + 1, REGION.y, REGION.w, REGION.h)
    assert cache(frame, template, region) == match_in_region(frame, template, region)
    assert len(calls) == 2


def test_a_pixel_outside_the_region_does_not_matter():
    real, calls = counting(match_in_region)
    cache = MatchCache(real)
    frame = make_frame(SIZE, seed=4)
    template = template_from_array("t", textured_patch(30, 20, seed=5))
    first = cache(frame, template, REGION)
    outside = frame.copy()
    outside[0, 0] ^= 1
    assert cache(outside, template, REGION) == first
    assert len(calls) == 1


def test_errors_are_raised_every_time_and_never_cached():
    real, calls = counting(match_in_region)
    cache = MatchCache(real)
    frame = make_frame(SIZE, seed=6)
    template = template_from_array("t", textured_patch(30, 20, seed=7))
    outside = Region(300, 190, 40, 40)
    for _ in range(2):
        with pytest.raises(VisionError):
            cache(frame, template, outside)
    assert len(calls) == 2
    flat = np.zeros((10, 10), np.uint8)
    with pytest.raises(VisionError):
        cache(flat, template, REGION)
    assert len(calls) == 3


def bubble_kind(seed: int) -> collect.BubbleKind:
    image = textured_patch(24, 20, seed=seed)
    mask = np.zeros_like(image)
    mask[2:18, 2:22] = 255
    return collect.BubbleKind("gold", image, mask, (0, 0, 0), (255, 255, 255))


def test_peaks_are_memoised_by_area_template_mask_and_threshold():
    real, calls = counting(REAL_PEAKS)
    cache = PeaksCache(real)
    kind = bubble_kind(8)
    roi = make_frame(Size(160, 120), seed=9)
    roi[40:60, 50:74] = kind.image
    first = cache(roi, kind.image, kind.mask, 0.8)
    assert first == REAL_PEAKS(roi, kind.image, kind.mask, 0.8)
    assert first[0][:2] == (50, 40)
    first.append((0, 0, 0.0))  # a caller that changes its list does not change the memo
    again = bubble_kind(8)
    assert cache(roi.copy(), again.image, again.mask, 0.8) == REAL_PEAKS(
        roi, kind.image, kind.mask, 0.8
    )
    assert len(calls) == 1
    changed_roi = roi.copy()
    changed_roi[0, 0] ^= 1
    other = bubble_kind(10)
    for args in (
        (changed_roi, kind.image, kind.mask, 0.8),
        (roi, other.image, other.mask, 0.8),
        (roi, kind.image, kind.mask // 2, 0.8),
    ):
        assert cache(*args) == REAL_PEAKS(*args)
    assert cache(roi, kind.image, kind.mask, 0.5) == REAL_PEAKS(roi, kind.image, kind.mask, 0.5)
    assert len(calls) == 5
