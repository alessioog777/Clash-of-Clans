"""Synthetic frames of a battle and of the screens after it (1200x750).

Built from the shipped templates and from ``tests/data/battle/result_won.png``: the
middle of the one result screen seen (stars, damage, loot), which shows no name.
"""

import frames
import numpy as np

from cocbot.geometry import Frame, Point

SURRENDER_AT = Point(33, 580)
BANNER_AT = Point(442, 113)
BANNER_END_AT = Point(451, 193)
GO_HOME_AT = Point(532, 629)
NOTIFICATION_TITLE_AT = Point(468, 188)
CHEST_TAP_AT = Point(533, 161)
CHEST_CONTINUE_AT = Point(534, 598)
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
    frames.put(frame, frames.template("battle/surrender_de.png"), SURRENDER_AT)
    return frame


def reward_popup_frame(seed: int = 0, *, end: bool = False) -> Frame:
    """ "Choose a reward" over the dimmed battle; ``end``: its form after the battle."""
    frame = dimmed(battle_active_frame(seed))
    if end:
        frames.put(frame, frames.template("battle/reward_banner_end_de.png"), BANNER_END_AT)
    else:
        frames.put(frame, frames.template("battle/reward_banner_de.png"), BANNER_AT)
    return frame


def result_frame(seed: int = 0, *, button: bool = True) -> Frame:
    frame = dimmed(frames.texture(seed + 310))
    frames.put(frame, frames.data("battle/result_won.png"), RESULT_AT)
    if button:
        frames.put(frame, frames.template("battle/go_home_de.png"), GO_HOME_AT)
    return frame


def notification_frame(seed: int = 0) -> Frame:
    """The window that asks for notifications, over the dimmed village."""
    frame = frames.village_frame(seed, dim=DIM)
    frames.put(frame, frames.template("popup/build_hammer_dim.png"), frames.HAMMER_AT)
    frames.put(frame, frames.template("battle/notifications_title_de.png"), NOTIFICATION_TITLE_AT)
    return frame


def star_bonus_frame(seed: int = 0) -> Frame:
    """The window "star bonus earned", over the dimmed village."""
    frame = frames.village_frame(seed, dim=DIM)
    frames.put(frame, frames.template("battle/star_bonus_title_de.png"), Point(362, 140))
    frames.put(frame, frames.template("battle/star_bonus_claim_de.png"), Point(570, 575))
    return frame


def chest_frame(seed: int = 0) -> Frame:
    frame = dimmed(frames.texture(seed + 320), 0.5)
    frames.put(frame, frames.template("battle/chest_tap_de.png"), CHEST_TAP_AT)
    return frame


def chest_reward_frame(seed: int = 0) -> Frame:
    frame = dimmed(frames.texture(seed + 330), 0.5)
    frames.put(frame, frames.template("battle/chest_continue_de.png"), CHEST_CONTINUE_AT)
    return frame
