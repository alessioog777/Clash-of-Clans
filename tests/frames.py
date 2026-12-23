"""Synthetic 1200x750 game frames built from small committed crops of the game's UI.

No full frame of the real game is stored: the crops are HUD icons, counter strips, map
pieces around a collect bubble, the text of the inactivity dialog, the shield of the game
logo, the close button of a popup, the anchors of the attack screens and the loot rows of
enemy villages (digits over a piece of map, no name) and the cards of the troop bar.
"""

import tomllib
from collections.abc import Mapping, Sequence
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from cocbot.config import Config, VisionConfig, parse_config
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.scout_layout import ScoutLayout, load_scout_layout
from cocbot.troop_bar import TroopBarLayout, load_troop_bar_layout
from cocbot.village import VillageLayout, load_village_layout
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier, ScreenDefinition, load_screens

DATA_DIR = Path(__file__).parent / "data"
STAND_IN_SCREENS = DATA_DIR / "stand_in" / "screens.toml"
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
DIALOG_AT = Point(350, 294)
DIALOG_FILL = (30, 28, 25)
DIALOG_TITLE = Region(368, 311, 138, 28)
DIALOG_TAP = Point(419, 427)
# The inactivity dialog of the English game ("Anyone there?"), as captured (atk2 f01).
INACTIVITY_DIALOG = "en/dialog_inactivity_f01.png"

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


def _vision() -> VisionConfig:
    with (REPO_ROOT / "config" / "default.toml").open("rb") as handle:
        return parse_config(tomllib.load(handle), REPO_ROOT).vision


@cache
def shipped_classifier() -> ScreenClassifier:
    """The classifier of the window backend: committed defaults, definitions and templates."""
    vision = _vision()
    definitions = load_screens(REPO_ROOT / "config" / "screens.toml", TEMPLATES_DIR, vision, SIZE)
    return ScreenClassifier(definitions, vision.min_score, vision.ambiguity_margin)


def stand_in_definitions() -> list[ScreenDefinition]:
    """The screens config/screens.toml cannot define yet (no English capture), from the
    test-only stand-in crops of the German game (tests/data/stand_in)."""
    return load_screens(STAND_IN_SCREENS, REPO_ROOT, _vision(), SIZE)


@cache
def rig_classifier() -> ScreenClassifier:
    """The shipped classifier plus the stand-in screens: for tests of routines that pass
    through screens the shipped file does not define (disconnected, the battle screens)."""
    vision = _vision()
    shipped = load_screens(REPO_ROOT / "config" / "screens.toml", TEMPLATES_DIR, vision, SIZE)
    definitions = [*shipped, *stand_in_definitions()]
    return ScreenClassifier(definitions, vision.min_score, vision.ambiguity_margin)


def classifier_with_stand_ins(config: Config) -> ScreenClassifier:
    """What ``cli._build_classifier`` builds for ``config``, plus the stand-in screens
    (for frames of their size): monkeypatched into the CLI by tests that drive a command
    through the inactivity dialog or the battle screens."""
    vision = config.vision
    definitions = load_screens(vision.screens_file, TEMPLATES_DIR, vision, config.size)
    if config.size == SIZE:
        definitions += stand_in_definitions()
    return ScreenClassifier(definitions, vision.min_score, vision.ambiguity_margin)


@cache
def shipped_layout() -> VillageLayout:
    """The committed village layout."""
    layout = load_village_layout(REPO_ROOT / "config" / "village.toml", TEMPLATES_DIR, SIZE)
    assert layout is not None
    return layout


@cache
def shipped_scout_layout() -> ScoutLayout:
    """The committed scout layout."""
    layout = load_scout_layout(REPO_ROOT / "config" / "scout.toml", TEMPLATES_DIR, SIZE)
    assert layout is not None
    return layout


@cache
def shipped_troop_bar_layout() -> TroopBarLayout:
    """The committed troop bar layout."""
    layout = load_troop_bar_layout(REPO_ROOT / "config" / "attack.toml", TEMPLATES_DIR, SIZE)
    assert layout is not None
    return layout


def template(relative: str) -> Frame:
    """A shipped template as a BGR image."""
    return _read(TEMPLATES_DIR / relative)


def data(relative: str) -> Frame:
    """A committed test crop as a BGR image."""
    return _read(DATA_DIR / relative)


def stand_in(name: str) -> Frame:
    """A test-only stand-in crop (tests/data/stand_in): a label of the German game for a
    screen of which no English capture exists yet."""
    return data(f"stand_in/{name}")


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
    put(frame, data(INACTIVITY_DIALOG), DIALOG_AT)
    if not title:
        region = DIALOG_TITLE
        frame[region.y : region.y + region.h, region.x : region.x + region.w] = DIALOG_FILL
    return frame


def rate_frame(seed: int = 0) -> Frame:
    """ "Rate Clash of Clans" over a village (live 23.12.)."""
    frame = village_frame(seed)
    put(frame, data("en/rate_dialog.png"), Point(316, 291))
    return frame


def lost_frame(seed: int = 0) -> Frame:
    """ "Connection lost" over a village (live 23.12.)."""
    frame = village_frame(seed)
    put(frame, data("en/connection_lost.png"), Point(316, 291))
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


# Top-left corners of the anchors of the attack screens.
TAB_SWORDS_AT = Point(12, 32)
FIND_COIN_AT = Point(188, 527)
ARMY_SWORDS_AT = Point(922, 598)
ARMY_X_AT = Point(1088, 108)
NEXT_MAGNIFIER_AT = Point(1022, 538)
END_BATTLE_AT = Point(20, 574)
LOOT_REGIONS = {
    "gold": Region(54, 76, 150, 24),
    "elixir": Region(54, 111, 150, 24),
    "dark_elixir": Region(54, 147, 150, 24),
}
LOOT_ICONS = {
    "gold": (Region(34, 86, 10, 10), (27, 218, 255)),
    "elixir": (Region(34, 122, 10, 10), (255, 26, 209)),
    "dark_elixir": (Region(34, 158, 10, 10), (47, 35, 48)),
}
LOOT_TINTS = {
    "gold": (205, 252, 255),
    "elixir": (253, 232, 255),
    "dark_elixir": (243, 243, 243),
}
# The loot of the enemy villages seen so far; their strips are tests/data/loot/*_<key>.png.
ENEMIES = {
    "e1": (229459, 260081, 4227),
    "e2": (247069, 236701, 1671),
    "e3": (164328, 185784, 2522),
    "e4": (53853, 75476, 3491),
    "e5": (497884, 473731, 8285),
    "e6": (229065, 313561, 3218),
    "e7": (389961, 390985, 3015),
    "e8": (64977, 77367, 3267),
    "e9": (192433, 120190, 5937),
    "e10": (601677, 601425, 4633),
    "e11": (328015, 286581, 4550),
    "e12": (519638, 744855, 5952),
    "e13": (359278, 345471, 3029),
}


def loot_strip(name: str) -> Frame:
    return data(f"loot/{name}.png")


def enemy_strips(enemy: str) -> dict[str, str]:
    """The strip files of one enemy of ``ENEMIES``, by row name."""
    return {
        row: f"{row}_{value}_{enemy}"
        for row, value in zip(LOOT_REGIONS, ENEMIES[enemy], strict=True)
    }


def attack_menu_frame(seed: int = 0, dim: float = 1.0) -> Frame:
    """The attack menu; ``dim`` darkens it as the tutorial hint of the first visit does."""
    frame = texture(seed + 100)
    put(frame, template("attack/tab_swords.png"), TAB_SWORDS_AT)
    put(frame, template("attack/find_coin.png"), FIND_COIN_AT)
    if dim != 1.0:
        frame = np.clip(frame.astype(np.float32) * dim, 0, 255).astype(np.uint8)
    return frame


def army_window_frame(seed: int = 0) -> Frame:
    """The army window: its two anchors over the village at half brightness."""
    frame = village_frame(seed, dim=0.5)
    put(frame, template("attack/army_swords.png"), ARMY_SWORDS_AT)
    put(frame, template("attack/army_close_x.png"), ARMY_X_AT)
    return frame


def clouds_frame(seed: int = 0, white: float = 1.0) -> Frame:
    """Clouds: a softly structured white frame; ``white`` is the share that is white."""
    frame = (225 + texture(seed) // 8).astype(np.uint8)
    if white < 1.0:
        frame[:, int(SIZE.width * white) :] = texture(seed + 1)[:, int(SIZE.width * white) :]
    return frame


def enemy_frame(
    seed: int = 0,
    loot: Mapping[str, str | None] | None = None,
    *,
    battle: bool = False,
    icons: bool = True,
) -> Frame:
    """An enemy village: the end-battle button, the "next" magnifier and the loot rows.

    ``loot`` maps a row name to a strip file (default: enemy e1), None leaves the row's
    digits out. ``battle`` is the screen after the countdown, without the "next" button.
    ``icons=False`` leaves the resource icons out.
    """
    frame = texture(seed + 200)
    put(frame, template("attack/end_battle_en.png"), END_BATTLE_AT)
    if not battle:
        put(frame, template("attack/next_magnifier.png"), NEXT_MAGNIFIER_AT)
    strips = {**enemy_strips("e1"), **(loot or {})}
    for name, region in LOOT_REGIONS.items():
        probe, color = LOOT_ICONS[name]
        if icons:
            frame[probe.y : probe.y + probe.h, probe.x : probe.x + probe.w] = color
        if strips[name] is not None:
            put(frame, loot_strip(strips[name]), Point(region.x, region.y))
    return frame


# The top edge of every card of the troop bar, and the one army seen so far: the card
# files (tests/data/troop_bar/<unit>.png, 77x103) with the x of their left edges.
CARD_TOP = 641
CARD_SIZE = Size(77, 103)
ARMY = (
    ("archer", 118),
    ("pekka", 203),
    ("wall_wrecker", 302),
    ("barbarian_king", 390),
    ("archer_queen", 474),
    ("grand_warden", 558),
    ("overgrowth_spell", 652),
    ("rage_spell", 745),
)


def troop_card(unit: str) -> Frame:
    return data(f"troop_bar/{unit}.png")


# The dragon army of the cookbook recipe "TH12 - Fire in the Sky 3", as one scouted village
# showed it (captures/en/army/scout, 1200x750): tests/data/troop_bar/dragon/<unit>.png
# (77x103) with the x of their left edges. The siege card is the Wall Wrecker of the clan
# castle (its swap badge leads to the army's own Battle Blimp).
DRAGON_ARMY = (
    ("balloon", 123),
    ("dragon", 207),
    ("baby_dragon", 291),
    ("wall_wrecker", 391),
    ("barbarian_king", 479),
    ("minion_prince", 562),
    ("grand_warden", 647),
    ("lightning_spell", 741),
    ("rage_spell", 824),
    ("earthquake_spell", 908),
)


def dragon_card(unit: str) -> Frame:
    return data(f"troop_bar/dragon/{unit}.png")


# Cards a battle has changed (tests/data/troop_bar/states/<unit>_<state>.png, 86x140): the
# crop starts this far left of and above the place of the untouched card, because a
# selected or deployed card is drawn larger.
STATE_CARD_OFFSET = Point(4, 31)


def state_card(name: str) -> Frame:
    return data(f"troop_bar/states/{name}.png")


def put_state_card(frame: Frame, name: str | Frame, x: int) -> Frame:
    """Paste a changed card so that the place of its untouched card starts at ``x``."""
    image = state_card(name) if isinstance(name, str) else name
    put(frame, image, Point(x - STATE_CARD_OFFSET.x, CARD_TOP - STATE_CARD_OFFSET.y))
    return frame


def put_cards(frame: Frame, cards: Sequence[tuple[str | Frame, int]] = ARMY) -> Frame:
    """Paste cards (a unit name or an image, and the x of the left edge) into ``frame``."""
    for card, x in cards:
        put(frame, troop_card(card) if isinstance(card, str) else card, Point(x, CARD_TOP))
    return frame


def bar_frame(seed: int = 0, cards: Sequence[tuple[str | Frame, int]] = ARMY, **enemy) -> Frame:
    """An enemy village (``enemy_frame``) with the troop bar ``cards``."""
    return put_cards(enemy_frame(seed, **enemy), cards)
