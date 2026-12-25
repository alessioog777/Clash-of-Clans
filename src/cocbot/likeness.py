"""A quick look which of many pictures of one size may be somewhere in an area. Pure.

The troop bar asks for every card which of 21 icons it shows, and in a scaled picture which
of 24 shifted copies of the icon fits best: more than 400 template searches per read, nearly
all of them for nothing. ``rough_scores`` gives the scores of all of them in one matrix product.
They are those of ``cv2.matchTemplate`` (``TM_CCOEFF_NORMED``) up to a rounding error (0.000005
at most in 6600 searches on live cards), so a caller only leaves out what lies clearly below
its limit and lets the usual search decide about the rest: no result changes.
"""

from collections import OrderedDict
from collections.abc import Sequence

import cv2
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

# How much lower than the score of the usual search the rough one may be.
MARGIN = 0.002
# Pictures with less contrast than this (standard deviation in grey levels) are not judged:
# the rounding error of the usual search grows as the contrast falls.
_FLAT = 4.0
# So many sets of pictures are kept (one of shifted icons has 0.75 MB), and only of pictures
# with at most this many values.
_KEPT, _LARGEST = 48, 16_000

# A matrix product with more multiplications than this is shared out to all cores by numpy,
# which on a busy PC costs six times the time of the processor: it is done in parts.
_BLOCK = 200_000

_sets: OrderedDict[tuple[int, ...], tuple[tuple[np.ndarray, ...], np.ndarray]] = OrderedDict()


def _judged(image: np.ndarray) -> bool:
    return image.ndim == 3 and image.dtype == np.uint8 and image.size <= _LARGEST


def _units(images: Sequence[np.ndarray]) -> np.ndarray:
    """One row per picture: its values without the mean of each colour, of length 1; NaN for
    a picture without contrast."""
    key = tuple(id(image) for image in images)
    kept = _sets.get(key)
    # The pictures are kept too: their ids must not be given to other ones.
    if kept is None:
        rows = np.stack(images).astype(np.float64)
        rows -= rows.mean(axis=(1, 2), keepdims=True)
        rows = rows.reshape(len(images), -1)
        length = np.sqrt((rows * rows).sum(axis=1, keepdims=True))
        length[length < _FLAT * np.sqrt(rows.shape[1])] = np.nan
        kept = _sets[key] = (tuple(images), (rows / length).astype(np.float32))
        if len(_sets) > _KEPT:
            _sets.popitem(last=False)
    else:
        _sets.move_to_end(key)
    return kept[1]


def rough_scores(area: np.ndarray, images: Sequence[np.ndarray]) -> np.ndarray:
    """The best score of each of ``images`` (all of one shape, none larger than ``area``) at any
    place of ``area``; infinite where it cannot be told."""
    if not (_judged(images[0]) and area.ndim == 3 and area.dtype == np.uint8):
        return np.full(len(images), np.inf)
    height, width, colors = images[0].shape
    spread = _spread(area, height, width)
    if spread.min() < _FLAT * np.sqrt(images[0].size):
        return np.full(len(images), np.inf)
    values = area.astype(np.float32) - np.float32(area.mean(axis=(0, 1)))
    # One row per place, its values in the order of a picture.
    values = values.reshape(len(values), -1)
    windows = sliding_window_view(values, (height, width * colors))[:, ::colors]
    places = windows.reshape(-1, height * width * colors)
    units = _units(images)
    scores = np.zeros((len(units), len(places)), np.float32)
    for start in range(0, places.shape[1], max(_BLOCK // scores.size, 1)):
        part = slice(start, start + max(_BLOCK // scores.size, 1))
        scores += units[:, part] @ places[:, part].T
    best = (scores / spread.ravel()).max(axis=1)
    return np.where(np.isnan(best), np.inf, best)


def _spread(area: np.ndarray, height: int, width: int) -> np.ndarray:
    """For every place of a picture of this size in ``area``: the length of what is there
    without the mean of each colour."""
    sums, squares = (
        table[height:, width:]
        - table[:-height, width:]
        - table[height:, :-width]
        + table[:-height, :-width]
        for table in cv2.integral2(np.ascontiguousarray(area), sdepth=cv2.CV_64F)
    )
    return np.sqrt(np.maximum(squares - sums * sums / (height * width), 0).sum(axis=2))
