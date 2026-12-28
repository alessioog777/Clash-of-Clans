"""When a squad uses its ability: by the life on its own card.

Boxer Block and Bat Swarm work once per battle, so a tap at a fixed time wastes them: until
28.12.2026 most witches used theirs with full life, and one giant in three fell without it.
Measured in 27 recorded battles: a giant has 6 s left or more (19 of 20 times) when his life
falls below 60 %, one witch in ten has only 3 s left at 70 % and 2 s at 50 %.
"""

import numpy as np

from cocbot.geometry import Frame
from cocbot.night_layout import CARD_LEFTS
from cocbot.night_vision import require

# The life bar over the portrait of a troop on the field; a chosen card stands higher.
BAR_ROWS = slice(640, 656)
BAR_WIDTH = 72
# With less life than this the ability is used at once.
GIANT_BELOW = 0.6
WITCH_BELOW = 0.7
# At "4x" a second of the clock is four of the game.
FAST_BELOW = 0.9
# Hurt or not, seconds after the first troop: in the first stage the giants and the first
# half of the witches. The other half keeps the swarm for the second base while it is well.
FIRST_AFTER_S = 15.0
SECOND_AFTER_S = 6.0
# Troops with a rule of their own: once in each stage, so long after they went down. The cannon
# cart changes between cart and mortar, and a second tap would change it back.
ONCE_AFTER_S = {"cannon_cart": 2.0}
# Overcharge of the P.E.K.K.A, with ``ability_by_life``: once in each stage, only when she has
# less life than this, never by the clock and not while her life cannot be read.
ONCE_BELOW = {"power_pekka": 0.5}
# A mortar does not move. Once everything in its reach is destroyed, a red question mark lies
# on its card and it stands idle until the end (28.12.2026: four of them, nearly unhurt, no
# star). The second tap makes it a cart again, and it drives on. The mark covers 0.23 to 0.24
# of this part of the card; without it 0.06 at most (the giant's hair).
IDLE_ROWS, IDLE_LEFT, IDLE_WIDTH = slice(668, 726), 20, 38
IDLE_SHARE = 0.15
IDLE_EVERY_S, MAX_IDLE_TAPS = 2.5, 6


def idle(frame: Frame, slot: int) -> bool:
    """Whether the squad in ``slot`` finds nothing in its reach."""
    left = CARD_LEFTS[slot - 1] + IDLE_LEFT
    part = require(frame)[IDLE_ROWS, left : left + IDLE_WIDTH]
    red = (part[:, :, 2] > 200) & (part[:, :, 1] < 115) & (part[:, :, 0] < 115)
    return float(red.mean()) >= IDLE_SHARE


def card_life(frame: Frame, slot: int) -> float | None:
    """The life of the squad in ``slot`` (0 to 1); None: no bar can be read."""
    left = CARD_LEFTS[slot - 1] + 2
    bar = require(frame)[BAR_ROWS, left : left + BAR_WIDTH].astype(np.int16)
    strong = bar[:, :, 1:].max(axis=2)
    lit = (strong >= 115) & (bar[:, :, 0] <= 0.6 * strong)
    rows = lit[lit[:, :2].all(axis=1)]
    if not len(rows):
        return None
    lengths = np.where(rows.all(axis=1), BAR_WIDTH, rows.argmin(axis=1))
    return float(lengths.max()) / BAR_WIDTH


def once_due(name: str, life: float | None, *, fast: bool) -> bool:
    """Whether a troop of ``ONCE_BELOW`` uses its only ability of the stage now."""
    return life is not None and life < (FAST_BELOW if fast else ONCE_BELOW[name])


def ability_due(
    life: float | None, since_s: float, *, stage: int, giant: bool, late: bool, fast: bool
) -> bool:
    """Whether a squad ``since_s`` seconds after the first troop uses its ability now."""
    below = FAST_BELOW if fast else GIANT_BELOW if giant else WITCH_BELOW
    if life is not None and life < below:
        return True
    if stage == 2:
        return since_s >= SECOND_AFTER_S
    return not late and since_s >= FIRST_AFTER_S
