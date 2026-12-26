"""How full the storages are, by the coloured bars behind the counters at the top right.

The fill of a bar starts at its icon and grows to the left. It is opaque and always has the
same flat colour in its lower part, whatever the map behind it shows; the empty part is the
map, seen through a dark glass. So nobody has to say what a storage holds at most.

Measured on 5998 pictures of town hall 12 and 19 (15. to 25.12.): the left end of the fill
lies on one straight line over the amount, to 1 or 2 % of the bar; no storage below 94.5 %
was taken for a full one (95 %), and three bars of full storages could not be measured.

Without dark elixir (low town halls) the row of the gems is in its place, as in the night
village: that storage is missing, which is not the same as not read.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from cocbot.farm_config import STORAGE_NAMES, FarmConfig
from cocbot.geometry import Frame, Region
from cocbot.state import BarLooks, Resources

# The fill of a storage that the village does not have: nothing can be put into it.
MISSING = math.inf


@dataclass(frozen=True)
class Bar:
    # The first column of the bar, and the two rows between the digits and its edge.
    left: int
    rows: tuple[int, int]
    color: tuple[int, int, int]  # BGR
    # Where the fill of an empty storage would start, and the pixels of a full one.
    empty: float
    length: float


BARS: Mapping[str, Bar] = {
    "gold": Bar(955, (44, 46), (13, 192, 231), 1176.0, 216.3),
    "elixir": Bar(955, (87, 89), (192, 39, 192), 1176.0, 216.3),
    "dark_elixir": Bar(1011, (130, 132), (51, 13, 39), 1170.5, 149.3),
}
# The last column looked at. Right of it the icon begins, so a fill below 14 % is not seen.
RIGHT = 1150
# The colour is exact to the pixel; a scaled or brightened picture is a little beside it.
TOLERANCE = 10
# The fill reaches as far as this many of its columns side by side; snow may cover some of
# the columns between them and the icon.
RUN = 6
# So many columns from the left end on are all filled: true of 2076 bars of 700 real pictures.
END = 20
SOLID = 0.8
FRAME_SHAPE = (750, 1200, 3)
# The icon in the row of dark elixir when it is that of the gems, as in config/village.toml.
GEM_PROBE = Region(1163, 114, 12, 12)
GEM_COLOR = (123, 238, 212)
GEM_TOLERANCE = 30


def bar_fill(frame: Frame, name: str) -> float | None:
    """How full the storage ``name`` is (0..1); ``MISSING`` when the village has none; None
    when the bar cannot be measured (or holds next to nothing)."""
    if not isinstance(frame, np.ndarray) or frame.shape != FRAME_SHAPE:
        return None
    if name == "dark_elixir" and _gems_there(frame):
        return MISSING
    bar = BARS[name]
    strip = frame[slice(*bar.rows), bar.left : RIGHT + 1].astype(np.int16)
    filled = (np.abs(strip - np.array(bar.color)).max(axis=2) <= TOLERANCE).all(axis=0)
    runs = np.flatnonzero(np.convolve(filled, np.ones(RUN, int), "valid") == RUN)
    if not runs.size or filled[runs[0] :].mean() < SOLID:
        return None
    first = int(runs[0])
    # The left end stands free of the number. A few columns of a map in the colour of the bar,
    # left of its real end, must not make it look full.
    if not filled[first : first + END].all():
        return None
    return min(1.0, (bar.empty - bar.left - first) / bar.length)


def _gems_there(frame: Frame) -> bool:
    seen = np.median(GEM_PROBE.crop(frame).reshape(-1, 3), axis=0)
    return bool(np.abs(seen - np.array(GEM_COLOR)).max() <= GEM_TOLERANCE)


def look_again(frame: Frame, before: BarLooks) -> BarLooks:
    """``before`` with the look at ``frame`` added; the last two are kept."""
    return {name: (*before.get(name, ()), bar_fill(frame, name))[-2:] for name in STORAGE_NAMES}


def full_by_bar(looks: tuple[float | None, ...], fraction: float) -> bool | None:
    """Whether two looks in a row show a storage at least ``fraction`` full. A bar that was
    not measured is not full; None while the two do not say the same or one is missing."""
    said = {fill is not None and fill >= fraction for fill in looks}
    return said.pop() if len(looks) == 2 and len(said) == 1 else None


def storages_full(
    resources: Resources, cfg: FarmConfig, bars: BarLooks | None = None
) -> bool | None:
    """Whether every storage is full; None when that is not known yet.

    A storage with a capacity counts by its number, any other by its bar. A storage whose
    capacity the bot looked up itself (``cfg.looked_up``) is not full when its bar shows room:
    it may have been upgraded since. False when nothing is known about any of them."""
    bars = bars or {}
    answers: list[bool | None] = []
    for name in STORAGE_NAMES:
        looks, capacity = bars.get(name), cfg.capacity(name)
        by_bar = None if looks is None else full_by_bar(looks, cfg.full_fraction)
        if capacity > 0:
            value = getattr(resources, name)
            if value is None:
                return None
            full = value >= cfg.full_fraction * capacity
            if full and by_bar is False and name in cfg.looked_up and looks and None not in looks:
                full = False
            answers.append(full)
        elif looks is not None:
            answers.append(by_bar)
    if not answers or False in answers:
        return False
    return None if None in answers else True
