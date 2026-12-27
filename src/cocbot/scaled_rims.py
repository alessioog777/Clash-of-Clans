"""The cards of the troop bar in a scaled picture (``scaled``): their kind, and those that
are out (``find_grown``).

The rows of its rim lie up to three quarters of a pixel off, so each row of the picture is
a mix of two of them.
"""

from collections.abc import Mapping, Sequence

import numpy as np

from cocbot import scaled
from cocbot.geometry import Frame, Region
from cocbot.troop_bar_layout import SlotKind, TroopBarLayout

Colors = Sequence[tuple[int, int, int]]
# (the first row, the share of the next one) of the places tried, 0.75 pixels up to 0.75 down.
_PLACES = ((0, 0.25), (0, 0.5), (0, 0.75), (1, 0.0), (1, 0.25), (1, 0.5), (1, 0.75))
# How far the colours may be off (the right kind 17 at most on the pictures of 25.12., of a
# rim too soft to tell 20) and how much farther every other kind's must be (5.5 there at
# least).
_OFF, _LEAD = 17.5, 5.0
# The same for the lower edge of a deployed card of a 16:9 picture (20 at most for its own kind
# in pictures made small in four ways, 115 for the other): its height is proved already.
_WIDE_GROWN_OFF = 24.0


# A deployed card is taller: its top edge, a light row between two dark ones, lies so many
# rows above the untouched cards. Live 25.12. the light row was 1.5 times as light as the
# darkest ones around it or more, that of the map above other cards 1.25 times at most.
_GROWN_RISES = {SlotKind.HERO: 21, SlotKind.SIEGE: 18}
# Its lower edge: how many rows below the one of an untouched card it lies in a scaled
# picture, and the colours of its two light rows.
_GROWN_EDGES: dict[SlotKind, tuple[int, Colors]] = {
    SlotKind.HERO: (1, ((129, 57, 60), (139, 59, 63))),
    SlotKind.SIEGE: (4, ((136, 114, 58), (151, 128, 63))),
}
_GROWN_LIGHTER, _GROWN_STEP = 1.35, 30
# A row this dark is the outline: it is there above no other card.
_BLACK = 30
# The middle columns of a card, whose top edge is looked at.
_GROWN_INSET = 14
# The middle of the lower edge of such a card, right of the place of the untouched card (33.5
# to 36.5 were measured; the letter of its key covers the right end).
_GROWN_MIDDLE = 34.5
# On the grey card of a hero that used its ability and still fights, the letter of the key can
# be grey enough to belong to the edge (live 27.12.2026 at 16:9: 71 columns instead of 58): so
# many columns more at most, and the length of the edge up to the letter.
_KEY, _GREY_RUN = 5, 58
# The lower edge of such a card, whose last light row is half the outline: 126, 148, 87, 0
# in colour, 65, 73, 41, 0 and 32, 36, 20, 0 in grey (live 25.12.). The least light and
# the step to the outline in colour and in grey, the most of the outline, and how far the
# channels of a grey pixel are apart.
_LIGHT, _DIM = (82, 52), (28, 22)
_OUTLINE, _GREY = 35, 8


def is_grown(frame: Frame, columns: tuple[int, int], top: int, kind: SlotKind) -> bool:
    """Whether the card in ``columns`` is taller than the untouched ones, which start at
    the row ``top``: a hero or a siege machine that is out. The rows of its lower edge are
    too much alike to tell in a scaled picture."""
    edge = top - _GROWN_RISES[kind]
    if edge < 5 or columns[0] >= columns[1]:
        return False
    strip = frame[edge - 5 : edge + 10, slice(*columns)].max(axis=2)
    rows = np.median(strip, axis=1)
    light = int(np.argmax(rows[4:7])) + 4
    above = rows[light - 3 : light].min()
    # The full health bar of the Dragon Duke touches the light row: the next dark one is 7 on.
    below = rows[light + 1 : light + (9 if above <= _BLACK else 4)].min()
    dark = max(above, below)
    return bool(rows[light] >= _GROWN_LIGHTER * dark and rows[light] - dark >= _GROWN_STEP)


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """(start, end) of every run of True."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2], strict=True)]


def find_grown(frame: Frame, layout: TroopBarLayout) -> list[tuple[Region, SlotKind, bool]]:
    """(place of the untouched card, kind, whether it is grey) of every deployed card."""
    band, found = layout.band, list[tuple[Region, SlotKind, bool]]()
    for kind, (shift, colors) in _GROWN_EDGES.items():
        top = band.y + layout.rim_row + shift
        if top + 4 > frame.shape[0]:
            continue
        pixels = frame[top : top + 4, band.x : band.x + band.w].astype(np.int16)
        rows = pixels.max(axis=2)
        even = (rows - pixels.min(axis=2))[:3].max(axis=0) <= _GREY
        light = np.minimum(rows[0], rows[1])
        for grey, (least, step) in ((False, _LIGHT), (True, _DIM)):
            rim = (even == grey) & (light >= least) & (rows[1] - rows[3] >= step)
            for start, end in _runs(rim & (rows[3] <= _OUTLINE)):
                longer = end - start - layout.rim_length[1]
                if grey and scaled.wide() and 0 < longer <= _KEY:
                    end = start + _GREY_RUN
                if not layout.rim_length[0] <= end - start <= layout.rim_length[1]:
                    continue
                x = band.x + round((start + end) / 2 - _GROWN_MIDDLE)
                if x < band.x or x + layout.card_width > band.x + band.w:
                    continue
                columns = (x + _GROWN_INSET, x + layout.card_width - _GROWN_INSET)
                if not is_grown(frame, columns, band.y, kind):
                    continue
                limit = _WIDE_GROWN_OFF if scaled.wide() else _OFF
                if grey or _off(frame, columns, top, colors) <= limit:
                    found.append((Region(x, band.y, layout.card_width, band.h), kind, grey))
    return found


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
