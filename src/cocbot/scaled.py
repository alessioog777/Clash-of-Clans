"""Reading a game picture that was scaled to the reference size (``window_fit``).

Measured on 25.12. on a game started at 1680x1050, its window at six sizes: the icons are
where they always are and as large, but the game rounds the size of every font to a whole
one, so each text is up to 5 % wider or narrower than in the templates (the title of the
builder menu 0.973, "End Battle" 1.025, "Suggested upgrades" 1.045). The factor belongs to
the text and the start of the game, not to the size of the window. Every edge lies up to
half a pixel beside its place in the template, and is a little softer.

While ``active()``, a template of a text is therefore stretched to what the picture shows
(``fitted``), the pixel differences may be a little larger (``difference``) and a number is read
from several slightly shifted copies that must agree (``agreed``). With pictures of exactly
the reference size nothing here does anything.
"""

import functools
import math
from collections import Counter, OrderedDict
from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager

import cv2
import numpy as np

from cocbot import likeness_far
from cocbot.errors import ShapeNotReadyError
from cocbot.geometry import Region, Size
from cocbot.likeness import MARGIN, rough_scores
from cocbot.likeness_far import usual_search as _best

# The factors a text is tried at, first at half the size.
_FACTORS = tuple(round(0.94 + 0.02 * n, 2) for n in range(8))
_LONGER = 0.06
# Then, around the best so far: other factors, and copies a part of a pixel further.
_HALF = ((0.0, 0.5, 0.0), (0.0, 0.0, 0.5), (0.0, 0.5, 0.5))
_ONE = ((-0.01, 0.0, 0.0), (0.01, 0.0, 0.0))
_STEPS = (
    _ONE,
    _HALF,
    _ONE,
    _HALF,
    ((-0.005, 0.0, 0.0), (0.005, 0.0, 0.0)),
    ((0.0, 0.25, 0.0), (0.0, -0.25, 0.0), (0.0, 0.0, 0.25), (0.0, 0.0, -0.25)),
)
_NEAR = 6
# A template this many times wider than high is a text (or a button with one).
_TEXT_SHAPE = 1.9
# A template that fits like this needs no other factor.
_GOOD = 0.97
# Below this in the first pass, at half the size, the text is not there at any factor.
_HOPELESS = 0.45
# How much larger the mean difference to a template is (up to 1.25 on the pictures).
_LIMIT = 1.3
# Soft edges leave a small icon hardly any room for a slightly darker picture (0.97 and more is
# what ``AutoGain`` leaves alone). A picture as bright as the template in each colour is neither
# dimmed nor grey, however soft: its difference may be larger by this once more. Of exact
# pictures the anchors accept brightness down to about 0.9.
_AS_BRIGHT, _RESERVE = (0.92, 1.08), 1.25
# The mean colour of an icon moved by a part of a pixel is less than this from its own.
_COPIES_APART = 3.0
_KEPT = 4000
# A text that fits like this in the size it had before is not looked for in others.
_SAME = 0.93

# The copies a number is read from: how much larger, and further to the right and down. The
# digits are up to half a pixel beside the place they have at the reference size and a little
# softer. On the pictures of 25.12. none of 4000 reads of such copies was wrong, but no copy
# alone reads every number.
_COPIES = (
    (1.0, 0.0, 0.0),
    (1.03, 0.0, 0.0),
    (1.08, 0.0, 0.0),
    (1.06, 0.4, 0.0),
    (0.97, 0.0, 0.0),
    (1.05, 0.0, 0.4),
    (0.95, 0.0, 0.0),
    (1.02, -0.4, 0.0),
)
# An icon that fits like this is looked for between the pixels too.
_ALMOST = 0.7
_PARTS = tuple(
    (dx, dy)
    for dx in (-0.5, -0.25, 0.0, 0.25, 0.5)
    for dy in (-0.5, -0.25, 0.0, 0.25, 0.5)
    if dx or dy
)
# So many copies must say the same, and none before them anything else.
_AGREE, _ENOUGH = 2, 3
# The badge of a row, six pixels high: a "9" 0.4 px beside its place was read as a "3" twice.
# There the picture itself must be read too, and only shifted copies are looked at.
_SHIFTED = ((1.0, 0.0, 0.0), (1.0, 0.0, 0.4), (1.0, 0.0, -0.4), (1.0, 0.4, 0.0), (1.0, -0.4, 0.0))

_active = False
_wide = False
_stretched: OrderedDict[Hashable, tuple[np.ndarray, np.ndarray]] = OrderedDict()
_known: dict[int, tuple[np.ndarray, tuple[float, float, float]]] = {}


def active() -> bool:
    """Whether the pictures that are read now were scaled."""
    return _active


def set_active(value: bool) -> None:
    global _active
    _active = value


def wide() -> bool:
    """Whether the pictures come from a 16:9 screen (``wide_view``): there the lowest zoom of
    a map shows it up to 1.11 times larger."""
    return _wide


def require_usual(what: str) -> None:
    """For a part of the bot that no picture of a 16:9 screen has proved yet: raises there."""
    if _wide:
        raise ShapeNotReadyError(what)


def set_wide(value: bool) -> None:
    global _wide
    _wide = value


@contextmanager
def reading_wide() -> Iterator[None]:
    before = _wide
    set_wide(True)
    try:
        with reading_scaled():
            yield
    finally:
        set_wide(before)


@contextmanager
def reading_scaled(value: bool = True) -> Iterator[None]:
    before = _active
    set_active(value)
    try:
        yield
    finally:
        set_active(before)


def difference(patch: np.ndarray, image: np.ndarray, lit: bool = False) -> float:
    """The mean absolute difference of two pictures, to be compared with a limit that was
    measured on pictures of the reference size: soft edges make it larger, dimming (60 and
    more) and other colours still stay far above every limit. ``lit``: with a reserve where
    ``patch`` is as bright as ``image`` in every colour."""
    found = allowed(float(cv2.absdiff(patch, image).mean()))
    if not _active or not lit:
        return found
    seen, wanted = patch.mean(axis=(0, 1)), image.mean(axis=(0, 1))
    low, high = _AS_BRIGHT
    alike = np.all((seen >= low * wanted) & (seen <= high * wanted))
    return found / _RESERVE if alike else found


def allowed(found: float) -> float:
    """The mean difference ``found`` as it would be in a picture of the reference size."""
    return found / _LIMIT if _active else found


def agreed[**P, T](read: Callable[P, T | None]) -> Callable[P, T | None]:
    """``read`` (its first argument is the picture of a number), in a scaled picture asked
    about the copies of ``_COPIES``: the answer that at least ``_AGREE`` of them give and none
    contradicts, else None."""
    return _asked(read, _COPIES, itself=False)


def steady[**P, T](read: Callable[P, T | None]) -> Callable[P, T | None]:
    """As ``agreed`` for a tiny number: ``strip`` itself must give the answer as well."""
    return _asked(read, _SHIFTED, itself=True)


def _asked[**P, T](
    read: Callable[P, T | None], copies: tuple[tuple[float, float, float], ...], *, itself: bool
) -> Callable[P, T | None]:
    @functools.wraps(read)
    def ask(*args: P.args, **kwargs: P.kwargs) -> T | None:
        if not _active or not isinstance(args[0], np.ndarray):
            return read(*args, **kwargs)
        seen: Counter[T] = Counter()
        for left, how in zip(range(len(copies), 0, -1), copies, strict=True):
            if seen.total() + left < _AGREE:
                return None
            copy = args[0] if how == copies[0] else _moved(args[0], *how)
            value = read(copy, *args[1:], **kwargs)  # type: ignore[arg-type]
            if value is not None:
                seen[value] += 1
            elif itself and how == copies[0]:
                return None
            if len(seen) > 1:
                return None
            if seen.total() >= _ENOUGH:
                break
        return next(iter(seen)) if seen.total() >= _AGREE else None

    return ask


def _moved(strip: np.ndarray, factor: float, dx: float, dy: float) -> np.ndarray:
    """``strip`` drawn ``factor`` times as large (nothing of it is cut off) and its content
    ``dx`` and ``dy`` pixels further."""
    size = (round(strip.shape[1] * factor), round(strip.shape[0] * factor))
    shift = (factor - 1) / 2
    return cv2.warpAffine(
        strip,
        np.float32([[factor, 0, shift + dx], [0, factor, shift + dy]]),
        size,
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def slack(length: int) -> int:
    """How much longer or shorter a text of ``length`` pixels may be in a scaled picture."""
    return math.ceil(length * _LONGER) if _active else 0


def is_text(image: np.ndarray) -> bool:
    return image.shape[1] >= _TEXT_SHAPE * image.shape[0]


def worth_a_search(score: float) -> float:
    """The least score of a template at its own size and place from which on ``match`` may
    give it ``score``: an icon with less than ``_ALMOST`` is not looked for between the pixels."""
    return min(score, _ALMOST) if _active else score


def _stretch(image: np.ndarray, factor: float, dx: float = 0.0, dy: float = 0.0) -> np.ndarray:
    """``image`` drawn ``factor`` times as large, ``dx`` and ``dy`` pixels further."""
    return _kept(image, (factor, dx, dy), lambda: _drawn(image, factor, dx, dy))


def kept(image: np.ndarray, how: str, draw: Callable[[], np.ndarray]) -> np.ndarray:
    """The copy of the template ``image`` that ``draw`` makes, made once: the copies made of
    that one in turn are only found again (by its id) when it is the same picture each time."""
    return _kept(image, (how,), draw)


def _kept(image: np.ndarray, how: tuple[object, ...], draw: Callable[[], np.ndarray]) -> np.ndarray:
    key = (id(image), *how)
    kept = _stretched.get(key)
    if kept is None or kept[0] is not image:
        # The image itself is kept too: its id must not be given to another one.
        kept = _stretched[key] = (image, draw())
        if len(_stretched) > _KEPT:
            _stretched.popitem(last=False)
    return kept[1]


def _drawn(image: np.ndarray, factor: float, dx: float, dy: float) -> np.ndarray:
    height, width = image.shape[:2]
    # An even number of pixels more or fewer: the middle stays where it is in a pixel. What
    # is left over is cut off, never filled up.
    size = tuple(n + 2 * math.floor(n * (factor - 1) / 2) for n in (width, height))
    x = (size[0] - 1) / 2 - factor * (width - 1) / 2 + dx
    y = (size[1] - 1) / 2 - factor * (height - 1) / 2 + dy
    return cv2.warpAffine(
        image,
        np.float32([[factor, 0, x], [0, factor, y]]),
        size,
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def room(region: Region, image: np.ndarray, size: Size) -> Region:
    """``region``, large enough for the text ``image`` in every size it may have."""
    if not _active or not is_text(image):
        return region
    height, width = image.shape[:2]
    dx = max(math.ceil((width * _FACTORS[-1] + 4 - region.w) / 2), 0)
    dy = max(math.ceil((height * _FACTORS[-1] + 4 - region.h) / 2), 0)
    x, y = max(region.x - dx, 0), max(region.y - dy, 0)
    right = min(region.x + region.w + dx, size.width)
    bottom = min(region.y + region.h + dy, size.height)
    return Region(x, y, right - x, bottom - y)


class Look:
    """How well templates may fit into one area at most (``match``): never less than they do,
    infinite where only the search itself can tell."""

    def __init__(self, area: np.ndarray) -> None:
        self._area = area
        self._full = likeness_far.Look(area)
        self._half: likeness_far.Look | None = None

    def differs(self, image: np.ndarray, limit: float | None) -> bool:
        """Whether ``difference`` (``lit``) of the icon ``image`` is above ``limit`` wherever it
        may be found: nothing here has its colours. False for a text."""
        if limit is None or not _active or is_text(image):
            return False
        found = _LIMIT * _RESERVE * limit + _COPIES_APART
        return self._full.least_difference(image) > found

    def most(self, image: np.ndarray) -> float:
        most, places = self._full.peak(image)
        if not _active or not math.isfinite(most):
            return most
        if not is_text(image):
            if most < _ALMOST:
                return most
            if places is None:
                return math.inf
            shifted = rough_scores(_around(self._area, image, places), _parts_of(image))
            return max(most, float(shifted.max()) + MARGIN)
        known = _known.get(id(image))
        if (
            known is not None
            and known[0] is image
            and self._full.most(_stretch(image, *known[1])) >= _SAME
        ):
            return math.inf
        if self._half is None:
            self._half = likeness_far.Look(_halved(self._area))
        for factor in _FACTORS:
            if self._half.most(_half_drawn(image, factor)) >= _HOPELESS:
                return math.inf
        return most


# The score of a template and where it is.
_Hit = tuple[float, int, int]


def _half_drawn(image: np.ndarray, factor: float) -> np.ndarray:
    return _kept(image, (factor,), lambda: _halved(_drawn(image, factor, 0, 0)))


def _best_factor(area: np.ndarray, image: np.ndarray) -> tuple[_Hit, float] | None:
    """The best of ``_FACTORS`` for the text ``image`` at half the size, and where it is; None
    when the text is not there. Only what may be the best is searched for exactly."""
    half = _halved(area)
    look = likeness_far.Look(half)
    limits = [(look.most(_half_drawn(image, factor)), factor) for factor in _FACTORS]
    top: tuple[_Hit, float] | None = None
    for limit, factor in sorted(limits, reverse=True):
        if limit < (_HOPELESS if top is None else top[0][0]):
            break
        now = (_best(half, _half_drawn(image, factor)), factor)
        top = now if top is None else max(top, now)
    return None if top is None or top[0][0] < _HOPELESS else top


def fitted(area: np.ndarray, image: np.ndarray, *, text: bool | None = None) -> np.ndarray:
    """The template ``image`` as large as its text is drawn in ``area``.

    ``image`` itself while the pictures are not scaled, when it shows no text (``text``
    says so where the shape does not) and when no other size of it fits better."""
    return _fit(area, image, text)[0] if _active else image


def _fit(
    area: np.ndarray, image: np.ndarray, text: bool | None = None
) -> tuple[np.ndarray, _Hit | None]:
    """``fitted`` in a scaled picture, and its best place in ``area`` where that is known."""
    area = np.ascontiguousarray(area)
    best, x, y = hit = _best(area, image)
    if best >= _GOOD:
        return image, hit
    if not (is_text(image) if text is None else text):
        found = image if best < _ALMOST else _shifted(area, image, best, x, y)
        return found, hit if found is image else None
    known = _known.get(id(image))
    if known is not None and known[0] is image:
        # The size this text had the last time, for as long as the game runs.
        drawn = _stretch(image, *known[1])
        again = _best(area, drawn)
        if again[0] >= max(_SAME, best):
            return drawn, again
    first = _best_factor(area, image)
    if first is None:
        return image, hit
    (_, x, y), factor = first
    height, width = image.shape[:2]
    left, upper = max(2 * x - _NEAR, 0), max(2 * y - _NEAR, 0)
    area = area[
        upper : 2 * y + round(height * factor) + _NEAR, left : 2 * x + round(width * factor) + _NEAR
    ]
    at = (factor, 0.0, 0.0)
    drawn = _stretch(image, *at)
    found, score = drawn, _best(area, drawn)[0]
    seen, look = {at}, likeness_far.Look(area)
    for steps in _STEPS:
        start = at
        for step in steps:
            how = tuple(round(a + b, 4) for a, b in zip(start, step, strict=True))
            if how in seen:
                continue
            seen.add(how)
            drawn = _stretch(image, *how)
            if look.most(drawn) <= score:
                continue
            now = _best(area, drawn)[0]
            if now > score:
                score, found, at = now, drawn, how
    if score <= best:
        return image, hit
    if score >= _SAME:
        _known[id(image)] = (image, at)
    return found, None


def match(area: np.ndarray, image: np.ndarray) -> tuple[float, int, int, np.ndarray | None]:
    """(score, x, y, what matched) of the best place of the template ``image`` in ``area``.
    ``x`` and ``y`` are where a template of the usual size starts around the same middle; the
    last value is None when it is ``image`` itself that matched."""
    found, hit = _fit(area, image) if _active else (image, None)
    score, x, y = _best(area, found) if hit is None else hit
    if found is image:
        return score, x, y, None
    dx, dy = offset(found, image)
    return score, x + dx, y + dy, found


def offset(found: np.ndarray, image: np.ndarray) -> tuple[int, int]:
    """How far ``image`` starts right of and below ``found``, its other size."""
    return (found.shape[1] - image.shape[1]) // 2, (found.shape[0] - image.shape[0]) // 2


def right(found: np.ndarray | None, image: np.ndarray) -> int:
    """How far behind the ``x`` of ``match`` its ``found`` ends."""
    return image.shape[1] + (0 if found is None else offset(found, image)[0])


def _around(area: np.ndarray, image: np.ndarray, at: Region) -> np.ndarray:
    """What ``image`` covers when it starts in ``at``, and two pixels more on each side."""
    height, width = image.shape[:2]
    return area[
        max(at.y - 2, 0) : at.y + at.h + height + 1, max(at.x - 2, 0) : at.x + at.w + width + 1
    ]


def _parts_of(image: np.ndarray) -> list[np.ndarray]:
    return [_stretch(image, 1.0, dx, dy) for dx, dy in _PARTS]


def _shifted(area: np.ndarray, image: np.ndarray, best: float, x: int, y: int) -> np.ndarray:
    """``image``, an icon found at ``x``, ``y``, or it a part of a pixel further if that fits
    better: icons are as large as ever, but none of their edges is where it was."""
    near = _around(area, image, Region(x, y, 1, 1))
    found = image
    copies = _parts_of(image)
    rough = rough_scores(near, copies)
    # Only what may be the best is compared exactly.
    least = max(best, float(rough.max(initial=-1.0, where=np.isfinite(rough)))) - MARGIN
    for drawn in (copies[index] for index in np.flatnonzero(rough >= least)):
        score = _best(near, drawn)[0]
        if score > best:
            best, found = score, drawn
    return found


def _halved(area: np.ndarray) -> np.ndarray:
    size = (max(area.shape[1] // 2, 1), max(area.shape[0] // 2, 1))
    return cv2.resize(area, size, interpolation=cv2.INTER_AREA)
