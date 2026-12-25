"""Memos for the two template matchers, to keep the test suite fast.

The simulation tests (supervisor, scout, attack, collect) look at the same few synthetic
frames hundreds of times; template matching was most of the suite's run time. Both
memoised functions are pure, so a result is looked up by exactly what it depends on:

- ``cocbot.vision.match_in_region``: the pixels inside the region, the region, the frame
  shape, the template pixels and whether scaled pictures are read (``cocbot.scaled``). A
  frame that differs in one pixel of the region is a
  different key and is matched for real.
- ``cocbot.collect._peaks``: the pixels of the search area, the bubble template and its
  mask, and the score threshold. A fresh list is returned on every call.

Errors are never cached: a call that raises is not stored, and the next identical call
raises again.
"""

import hashlib
from collections import OrderedDict
from collections.abc import Callable, Hashable

import numpy as np

from cocbot import scaled
from cocbot.geometry import Frame, Region
from cocbot.vision import MatchResult, Template

MAX_ENTRIES = 50_000


def _digest(pixels: np.ndarray) -> tuple:
    data = np.ascontiguousarray(pixels)
    return data.shape, data.dtype.str, hashlib.sha256(data.data).digest()


def _is_pixels(value: object) -> bool:
    return isinstance(value, np.ndarray) and value.dtype == np.uint8 and value.ndim == 3


class _Memo:
    def __init__(self, real: Callable) -> None:
        self._real = real
        self._results: OrderedDict[Hashable, object] = OrderedDict()
        self.hits = 0
        self.misses = 0

    def _lookup(self, key: Hashable | None, *args):
        if key is None:
            return self._real(*args)
        if key in self._results:
            self.hits += 1
            self._results.move_to_end(key)
            return self._results[key]
        self.misses += 1
        result = self._real(*args)
        self._results[key] = result
        if len(self._results) > MAX_ENTRIES:
            self._results.popitem(last=False)
        return result


class MatchCache(_Memo):
    """Memo of ``match_in_region(frame, template, region)``."""

    def __call__(self, frame: Frame, template: Template, region: Region) -> MatchResult:
        key = None
        if _is_pixels(frame) and _is_pixels(template.image) and isinstance(region, Region):
            crop = frame[region.y : region.y + region.h, region.x : region.x + region.w]
            key = (
                scaled.active(),
                frame.shape,
                (region.x, region.y, region.w, region.h),
                _digest(crop),
                _digest(template.image),
            )
        return self._lookup(key, frame, template, region)


class PeaksCache(_Memo):
    """Memo of ``collect._peaks(roi, image, mask, min_score)``; returns a fresh list each
    time."""

    def __call__(
        self, roi: Frame, image: Frame, mask: Frame, min_score: float
    ) -> list[tuple[int, int, float]]:
        key = None
        if _is_pixels(roi) and _is_pixels(image) and isinstance(mask, np.ndarray):
            key = (_digest(roi), _digest(image), _digest(mask), float(min_score))
        return list(self._lookup(key, roi, image, mask, min_score))
