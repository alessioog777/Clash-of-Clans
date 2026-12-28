"""A fresh hero for the second stage of a night battle.

The Battle Machine goes on with the life he has left, and the green button on his card
changes him for the Battle Copter. When the machine has fallen the game sends the copter by
itself, with full life: both battles with 200 % that were recorded were finished by it alone.
Until 28.12.2026 a machine with hardly any life was sent on in one of four second stages.

Reads the frame and taps; a window that does not come or does not close is left to
``NightPlacing``, which closes it.
"""

import logging

import numpy as np

from cocbot import scaled
from cocbot.geometry import Frame, Point, Region
from cocbot.night_cards import HERO, CardState, read_cards
from cocbot.night_hand import NightHand
from cocbot.night_layout import HERO_SWAP, HERO_WINDOW_CARDS
from cocbot.night_vision import battle_phase, found, hero_window, require
from cocbot.state import Screen
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.night")

# The life bar over the hero's portrait while he is in the hand: green, yellow, red.
# On a chosen card it stands some 4 px higher.
LIFE = Region(126, 638, 61, 12)
# With less than this the copter has more life: 3456 against 5380 of the machine (level 35).
SWAP_BELOW = 0.5
# Green pixels of the button around its two white arrows: 0.43 with it, 0.0 without.
BUTTON_SHARE = 0.25
LOOKS, LOOK_S = 6, 0.25
# The top of the card: further down the button "Boost Army" lies under the window.
TAKE_Y = 517


def hero_life(frame: Frame) -> float | None:
    """How much of his life the hero in the hand has left (0 to 1); None: nothing
    of a bar is lit, he is fresh or nearly dead."""
    bar = LIFE.crop(require(frame)).astype(np.int16)
    strong = bar[:, :, 1:].max(axis=2)
    lit = (strong >= 120) & (bar[:, :, 0] <= 0.6 * strong)
    rows = lit[lit[:, :3].all(axis=1)]
    if not len(rows):
        return None
    lengths = np.where(rows.all(axis=1), LIFE.w, rows.argmin(axis=1))
    return float(lengths.max()) / LIFE.w


def swap_button(frame: Frame, region: Region = HERO_SWAP) -> bool:
    """The green button that opens the window is on this card."""
    blue, green, red = np.moveaxis(region.crop(frame).astype(np.int16), 2, 0)
    lit = (green >= 120) & (green >= red + 25) & (green >= blue + 50)
    return float(lit.mean()) >= BUTTON_SHARE


def _worth_it(frame: Frame) -> float | None:
    """The life of a machine that is better changed."""
    if scaled.wide() or battle_phase(frame) is not Screen.NIGHT_SCOUT:
        return None
    if read_cards(frame)[HERO] is not CardState.READY or not swap_button(frame):
        return None
    # The button is only there on one who survived, and he always has a bar: when nothing of
    # it is lit he is nearly dead (battle 1265 of 27.12.2026).
    life = hero_life(frame) or 0.0
    return life if life < SWAP_BELOW else None


def swap_hero(hand: NightHand) -> bool:
    """Before the first troop of the second stage: a machine with little life is changed for
    the copter. True: the window took the tap."""
    life = _worth_it(hand.frame())
    if life is None:
        return False
    hand.tapper.tap("swap_hero", HERO_SWAP.center())
    for _ in range(LOOKS):
        hand.sleep(LOOK_S)
        frame = hand.frame()
        copter = found(frame, "swap_copter", HERO_WINDOW_CARDS) if hero_window(frame) else None
        if copter is not None:
            hand.tapper.tap("take_hero", Point(copter.x, TAKE_Y))
            hand.sleep(LOOK_S)
            log.info(format_event("night_hero_swapped", life=round(life, 2)))
            return True
    log.warning(format_event("night_hero_not_swapped", life=round(life, 2)))
    return False
