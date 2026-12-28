"""The scout layout file: buttons, forbidden regions, loot rows; and the new screens."""

from pathlib import Path

import frames
import numpy as np
import pytest

from cocbot.errors import ScoutError, VisionError
from cocbot.geometry import Point, Region, Size
from cocbot.scout_layout import (
    BUTTON_NAMES,
    BUTTON_SCREENS,
    ENEMY_BUTTON_AREAS,
    ENEMY_SCREENS,
    Button,
    check_button,
    contains,
    load_scout_layout,
)
from cocbot.state import Screen
from cocbot.vision import TEMPLATES_DIR

SCOUT_TOML = frames.REPO_ROOT / "config" / "scout.toml"
TROOP_BAR = Region(0, 630, 1200, 120)


def load_text(tmp_path: Path, text: str, size: Size = frames.SIZE):
    path = tmp_path / "scout.toml"
    path.write_text(text, encoding="utf-8")
    return load_scout_layout(path, TEMPLATES_DIR, size)


@pytest.fixture
def text() -> str:
    return SCOUT_TOML.read_text(encoding="utf-8")


def test_the_shipped_layout_has_exactly_the_five_buttons():
    layout = frames.shipped_scout_layout()
    assert tuple(layout.buttons) == BUTTON_NAMES
    assert {name: button.tap for name, button in layout.buttons.items()} == {
        "attack": Point(72, 678),
        "find_match": Point(170, 525),
        "start_search": Point(1015, 613),
        "next": Point(1100, 570),
        "end_battle": Point(80, 590),
    }
    for name, button in layout.buttons.items():
        assert button.screens == BUTTON_SCREENS[name]
        assert contains(button.rect, button.tap)
        check_button(button, layout.forbidden, layout.size)


def test_the_buttons_of_the_way_to_the_search_do_not_exist_on_an_enemy_village():
    for name in ("attack", "find_match", "start_search"):
        assert not BUTTON_SCREENS[name] & ENEMY_SCREENS
    assert BUTTON_SCREENS["next"] == {Screen.SCOUT}
    assert BUTTON_SCREENS["end_battle"] == {Screen.SCOUT, Screen.BATTLE}


def test_on_an_enemy_village_only_the_two_buttons_are_outside_the_forbidden_regions():
    layout = frames.shipped_scout_layout()
    allowed = [layout.buttons["next"].rect, layout.buttons["end_battle"].rect]
    free = 0
    for y in range(0, frames.SIZE.height, 2):
        for x in range(0, frames.SIZE.width, 2):
            point = Point(x, y)
            if any(contains(region, point) for region in layout.forbidden):
                continue
            free += 1
            # A free point is on a button or within 16 pixels of one.
            assert any(
                rect.x - 16 <= x < rect.x + rect.w + 16 and rect.y - 16 <= y < rect.y + rect.h + 16
                for rect in allowed
            ), point
            assert not contains(TROOP_BAR, point)
    assert free > 0


@pytest.mark.parametrize(
    "point", [Point(600, 300), Point(300, 590), Point(432, 590), Point(160, 690), Point(1100, 700)]
)
def test_map_boost_pills_and_troop_bar_are_forbidden(point):
    layout = frames.shipped_scout_layout()
    assert any(contains(region, point) for region in layout.forbidden)
    for name in ("next", "end_battle"):
        forged = Button(name, BUTTON_SCREENS[name], point, Region(0, 0, 1200, 750))
        with pytest.raises(ScoutError, match="forbidden region"):
            check_button(forged, layout.forbidden, layout.size)


def test_check_button_rejects_a_tap_outside_the_button():
    layout = frames.shipped_scout_layout()
    button = layout.buttons["attack"]
    forged = Button("attack", button.screens, Point(300, 300), button.rect)
    with pytest.raises(ScoutError, match="outside its rect"):
        check_button(forged, layout.forbidden, layout.size)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("tap = [1100, 570]", "tap = [1100, 400]", "outside its rect"),
        (
            "tap = [1100, 570]\nrect = [1012, 528, 178, 85]",
            "tap = [1100, 400]\nrect = [1012, 300, 178, 313]",
            "forbidden region",
        ),
        (
            "tap = [80, 590]\nrect = [16, 570, 129, 43]",
            "tap = [80, 690]\nrect = [16, 570, 129, 143]",
            "forbidden region",
        ),
        ("tap = [72, 678]", "tap = [72, 600]", "outside its rect"),
        ("tap = [72, 678]", "tap = [72.5, 678]", "two integers"),
        ('name = "next"', 'name = "deploy"', "name must be one of"),
        ('name = "next"', 'name = "attack"', "duplicate button 'attack'"),
        ("rect = [16, 570, 129, 43]", "rect = [16, 570, 129, 300]", "outside the 1200x750"),
        ("tap = [80, 590]\n", 'tap = [80, 590]\nscreens = ["village"]\n', "unknown key 'screens'"),
        ("[0, 620, 1200, 130],", "[0, 620, 1300, 130],", "forbidden\\[3\\]"),
        ('name = "gold"', 'name = "gems"', "name must be one of gold"),
        ("tint = [205, 252, 255]", "tint = [20, 252, 255]", "at least 128"),
        ("max_left_slack = 10", "max_left_slack = 100", "max_left_slack"),
        ('digits_dir = "digits"', 'digits_dir = "../digits"', "leaves the templates directory"),
        ("icon_tolerance = 30", "", "missing key 'icon_tolerance'"),
        ("tint = [102, 255, 255]", "tint = [90, 255, 255]", "boost tint.*at least 96"),
        ("min_score = 0.65", "min_score = 0.4", "boost min_score.*at least 0.5"),
        ("min_score = 0.65", "min_score = 1.5", "boost min_score"),
        ("min_score = 0.65\n", "min_score = 0.65\nwidth = 3\n", "unknown key 'width'"),
        ('"loot/boost_cake.png"', '"../loot/boost_cake.png"', "leaves the templates directory"),
        ('"loot/boost_cake.png"', '"loot/none.png"', "cannot read template"),
        ('templates = ["loot/boost_cake.png", ', 'templates = "a" #', "templates: must be a list"),
        ('"loot/boost_cake.png"', '"village/build_hammer.png"', "larger than the band"),
    ],
)
def test_an_invalid_layout_is_rejected(tmp_path, text, old, new, message):
    assert old in text
    with pytest.raises(VisionError, match=message):
        load_text(tmp_path, text.replace(old, new, 1))


NEXT_BUTTON = "tap = [1100, 570]\nrect = [1012, 528, 178, 85]"
END_BUTTON = "tap = [80, 590]\nrect = [16, 570, 129, 43]"
WHOLE_FRAME = "rect = [0, 0, 1200, 750]"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (NEXT_BUTTON, f"tap = [600, 300]\n{WHOLE_FRAME}"),
        (NEXT_BUTTON, f"tap = [80, 590]\n{WHOLE_FRAME}"),
        (END_BUTTON, f"tap = [300, 690]\n{WHOLE_FRAME}"),
    ],
)
def test_a_file_cannot_move_an_enemy_button_by_shrinking_its_own_forbidden_regions(
    tmp_path, text, old, new
):
    # Buttons, rects and forbidden regions come from the same file: the areas of the two
    # enemy-village buttons are fixed in the code.
    start, end = text.index("forbidden = ["), text.index("[loot]")
    forged = text[:start] + "forbidden = [[0, 0, 1, 1]]\n\n" + text[end:]
    assert old in forged
    with pytest.raises(VisionError, match="outside the area of that button"):
        load_text(tmp_path, forged.replace(old, new, 1))
    # The same file with the buttons where they are is still a valid layout.
    assert load_text(tmp_path, forged) is not None


def test_the_enemy_button_areas_of_the_code_match_the_shipped_layout():
    layout = frames.shipped_scout_layout()
    areas = ENEMY_BUTTON_AREAS[frames.SIZE]
    enemy_buttons = {name for name, screens in BUTTON_SCREENS.items() if screens & ENEMY_SCREENS}
    assert set(areas) == enemy_buttons
    for name, area in areas.items():
        assert layout.buttons[name].rect == area
        # No corner of an area lies in a forbidden region of the shipped file.
        corners = [
            Point(area.x, area.y),
            Point(area.x + area.w - 1, area.y),
            Point(area.x, area.y + area.h - 1),
            Point(area.x + area.w - 1, area.y + area.h - 1),
        ]
        assert not any(contains(region, c) for region in layout.forbidden for c in corners)


def test_a_layout_without_forbidden_regions_is_rejected(tmp_path, text):
    start, end = text.index("forbidden = ["), text.index("[loot]")
    with pytest.raises(VisionError, match="needs at least one region"):
        load_text(tmp_path, text[:start] + "forbidden = []\n\n" + text[end:])


def test_a_missing_button_is_rejected(tmp_path, text):
    start = text.index("# Enemy village: the red button")
    with pytest.raises(VisionError, match="button 'end_battle' is missing"):
        load_text(tmp_path, text[:start] + text[text.index("[enemy]") :])


def test_another_frame_size_gets_no_layout(tmp_path, text, caplog):
    assert load_text(tmp_path, text, Size(1280, 720)) is None
    assert "is not used" in caplog.text


def test_a_layout_without_the_boost_reads_without_it(tmp_path, text):
    start = text.index("[loot.boost]")
    end = text.index("tint = [102, 255, 255]") + len("tint = [102, 255, 255]")
    layout = load_text(tmp_path, text[:start] + text[end:])
    assert layout is not None
    assert layout.loot.boost is None


def test_the_loot_rows_of_the_shipped_layout():
    loot = frames.shipped_scout_layout().loot
    assert [row.name for row in loot.rows] == ["gold", "elixir", "dark_elixir"]
    assert {row.name: row.region for row in loot.rows} == frames.LOOT_REGIONS
    assert {row.name: (row.icon_probe, row.icon_color) for row in loot.rows} == frames.LOOT_ICONS
    assert {row.name: row.tint for row in loot.rows} == frames.LOOT_TINTS


# --- the screens of the attack search in config/screens.toml ---


@pytest.mark.parametrize(
    ("frame", "screen"),
    [
        (frames.attack_menu_frame(2), Screen.ATTACK_MENU),
        (frames.army_window_frame(2), Screen.ARMY_WINDOW),
        (frames.clouds_frame(2), Screen.ATTACK_SEARCH),
        (frames.clouds_frame(2, white=0.95), Screen.ATTACK_SEARCH),
        (frames.enemy_frame(2), Screen.SCOUT),
        (frames.enemy_frame(2, battle=True), Screen.BATTLE),
        (frames.enemy_frame(4, frames.enemy_strips("e5")), Screen.SCOUT),
        # The tutorial hint of the first visit dims the menu: nothing is tapped then.
        (frames.attack_menu_frame(2, dim=0.55), Screen.UNKNOWN),
        # Clouds that fade in or out.
        (frames.clouds_frame(2, white=0.8), Screen.UNKNOWN),
        (frames.village_frame(2), Screen.VILLAGE),
        (frames.popup_frame(2), Screen.POPUP),
        (frames.dialog_frame(2), Screen.DISCONNECTED),
        # A dialog of that shape with another title: a plain dialog, never tapped.
        (frames.dialog_frame(2, title=False), Screen.SYSTEM_DIALOG),
        (frames.loading_frame(2), Screen.LOADING),
    ],
)
def test_the_shipped_definitions_classify(frame, screen):
    assert frames.shipped_classifier().classify(frame).screen is screen


@pytest.mark.parametrize("value", [255, 235, 215, 128])
def test_a_blank_frame_is_no_screen(value):
    # A window that is not drawn yet is one flat colour; white used to pass for the clouds.
    blank = np.full((frames.SIZE.height, frames.SIZE.width, 3), value, np.uint8)
    result = frames.shipped_classifier().classify(blank)
    assert result.screen is Screen.UNKNOWN and result.details == ()
    blank[::7, ::5] = value - 1
    assert frames.shipped_classifier().classify(blank).screen is Screen.UNKNOWN


def test_the_army_window_wins_over_a_popup_with_the_same_close_button():
    frame = frames.popup_frame(2)
    frames.put(frame, frames.template("attack/army_swords.png"), frames.ARMY_SWORDS_AT)
    frames.put(frame, frames.template("attack/army_close_x.png"), frames.ARMY_X_AT)
    result = frames.shipped_classifier().classify(frame)
    assert result.screen is Screen.ARMY_WINDOW
    assert result.tap is None


def test_a_dialog_over_an_enemy_village_wins():
    frame = frames.enemy_frame(2)
    frames.put(frame, frames.data(frames.INACTIVITY_DIALOG), frames.DIALOG_AT)
    assert frames.shipped_classifier().classify(frame).screen is Screen.DISCONNECTED
    region = frames.DIALOG_TITLE
    frame[region.y : region.y + region.h, region.x : region.x + region.w] = frames.DIALOG_FILL
    assert frames.shipped_classifier().classify(frame).screen is Screen.SYSTEM_DIALOG


def test_an_enemy_village_without_the_end_button_is_unknown():
    frame = frames.enemy_frame(2)
    at = frames.END_BATTLE_AT
    frame[at.y : at.y + 34, at.x : at.x + 120] = frames.texture(9)[:34, :120]
    assert frames.shipped_classifier().classify(frame).screen is Screen.UNKNOWN


def test_no_attack_screen_has_a_tap_of_its_own():
    # Only the scout routine taps on them, through its own buttons.
    for frame in (
        frames.attack_menu_frame(),
        frames.army_window_frame(),
        frames.clouds_frame(),
        frames.enemy_frame(),
        frames.enemy_frame(battle=True),
    ):
        assert frames.shipped_classifier().classify(frame).tap is None
