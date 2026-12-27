"""How much health a hero has, by the bar at the top of the card in the troop bar. Pure.

A deployed hero's card grows upwards and shows a health bar there. Measured in 1200x750 on
lossless pictures and on recordings of ranked and farm battles (27.12.): the bar begins 7 or 8
pixels right of the place of the untouched card and is 62 wide; its 6 or 7 rows lie between
617 and 631, for every hero at another height. The filled part has one colour from end to end:
green down to one half, then orange, then red, each also darker while the hero is hit. Behind
the empty part the picture of the card shows through, red for the Dragon Duke, so the filled
part is what looks like the left end of the bar and not what is colourful. The whole card
flashes light when the hero is hit, and turns grey with the ability used: neither changes the
bar.

A hero that has fallen leaves a dark grey card with an empty bar.
"""

import numpy as np

from cocbot.geometry import Frame

# The rows the bar may lie in, and its columns from the place of the untouched card on.
_ROWS = slice(616, 634)
_LEFT, _WIDTH = 7, 62
# The left end is soft: the most colourful of these columns has the colour of the filled part,
# and what comes after the first two must be this close to it. A shorter part is no reading.
_PROBE = slice(1, 4)
_SAME = 60
_SHORTEST = 3
_SOFT = 2
# So many rows in a row must end within so many columns of each other.
_LEAST_ROWS, _LEVEL = 4, 2
# A filled part is this bright and has this much less blue than its strongest channel.
_BRIGHT, _COLOURFUL = 130, 90
# The shares a colour was seen with, and some room: green 0.50 to 1, all others 0.05 to 0.53.
_GREEN_FROM, _OTHERS_TO = 0.42, 0.62
# The reader of the troop bar puts some grey cards up to 2 pixels too far to the left.
_SHIFTS = (0, 1, 2)
# The inside of a card whose hero has fallen: without colour, and dark (44 to 78 in the
# middle; the living Warden with his ability used has 86 and more).
_CARD_ROWS, _CARD_COLUMNS = slice(660, 715, 2), slice(8, 70, 2)
_GREY, _DARK = 14, 82


def health(frame: Frame, left: int) -> float | None:
    """The filled share of the bar on the hero's card at column ``left`` (its place while
    untouched), 0 to 1; None when no bar can be read there."""
    if fallen(frame, left):
        return None
    shares = (_share(frame, left + _LEFT + shift) for shift in _SHIFTS)
    return next((share for share in shares if share is not None), None)


def _share(frame: Frame, start: int) -> float | None:
    """The filled share of a bar that begins at column ``start``."""
    if start < 0 or start + _WIDTH > frame.shape[1]:
        return None
    bar = frame[_ROWS, start : start + _WIDTH].astype(np.int16)
    probe = bar[:, _PROBE]
    much = probe.max(axis=2) - probe[:, :, 0]
    colour = probe[np.arange(len(probe)), much.argmax(axis=1)]
    filled = (much.max(axis=1) >= _COLOURFUL) & (colour.max(axis=1) >= _BRIGHT)
    same = np.abs(bar - colour[:, None]).max(axis=2) <= _SAME
    same[:, :_SOFT] = True
    ends = np.where(same.all(axis=1), _WIDTH, same.argmin(axis=1))
    best: list[int] = []
    rows: list[int] = []
    for number, end in enumerate(ends.tolist()):
        if not filled[number] or end < _SHORTEST or (rows and abs(end - rows[-1]) > _LEVEL):
            rows = []
        if filled[number] and end >= _SHORTEST:
            rows = [*rows, end]
            if len(rows) > len(best):
                best, last = rows, number
    if len(best) < _LEAST_ROWS:
        return None
    share = float(np.median(best)) / _WIDTH
    _, green, red = colour[last - len(best) // 2].tolist()
    if (share < _GREEN_FROM) if green > red else (share > _OTHERS_TO):
        return None
    return share


def fallen(frame: Frame, left: int) -> bool:
    """Whether the card at column ``left`` is that of a hero who was put down and has fallen."""
    if left < 0 or left + 78 > frame.shape[1]:
        return False
    card = frame[_CARD_ROWS, left : left + 78][:, _CARD_COLUMNS]
    high = card.max(axis=2).astype(np.int16)
    spread = high - card.min(axis=2)
    return bool(np.percentile(spread, 90) <= _GREY and np.median(high) <= _DARK)
