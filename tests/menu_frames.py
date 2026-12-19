"""Frames of the screens around the builder menu, built from name-free crops.

``tests/data/menu`` holds, besides the panel strips of ``menu_rig``:

- ``hud_c1`` / ``hud_s5x_03``: the HUD counters while the menu is open, Region(550, 10,
  250, 130) of c1_after_open and s5x_03 (gold, elixir and dark elixir only);
- ``place_c8`` / ``place_c8_cancelled``: Region(400, 190, 220, 100) of c8_new_squad (the
  red X and the green check of the placement) and of c8_new_cancelled (the same spot after
  the X);
- ``th_locked_e10``: Region(205, 70, 603, 600) of ``captures/en`` e10, the part of the
  "Upgrade Locked" popup left of the panel (the rest is ``neg_e10_th_popup``);
- ``face_c1_village``: Region(1060, 555, 140, 65) of c1_village, the builder and
  apprentice faces with "5/5" and "1/1".

The HUD, placement and face crops hold icons and digits only (no text of the game's
language); the menu panels are those of ``menu_rig``.

Every crop was checked by eye: no player name is in any of them.
"""

import frames
import menu_rig as rig
import numpy as np

from cocbot.geometry import Frame, Point

HUD_AT = Point(550, 10)
PLACE_AT = Point(400, 190)
TH_AT = Point(205, 70)
FACE_AT = Point(1060, 555)
# Where c8 shows the two placement buttons (centres) and e10 the popup's X and "Okay".
PLACE_CANCEL = Point(466, 243)
PLACE_CONFIRM = Point(556, 243)
TH_X = Point(963, 99)
TH_OKAY = Point(600, 605)
MENU_X = Point(1176, 27)
NO_SHIFT = Point(0, 0)
HUD_VALUES = {
    "hud_c1": {"gold": 13500000, "elixir": 13500000, "dark_elixir": 240000},
    "hud_s5x_03": {"gold": 14000000, "elixir": 14000000, "dark_elixir": 240000},
}


def menu_frame(name: str = "menu_e01_p1", hud: str | None = "hud_c1") -> Frame:
    """An open menu (panel ``name``) with the moved HUD counters left of it."""
    frame = rig.panel(name)
    if hud is not None:
        frames.put(frame, frames.data(f"menu/{hud}.png"), HUD_AT)
    return frame


def village(seed: int = 0, dim: float = 1.0) -> Frame:
    """The synthetic village with the builder face above "5/5"."""
    frame = frames.village_frame(seed)
    frames.put(frame, frames.data("menu/face_c1_village.png"), FACE_AT)
    if dim != 1.0:
        frame = np.clip(frame.astype(np.float32) * dim, 0, 255).astype(np.uint8)
    return frame


def placement_frame(shift: Point = NO_SHIFT, cancelled: bool = False, dim: float = 1.0) -> Frame:
    """The village with the placement buttons of c8, moved by ``shift``."""
    frame = village()
    name = "place_c8_cancelled" if cancelled else "place_c8"
    frames.put(
        frame, frames.data(f"menu/{name}.png"), Point(PLACE_AT.x + shift.x, PLACE_AT.y + shift.y)
    )
    if dim != 1.0:
        frame = np.clip(frame.astype(np.float32) * dim, 0, 255).astype(np.uint8)
    return frame


def th_blocked_frame() -> Frame:
    """The popup "Upgrade Locked" over the dimmed menu (e10)."""
    frame = rig.panel("neg_e10_th_popup")
    frames.put(frame, frames.data("menu/th_locked_e10.png"), TH_AT)
    return frame
