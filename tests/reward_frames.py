"""Reward popups for the tests: the dimmed popup of ``battle_frames`` with the cards of a
real popup pasted where the game drew them (crops of captures/en/atk2 b_00110 "b110",
dragon2 "d649" and result "r448": titles, icons and the "Full!" corner, no names)."""

import battle_frames
import frames

from cocbot.geometry import Frame, Point
from cocbot.reward_cards import RewardRules, load_reward_rules
from cocbot.vision import TEMPLATES_DIR

# Top-left corners of the crops in the frame they were cut from.
PARTS = {
    "left_title": Point(268, 440),
    "mid_title": Point(504, 450),
    "mid_icon": Point(567, 323),
    "mid_full": Point(469, 217),
    "right_title": Point(771, 450),
    "right_icon": Point(834, 323),
}
# What the popups showed, left to right.
SHOWN = {
    "b110": ("rock", "elixir(full)", "frost_yeti"),
    "d649": ("rock", "gold(full)", "ice_minion"),
    "r448": ("rock", "gold", "bag_of_frostmites"),
}


def popup(name: str, *, skip: tuple[str, ...] = (), dx: int = 0) -> Frame:
    """The popup ``name`` (one of ``SHOWN``); ``skip``: parts left out; ``dx``: shifted."""
    frame = battle_frames.reward_popup_frame()
    for part, at in PARTS.items():
        if part not in skip:
            frames.put(frame, frames.data(f"en/reward_{name}_{part}.png"), Point(at.x + dx, at.y))
    return frame


def shipped_rules() -> RewardRules:
    return load_reward_rules(frames.REPO_ROOT / "config" / "reward.toml", TEMPLATES_DIR)
