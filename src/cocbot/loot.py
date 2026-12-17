"""Reading the available loot of an enemy village. Pure: no I/O.

The three rows (gold, elixir, dark elixir) sit below the enemy's name in the upper left
corner: a resource icon and a left-aligned number in the font of the village counters,
written straight over the map. A value the reader is not sure of is ``None``.
"""

from collections.abc import Mapping
from dataclasses import dataclass, fields

import numpy as np

from cocbot.counters import read_left_number
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Region, Size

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
class LootLayout:
    rows: tuple[LootRow, ...]
    digits: Mapping[str, np.ndarray]
    min_score: float
    min_margin: float
    icon_tolerance: int
    max_left_slack: int


@dataclass(frozen=True)
class Loot:
    """The loot an enemy village offers; None = not readable."""

    gold: int | None = None
    elixir: int | None = None
    dark_elixir: int | None = None

    @property
    def complete(self) -> bool:
        return all(getattr(self, field.name) is not None for field in fields(self))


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
    for row in layout.rows:
        try:
            row.region.require_inside(size)
            row.icon_probe.require_inside(size)
        except ValueError as exc:
            raise VisionError(f"loot row {row.name!r}: {exc}") from exc
        if not _icon_matches(frame, row, layout.icon_tolerance):
            values[row.name] = None
            continue
        values[row.name] = read_left_number(
            row.region.crop(frame),
            layout.digits,
            tint=row.tint,
            max_left_slack=layout.max_left_slack,
            min_score=layout.min_score,
            min_margin=layout.min_margin,
        )
    return Loot(**values)


def confirm(previous: Loot | None, current: Loot, confirmed: Loot) -> Loot:
    """``confirmed`` plus every value that ``previous`` and ``current`` both read."""
    if previous is None:
        return confirmed
    values = {}
    for name in LOOT_NAMES:
        value = getattr(current, name)
        agreed = value is not None and getattr(previous, name) == value
        values[name] = value if agreed else getattr(confirmed, name)
    return Loot(**values)


def format_loot(loot: Loot) -> str:
    """``gold=... elixir=... dark_elixir=...`` with ``unknown`` for an unread value."""
    return " ".join(
        f"{name}={'unknown' if getattr(loot, name) is None else getattr(loot, name)}"
        for name in LOOT_NAMES
    )
