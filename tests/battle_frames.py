"""Synthetic frames of a battle and of the screens after it (1200x750).

Built from the shipped templates and from ``tests/data/battle/result_won.png``: the
middle of the one result screen seen (stars, damage, loot), which shows no name.
"""

import frames
import numpy as np

from cocbot.geometry import Frame, Point

# Regions of English captures (captures/en/atk2, no names) and where the game showed them.
SURRENDER = "en/surrender_f05.png"
BANNER = "en/reward_banner_b110.png"
BANNER_END = "en/reward_banner_end_b160.png"
GO_HOME = "en/return_home_f06.png"
CHEST_TAP = "en/chest_tap_f07.png"
CHEST_CONTINUE = "en/chest_continue_f08.png"
STAR_TITLE = "en/star_bonus_title_star.png"
STAR_CLAIM = "en/star_bonus_claim_star.png"
SURRENDER_AT = Point(10, 565)
# The red button and "Your Stone Slammer is empty!" over it (live 30.12., no names).
SIEGE_NOTICE = "en/siege_empty_notice.png"
SIEGE_NOTICE_AT = Point(0, 552)
BANNER_AT = Point(440, 105)
BANNER_END_AT = Point(450, 185)
GO_HOME_AT = Point(515, 608)
NOTIFICATION_AT = Point(309, 173)
CHEST_TAP_AT = Point(500, 140)
CHEST_CONTINUE_AT = Point(495, 585)
STAR_TITLE_AT = Point(340, 120)
STAR_CLAIM_AT = Point(490, 545)
# Where the classifier taps "Claim": the middle of the label.
STAR_CLAIM_TAP = Point(623, 587)
RESULT_AT = Point(400, 60)
# What result_won.png says.
RESULT_VALUES = {"stars": 3, "percent": 100, "gold": 535150, "elixir": 513161, "dark_elixir": 3934}
# The game dims what lies behind a window to this share of its brightness.
DIM = 0.6


def dimmed(frame: Frame, share: float = DIM) -> Frame:
    return np.clip(frame.astype(np.float32) * share, 0, 255).astype(np.uint8)


def battle_active_frame(seed: int = 0) -> Frame:
    """A battle with troops on the map: the red button says "surrender"."""
    frame = frames.texture(seed + 300)
    frames.put(frame, frames.data(SURRENDER), SURRENDER_AT)
    return frame


def reward_popup_frame(seed: int = 0, *, end: bool = False) -> Frame:
    """ "Choose a reward" over the dimmed battle; ``end``: its form after the battle."""
    frame = dimmed(battle_active_frame(seed))
    if end:
        frames.put(frame, frames.data(BANNER_END), BANNER_END_AT)
    else:
        frames.put(frame, frames.data(BANNER), BANNER_AT)
    return frame


def result_frame(seed: int = 0, *, button: bool = True) -> Frame:
    frame = dimmed(frames.texture(seed + 310))
    frames.put(frame, frames.data("battle/result_won.png"), RESULT_AT)
    if button:
        frames.put(frame, frames.data(GO_HOME), GO_HOME_AT)
    return frame


def notification_frame(seed: int = 0) -> Frame:
    """The window that asks for notifications, over the dimmed village."""
    frame = frames.village_frame(seed, dim=DIM)
    frames.put(frame, frames.template("popup/build_hammer_dim.png"), frames.HAMMER_AT)
    frames.put(frame, frames.data("en/notifications.png"), NOTIFICATION_AT)
    return frame


def star_bonus_frame(seed: int = 0) -> Frame:
    """The window "Star Bonus received!" over the village, whose HUD stays lit beside it
    (captures/en/star): its title row and its green "Claim" button."""
    frame = frames.village_frame(seed)
    frames.put(frame, frames.data(STAR_TITLE), STAR_TITLE_AT)
    frames.put(frame, frames.data(STAR_CLAIM), STAR_CLAIM_AT)
    return frame


def chest_frame(seed: int = 0) -> Frame:
    frame = dimmed(frames.texture(seed + 320), 0.5)
    frames.put(frame, frames.data(CHEST_TAP), CHEST_TAP_AT)
    return frame


def card_pack_frame(seed: int = 0) -> Frame:
    """A pack of cards after a battle: only its lower edge (live 1.1.2027)."""
    frame = frames.texture(seed)
    frames.put(frame, frames.template("battle/card_pack.png"), Point(560, 500))
    return frame


def chest_reward_frame(seed: int = 0) -> Frame:
    frame = dimmed(frames.texture(seed + 330), 0.5)
    frames.put(frame, frames.data(CHEST_CONTINUE), CHEST_CONTINUE_AT)
    return frame
