"""The kind of a card of the troop bar in a scaled picture (``scaled``).

The rows of its rim lie up to three quarters of a pixel off, so each row of the picture is
a mix of two of them.
"""

from collections.abc import Mapping, Sequence

import numpy as np

from cocbot.geometry import Frame

Colors = Sequence[tuple[int, int, int]]
# (the first row, the share of the next one) of the places tried, 0.75 pixels up to 0.75 down.
_PLACES = ((0, 0.25), (0, 0.5), (0, 0.75), (1, 0.0), (1, 0.25), (1, 0.5), (1, 0.75))
# How far the colours may be off (the right kind 17 at most on the pictures of 25.12., of a
# rim too soft to tell 20) and how much farther every other kind's must be (5.5 there at
# least).
_OFF, _LEAD = 17.5, 5.0


def _off(frame: Frame, columns: tuple[int, int], y: int, colors: Colors) -> float:
    """How far the rim whose first row is ``y`` is from ``colors`` at the best place."""
    medians = np.median(frame[y - 1 : y + len(colors) + 1, slice(*columns)], axis=1)
    if len(medians) != len(colors) + 2:
        return float("inf")
    wanted, count = np.array(colors, np.float32), len(colors)
    return min(
        float(
            np.abs(
                medians[first : first + count] * (1 - part)
                + medians[first + 1 : first + 1 + count] * part
                - wanted
            ).max()
        )
        for first, part in _PLACES
    )


def rim_matches(frame: Frame, columns: tuple[int, int], y: int, colors: Colors) -> bool:
    return columns[0] < columns[1] and _off(frame, columns, y, colors) <= _OFF


def best_kind[K](
    frame: Frame, columns: tuple[int, int], y: int, kinds: Mapping[K, Colors]
) -> K | None:
    """The kind whose colours fit, clearly better than every other kind's at any place."""
    off = sorted(
        ((_off(frame, columns, y, colors), kind) for kind, colors in kinds.items()),
        key=lambda entry: entry[0],
    )
    clear = len(off) == 1 or off[1][0] - off[0][0] >= _LEAD
    return off[0][1] if off[0][0] <= _OFF and clear else None
