"""Reading the available loot of an enemy village. Pure: no I/O.

The three rows (gold, elixir, dark elixir) sit below the enemy's name in the upper left
corner: a resource icon and a left-aligned number in the font of the village counters,
written straight over the map. A value the reader is not sure of is ``None``.

During a loot boost event ("Verfügbare Beute x2", English "Loot Available 2x:") the
digits are yellow and a cake icon with "2-fach" / "2x" / "3x" follows each number; the cake of
December 2026 is another one, so there is a picture of each. A row whose
search band shows that icon is read with the boost tint, from the left edge up to the icon
only: the "2x" behind it has the size and baseline of a digit and would make the whole row
unreadable. ``Loot.boosted`` tells whether a marker was seen; it never changes a value.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace

import numpy as np

from cocbot.counters import digit_shape_between, read_left_number
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Region, Size
from cocbot.vision import Template, match_in_region

LOOT_NAMES = ("gold", "elixir", "dark_elixir")


@dataclass(frozen=True)
class LootRow:
    """Where one loot value is: its digit strip and a probe on its resource icon."""

    name: str
    region: Region
    icon_probe: Region
    icon_color: tuple[int, int, int]  # BGR
    tint: tuple[int, int, int]  # BGR colour of the digits


@dataclass(frozen=True)
class LootBoost:
    """The marker of a loot boost event right of each number, and the digits' colour then."""

    templates: tuple[Template, ...]  # one per look of the marker
    min_score: float
    tint: tuple[int, int, int]  # BGR colour of the digits during the event


@dataclass(frozen=True)
class LootLayout:
    rows: tuple[LootRow, ...]
    digits: Mapping[str, np.ndarray]
    min_score: float
    min_margin: float
    icon_tolerance: int
    max_left_slack: int
    boost: LootBoost | None = None


# The boost marker is searched in the row's strip widened by this much to the right and
# by BOOST_BAND_Y above and below it (the icon is a little taller than the digits).
BOOST_BAND_RIGHT = 56
BOOST_BAND_Y = 4
# A number shorter than this (in pixels) in front of the marker is no number.
_MIN_BOOST_WIDTH = 8


def boost_band(row: LootRow) -> Region:
    """Where the boost marker of ``row`` is searched."""
    region = row.region
    return Region(
        region.x, region.y - BOOST_BAND_Y, region.w + BOOST_BAND_RIGHT, region.h + 2 * BOOST_BAND_Y
    )


def _boost_strip(frame: Frame, row: LootRow, boost: LootBoost) -> Frame | None:
    """The part of the row's strip left of the boost marker; None without a marker.

    The cut takes away what the reader would see right of the number, so the cut itself
    must be proven harmless: a marker found over a digit (a false match inside the
    number) would cut it short. Then the row is unreadable (an empty strip).
    """
    band = boost_band(row)
    found = [(match_in_region(frame, marker, band), marker) for marker in boost.templates]
    match, marker = max(found, key=lambda pair: pair[0].score)
    if match.score < boost.min_score:
        return None
    strip = row.region.crop(frame)
    width = min(match.location.x - row.region.x, row.region.w)
    marker_width = marker.image.shape[1]
    if width < _MIN_BOOST_WIDTH or digit_shape_between(
        strip, boost.tint, width, width + marker_width
    ):
        return np.zeros((row.region.h, _MIN_BOOST_WIDTH, 3), np.uint8)
    return strip[:, :width]


@dataclass(frozen=True)
class Loot:
    """The loot an enemy village offers; None = not readable."""

    gold: int | None = None
    elixir: int | None = None
    dark_elixir: int | None = None
    # A loot boost marker was seen on a row with its resource icon. Information only: it
    # is not compared and the values above are the shown ones, not multiplied.
    boosted: bool = field(default=False, compare=False)

    @property
    def complete(self) -> bool:
        return all(getattr(self, name) is not None for name in LOOT_NAMES)


def _icon_matches(frame: Frame, row: LootRow, tolerance: int) -> bool:
    median = np.median(row.icon_probe.crop(frame).reshape(-1, 3), axis=0)
    return all(abs(float(median[c]) - row.icon_color[c]) <= tolerance for c in range(3))


def read_loot(frame: Frame, layout: LootLayout) -> Loot:
    """One read of the loot rows of ``frame``. On a frame that is no enemy village the
    resource icons are missing and every value is None.
    """
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.ndim != 3
        or frame.shape[2] != 3
    ):
        raise VisionError("frame must be a uint8 BGR image of shape (height, width, 3)")
    size = Size(frame.shape[1], frame.shape[0])
    values: dict[str, int | None] = {}
    boosted = False
    for row in layout.rows:
        try:
            row.region.require_inside(size)
            row.icon_probe.require_inside(size)
            if layout.boost is not None:
                boost_band(row).require_inside(size)
        except ValueError as exc:
            raise VisionError(f"loot row {row.name!r}: {exc}") from exc
        if not _icon_matches(frame, row, layout.icon_tolerance):
            values[row.name] = None
            continue
        strip = None if layout.boost is None else _boost_strip(frame, row, layout.boost)
        tint = row.tint
        if strip is None:
            strip = row.region.crop(frame)
        else:
            tint = layout.boost.tint
            boosted = True
        values[row.name] = read_left_number(
            strip,
            layout.digits,
            tint=tint,
            max_left_slack=layout.max_left_slack,
            min_score=layout.min_score,
            min_margin=layout.min_margin,
        )
    return Loot(**values, boosted=boosted)


def confirm(previous: Loot | None, current: Loot, confirmed: Loot) -> Loot:
    """``confirmed`` plus every value that ``previous`` and ``current`` both read; boosted
    once any read saw the boost marker."""
    boosted = confirmed.boosted or current.boosted
    if previous is None:
        return replace(confirmed, boosted=boosted)
    values = {}
    for name in LOOT_NAMES:
        value = getattr(current, name)
        agreed = value is not None and getattr(previous, name) == value
        values[name] = value if agreed else getattr(confirmed, name)
    return Loot(**values, boosted=boosted)


def format_loot(loot: Loot) -> str:
    """``gold=... elixir=... dark_elixir=...`` with ``unknown`` for an unread value, and
    `` loot_event=yes`` behind it while the loot boost marker is seen."""
    text = " ".join(
        f"{name}={'unknown' if getattr(loot, name) is None else getattr(loot, name)}"
        for name in LOOT_NAMES
    )
    return text + " loot_event=yes" if loot.boosted else text


def differs(read: Loot, known: Loot) -> bool:
    """Whether a value that was read is not the known one: this is another village."""
    pairs = ((getattr(read, name), getattr(known, name)) for name in LOOT_NAMES)
    return any(a is not None and b is not None and a != b for a, b in pairs)


def value_text(value: int | None) -> object:
    return "unknown" if value is None else value
