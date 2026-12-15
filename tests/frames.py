"""Synthetic 1200x750 game frames built from small committed crops of the game's UI.

No full frame of the real game is stored: the crops are HUD icons, counter strips, map
pieces around a collect bubble, the text of the inactivity dialog, the shield of the game
logo and the close button of a popup.
"""

import tomllib
from collections.abc import Mapping, Sequence
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from cocbot.config import parse_config
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.village import VillageLayout, load_village_layout
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier, load_screens

DATA_DIR = Path(__file__).parent / "data"
REPO_ROOT = Path(__file__).resolve().parents[1]
SIZE = Size(1200, 750)

# Where the HUD icons of the village sit (top-left corners).
SWORD_AT = Point(34, 638)
HAMMER_AT = Point(1088, 636)
GEM_AT = Point(1158, 150)
# The shield of the game logo on the two splash arts seen so far (logo left / right).
SHIELD_AT = Point(296, 84)
SHIELD_AT_RIGHT = Point(1030, 84)
# The window of the one news popup seen so far and the matched part of its close button.
POPUP_BOX = Region(150, 85, 900, 573)
POPUP_X_AT = Point(992, 108)
POPUP_X_SIZE = Size(34, 36)
DIALOG_AT = Point(347, 291)
DIALOG_FILL = (30, 28, 25)
DIALOG_TITLE = Region(366, 308, 124, 30)
DIALOG_TAP = Point(400, 427)

# Offset of the 38x36 bubble box inside a 64x64 bubble crop.
BUBBLE_OFFSET = Point(13, 14)
BUBBLE_OFFSETS = {"neg_gold_behind_hud": Point(13, 7)}
BUBBLE_BOX = Size(38, 36)

COUNTER_REGIONS = {
    "gold": Region(1030, 20, 120, 24),
    "elixir": Region(1030, 63, 120, 24),
    "dark_elixir": Region(1030, 106, 120, 24),
    "gems": Region(1045, 149, 105, 24),
}
ICON_PROBES = {
    "gold": (Region(1161, 27, 12, 12), (83, 231, 255)),
    "elixir": (Region(1161, 70, 12, 12), (255, 51, 223)),
    "dark_elixir": (Region(1161, 113, 12, 12), (69, 50, 65)),
    "gems": (Region(1163, 157, 12, 12), (123, 238, 212)),
}
# Strip files (without ".png") of a village with these resources.
DEFAULT_COUNTERS = {
    "gold": "gold_5374895_1",
    "elixir": "elixir_7967749_1",
    "dark_elixir": "dark_elixir_183900_1",
    "gems": "gems_2524_1",
}
DEFAULT_VALUES = {"gold": 5374895, "elixir": 7967749, "dark_elixir": 183900, "gems": 2524}


@cache
def _read(path: Path) -> Frame:
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    assert image is not None, path
    image.setflags(write=False)
    return image


@cache
def shipped_classifier() -> ScreenClassifier:
    """The classifier of the window backend: committed defaults, definitions and templates."""
    with (REPO_ROOT / "config" / "default.toml").open("rb") as handle:
        vision = parse_config(tomllib.load(handle), REPO_ROOT).vision
    definitions = load_screens(REPO_ROOT / "config" / "screens.toml", TEMPLATES_DIR, vision, SIZE)
    return ScreenClassifier(definitions, vision.min_score, vision.ambiguity_margin)


@cache
def shipped_layout() -> VillageLayout:
    """The committed village layout."""
    layout = load_village_layout(REPO_ROOT / "config" / "village.toml", TEMPLATES_DIR, SIZE)
    assert layout is not None
    return layout


def template(relative: str) -> Frame:
    """A shipped template as a BGR image."""
    return _read(TEMPLATES_DIR / relative)


def data(relative: str) -> Frame:
    """A committed test crop as a BGR image."""
    return _read(DATA_DIR / relative)


def counter_strip(name: str) -> Frame:
    return data(f"counters/{name}.png")


def bubble_crop(name: str) -> Frame:
    return data(f"bubbles/{name}.png")


def texture(seed: int = 0) -> Frame:
    """A dull green, softly structured background: no bright pixels, nothing bubble-like."""
    rng = np.random.default_rng(7000 + seed)
    coarse = rng.integers(40, 150, size=(SIZE.height // 10, SIZE.width // 10, 3), dtype=np.uint8)
    frame = cv2.resize(coarse, (SIZE.width, SIZE.height), interpolation=cv2.INTER_CUBIC)
    frame[:, :, 1] = np.clip(frame[:, :, 1].astype(np.int16) + 30, 0, 190).astype(np.uint8)
    return frame


def put(frame: Frame, patch: Frame, at: Point) -> None:
    """Paste ``patch`` into ``frame`` in place; parts outside the frame are cut off."""
    height, width = patch.shape[:2]
    x0, y0 = max(at.x, 0), max(at.y, 0)
    x1, y1 = min(at.x + width, frame.shape[1]), min(at.y + height, frame.shape[0])
    if x1 > x0 and y1 > y0:
        frame[y0:y1, x0:x1] = patch[y0 - at.y : y1 - at.y, x0 - at.x : x1 - at.x]


def put_bubble(frame: Frame, name: str, box_at: Point) -> None:
    """Paste the bubble crop ``name`` so that its bubble box starts at ``box_at``."""
    offset = BUBBLE_OFFSETS.get(name, BUBBLE_OFFSET)
    put(frame, bubble_crop(name), Point(box_at.x - offset.x, box_at.y - offset.y))


def bubble_tap_point(box_at: Point) -> Point:
    """The point the bot taps for a bubble whose box starts at ``box_at``."""
    return Point(box_at.x + 19, box_at.y + 17)


def village_frame(
    seed: int = 0,
    bubbles: Sequence[tuple[str, Point]] = (),
    counters: Mapping[str, str | None] | None = None,
    dim: float = 1.0,
) -> Frame:
    """A home village: HUD icons, the four counters and the given collect bubbles.

    ``bubbles`` are (crop name, top-left corner of the bubble box). ``counters`` replaces
    strips by name; None leaves a counter row empty. ``dim`` darkens the whole frame.
    """
    frame = texture(seed)
    for name, at in bubbles:
        put_bubble(frame, name, at)
    put(frame, template("village/attack_sword.png"), SWORD_AT)
    put(frame, template("village/build_hammer.png"), HAMMER_AT)
    strips = {**DEFAULT_COUNTERS, **(counters or {})}
    for name, region in COUNTER_REGIONS.items():
        probe, color = ICON_PROBES[name]
        frame[probe.y : probe.y + probe.h, probe.x : probe.x + probe.w] = color
        frame[region.y : region.y + region.h, region.x : region.x + region.w] = (40, 40, 40)
        if strips[name] is not None:
            put(frame, counter_strip(strips[name]), Point(region.x, region.y))
    put(frame, template("village/gem.png"), GEM_AT)
    if dim != 1.0:
        frame = np.clip(frame.astype(np.float32) * dim, 0, 255).astype(np.uint8)
    return frame


def dialog_frame(seed: int = 0, *, title: bool = True, **village: object) -> Frame:
    """The inactivity dialog over a village; ``title=False`` blanks the title text."""
    frame = village_frame(seed, **village)
    put(frame, data("dialog_inactivity_de.png"), DIALOG_AT)
    if not title:
        region = DIALOG_TITLE
        frame[region.y : region.y + region.h, region.x : region.x + region.w] = DIALOG_FILL
    return frame


def loading_frame(seed: int = 0, *, right: bool = False) -> Frame:
    """A loading splash; ``right`` is the art with the logo in the upper right corner."""
    frame = texture(seed)
    if right:
        put(frame, data("loading_shield_b.png"), SHIELD_AT_RIGHT)
    else:
        put(frame, template("loading/shield.png"), SHIELD_AT)
    return frame


def popup_tap_point(x_at: Point = POPUP_X_AT) -> Point:
    """The point the bot taps for a close button whose matched part starts at ``x_at``."""
    return Point(x_at.x + POPUP_X_SIZE.width // 2, x_at.y + POPUP_X_SIZE.height // 2)


def popup_frame(
    seed: int = 0, *, x_at: Point | None = POPUP_X_AT, box: Region = POPUP_BOX, **village: object
) -> Frame:
    """A news popup: a window with a red close button over the village at half brightness.

    ``x_at`` is the top-left corner of the matched part of the button; None leaves it out.
    """
    frame = village_frame(seed, dim=0.5, **village)
    window = texture(seed + 500)[: box.h, : box.w]
    window[:, :, 0] = np.clip(window[:, :, 0].astype(np.int16) + 60, 0, 255).astype(np.uint8)
    put(frame, window, Point(box.x, box.y))
    if x_at is not None:
        put(frame, template("popup/close_x.png"), x_at)
    return frame
