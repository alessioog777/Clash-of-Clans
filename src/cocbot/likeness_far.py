"""An upper limit of what a template search in a large area would find. Pure.

``likeness.rough_scores`` is for areas hardly larger than the pictures. ``Look`` is for whole
strips of a frame and for pictures of any size: the area is transformed once (a Fourier
transform), after which every picture costs about a tenth of its ``cv2.matchTemplate``.

``Look.most`` never lies below the score of the usual search (``TM_CCOEFF_NORMED``). A caller
only leaves out searches whose limit is below what it asks for: no result changes.
"""

import threading
from collections import OrderedDict
from collections.abc import Hashable

import cv2
import numpy as np

from cocbot.geometry import Region

# How much higher than the rough score the limit is: always, and at a place with a contrast of
# one grey level. The rounding errors of both searches grow as the contrast of the place falls.
_MARGIN, _DULL = 0.002, 0.02
# The usual search gives 0 where the squared contrast of all pixels together is at most this
# (OpenCV says 0.5): the black places of a 16:9 frame, for example.
_NOTHING = 0.4
# A template with less contrast than this (standard deviation in grey levels) is not judged.
_FLAT = 4.0
# Places that may have the best score belong to one thing when they are this close together.
_CLOSE = 6
# In an area of more values than this the usual search is the quicker one (it works in blocks).
_LARGE = 400_000
# So many bytes of transformed pictures are kept.
_KEPT_BYTES = 96_000_000

# Adds up the three colours of a picture (``cv2.transform``).
_ALL = np.ones((1, 3))

_lock = threading.Lock()
_spectra: OrderedDict[Hashable, tuple[np.ndarray, list[np.ndarray]]] = OrderedDict()


def usual_search(area: np.ndarray, image: np.ndarray) -> tuple[float, int, int]:
    """The best score of ``image`` in ``area`` and where; -1 where it does not fit in."""
    if image.shape[0] > area.shape[0] or image.shape[1] > area.shape[1]:
        return -1.0, 0, 0
    result = cv2.matchTemplate(area, image, cv2.TM_CCOEFF_NORMED)
    if not cv2.checkRange(result)[0]:
        result = np.nan_to_num(result, copy=False, nan=0.0, posinf=0.0, neginf=0.0)
    _, score, _, (x, y) = cv2.minMaxLoc(result)
    return float(score), int(x), int(y)


def _planes(image: np.ndarray, mean: tuple[float, ...], size: tuple[int, int]) -> list[np.ndarray]:
    """The transform of each colour of ``image`` less its ``mean``, filled up to ``size``."""
    planes = []
    for plane, middle in zip(cv2.split(image), mean, strict=True):
        large = np.zeros(size, np.float32)
        large[: plane.shape[0], : plane.shape[1]] = plane - np.float32(middle)
        planes.append(cv2.dft(large, nonzeroRows=plane.shape[0]))
    return planes


def _spectrum(image: np.ndarray, size: tuple[int, int]) -> list[np.ndarray]:
    """``_planes`` of a template, of length 1; empty for one without contrast."""
    key = (id(image), size)
    # The template is kept too: its id must not be given to another one.
    with _lock:
        kept = _spectra.get(key)
        if kept is not None:
            _spectra.move_to_end(key)
            return kept[1]
    mean, spread = cv2.meanStdDev(image)
    length = float(np.sqrt((spread**2).sum() * image.shape[0] * image.shape[1]))
    planes: list[np.ndarray] = []
    if length >= _FLAT * np.sqrt(image.size):
        planes = [plane / length for plane in _planes(image, tuple(mean.ravel()), size)]
    with _lock:
        _spectra[key] = (image, planes)
        total = sum(plane.nbytes for _, kept_planes in _spectra.values() for plane in kept_planes)
        while total > _KEPT_BYTES and len(_spectra) > 1:
            total -= sum(plane.nbytes for plane in _spectra.popitem(last=False)[1][1])
    return planes


class Look:
    """One area in which several pictures are looked for."""

    def __init__(self, area: np.ndarray) -> None:
        self._area = np.ascontiguousarray(area)
        self._size = (
            cv2.getOptimalDFTSize(area.shape[0]),
            cv2.getOptimalDFTSize(area.shape[1]),
        )
        self._planes: list[np.ndarray] = []
        self._tables: tuple[np.ndarray, np.ndarray] | None = None

    def most(self, image: np.ndarray) -> float:
        """No place of the area has a better score for ``image`` than this; infinite where that
        cannot be told, -1 where it does not fit in."""
        return self.peak(image)[0]

    def peak(self, image: np.ndarray) -> tuple[float, Region | None]:
        """``most``, and a small region of places one of which the usual search finds the best
        score at; None when it may be anywhere."""
        area, (height, width) = self._area, image.shape[:2]
        if height > area.shape[0] or width > area.shape[1]:
            return -1.0, None
        if not (area.ndim == image.ndim == 3 and area.dtype == image.dtype == np.uint8):
            return float("inf"), None
        if area.size > _LARGE:
            score, x, y = usual_search(area, image)
            return score, Region(x, y, 1, 1)
        template = _spectrum(image, self._size)
        if not template:
            return float("inf"), None
        if not self._planes:
            mean = tuple(cv2.mean(area)[:3])
            self._planes = _planes(area, mean, self._size)
            sums, squares = cv2.integral2(area, sdepth=cv2.CV_64F)
            self._tables = sums, cv2.transform(squares, _ALL)
        product = cv2.mulSpectrums(self._planes[0], template[0], 0, conjB=True)
        for one, other in zip(self._planes[1:], template[1:], strict=True):
            product += cv2.mulSpectrums(one, other, 0, conjB=True)
        found = cv2.dft(product, flags=cv2.DFT_INVERSE | cv2.DFT_REAL_OUTPUT | cv2.DFT_SCALE)
        found = found[: area.shape[0] - height + 1, : area.shape[1] - width + 1]
        contrast = self._contrast(height, width)
        lit = contrast > _NOTHING
        spread = np.sqrt(np.where(lit, contrast, 1.0))
        above = _DULL * np.sqrt(image.size) / spread + _MARGIN
        limit = np.where(lit, found / spread + above, 0.0)
        _, most, _, (x, y) = cv2.minMaxLoc(limit)
        # The usual search finds at least ``most`` less twice its margin there.
        rows, columns = np.nonzero(limit >= most - 2 * above[y, x])
        left, top = int(columns.min()), int(rows.min())
        box = Region(left, top, int(columns.max()) - left + 1, int(rows.max()) - top + 1)
        return most, box if max(box.w, box.h) <= _CLOSE else None

    def least_difference(self, image: np.ndarray) -> float:
        """No place of the area has a smaller mean difference to ``image`` than this: that of
        two pictures is never less than that of their mean colours."""
        height, width = image.shape[:2]
        if height > self._area.shape[0] or width > self._area.shape[1]:
            return 0.0
        sums = cv2.integral(self._area, sdepth=cv2.CV_32S)
        inside = sums[height:, width:] - sums[:-height, width:]
        inside -= sums[height:, :-width]
        inside += sums[:-height, :-width]
        apart = np.abs(inside - np.rint(image.sum(axis=(0, 1))).astype(np.int32))
        return float(cv2.transform(apart.astype(np.float32), _ALL).min()) / image.size

    def _contrast(self, height: int, width: int) -> np.ndarray:
        """For every place of a picture of this size: the sum of the squares of what is there
        without the mean of each colour."""
        assert self._tables is not None
        sums, squares = self._tables
        inside = sums[height:, width:] - sums[:-height, width:]
        inside -= sums[height:, :-width]
        inside += sums[:-height, :-width]
        contrast = squares[height:, width:] - squares[:-height, width:]
        contrast -= squares[height:, :-width]
        contrast += squares[:-height, :-width]
        inside *= inside
        contrast -= cv2.transform(inside, _ALL) / (height * width)
        return contrast
