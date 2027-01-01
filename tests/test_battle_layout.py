"""config/battle.toml and the rules of the code that no edit of it can loosen."""

import logging
import re
from pathlib import Path

import frames
import pytest

from cocbot.battle_layout import (
    BUTTON_AREAS,
    BUTTON_SCREENS,
    DEPLOY_BAND_MIN,
    EDGES,
    HUD_AREAS,
    MAP_SCREENS,
    RULES,
    Button,
    Diamond,
    card_tap_point,
    check_button,
    check_deploy_point,
    check_map_point,
    contains,
    load_battle_layout,
)
from cocbot.errors import InputError, VisionError
from cocbot.geometry import Point, Region, Size
from cocbot.scout_layout import ENEMY_BUTTON_AREAS
from cocbot.state import Screen

SIZE = frames.SIZE
SHIPPED = frames.REPO_ROOT / "config" / "battle.toml"
# Never tapped in a battle (measured on the frames of one battle): gems and offers do
# not appear there; these do.
NEVER = {
    "boost pills": Region(155, 570, 365, 45),
    # Shown above the cards of the deployed heroes, two icons each.
    "equipment icons": Region(392, 578, 241, 37),
    "countdown and battle clock": Region(530, 10, 140, 55),
    "fast forward": Region(1120, 395, 70, 72),
    "damage panel": Region(1015, 545, 175, 65),
    "next": ENEMY_BUTTON_AREAS[SIZE]["next"],
    "end battle or surrender": ENEMY_BUTTON_AREAS[SIZE]["end_battle"],
    "troop bar": Region(100, 641, 1000, 103),
    "reward cards": Region(228, 230, 750, 325),
}


@pytest.fixture(scope="module")
def layout():
    result = load_battle_layout(SHIPPED, SIZE)
    assert result is not None
    return result


def edited(tmp_path: Path, old: str, new: str, count: int = 1) -> Path:
    text = SHIPPED.read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "battle.toml"
    path.write_text(text.replace(old, new, count), encoding="utf-8")
    return path


def test_the_shipped_file(layout):
    assert layout.size == SIZE
    assert (layout.map.left, layout.map.right, layout.map.top) == (
        Point(85, 355),
        Point(1135, 355),
        Point(600, 0),
    )
    assert (layout.inner_left, layout.inner_right) == (Point(165, 355), Point(1035, 355))
    assert tuple(layout.deploy) == EDGES
    assert layout.deploy["sw"].points == (
        Point(271, 464),
        Point(183, 398),
        Point(227, 431),
        Point(315, 497),
        Point(358, 529),
        Point(250, 448),
        Point(293, 481),
    )
    # The game took every point of each edge in a live battle, with no tap without effect.
    assert [edge.verified for edge in layout.deploy.values()] == [True, True, True, True]
    assert layout.spells[:2] == (Point(600, 335), Point(520, 375)) and len(layout.spells) == 5
    assert (layout.card_inset, layout.card_y) == (38, 668)
    assert tuple(layout.buttons) == tuple(BUTTON_SCREENS)
    assert layout.buttons["go_home"].tap == Point(601, 645)
    assert set(RULES[SIZE].hud) <= set(layout.hud)


def test_the_other_edges_mirror_the_south_west(layout):
    sw = layout.deploy["sw"].points
    assert layout.deploy["se"].points == tuple(Point(1200 - p.x, p.y) for p in sw)
    assert layout.deploy["nw"].points == tuple(Point(p.x, 710 - p.y) for p in sw)
    assert layout.deploy["ne"].points == tuple(Point(1200 - p.x, 710 - p.y) for p in sw)


def test_no_point_of_the_file_lies_on_something_that_is_never_tapped(layout):
    points = [p for edge in layout.deploy.values() for p in edge.points] + list(layout.spells)
    for point in points:
        check_map_point(point, SIZE)
        assert point.y < 620
        for name, region in NEVER.items():
            if name != "reward cards":  # they exist only on a screen that is no map screen
                assert not contains(region, point), name
    assert Screen.REWARD_POPUP not in MAP_SCREENS
    assert MAP_SCREENS == {Screen.SCOUT, Screen.BATTLE, Screen.BATTLE_ACTIVE}


SPELLS = "points = [[600, 335], [520, 375], [385, 415], [430, 350], [500, 440]]"


@pytest.mark.parametrize("name", [name for name in NEVER if name != "reward cards"])
def test_the_code_knows_every_hud_area_itself(name):
    region = NEVER[name]
    corners = [
        Point(region.x, region.y),
        Point(region.x + region.w - 1, region.y),
        Point(region.x, region.y + region.h - 1),
        Point(region.x + region.w - 1, region.y + region.h - 1),
        region.center(),
    ]
    for point in corners:
        with pytest.raises(InputError):
            check_map_point(point, SIZE)
    assert HUD_AREAS[SIZE] == RULES[SIZE].hud


@pytest.mark.parametrize(
    "point", [Point(0, 0), Point(100, 200), Point(1150, 500), Point(600, 745), Point(1200, 355)]
)
def test_a_point_outside_the_map_is_no_map_point(point):
    with pytest.raises(InputError):
        check_map_point(point, SIZE)


def test_map_points_need_integers_and_a_known_frame_size():
    with pytest.raises(InputError, match="integers"):
        check_map_point(Point(600.0, 335), SIZE)
    with pytest.raises(InputError, match="no battle geometry"):
        check_map_point(Point(600, 335), Size(1280, 720))
    check_map_point(Point(600, 335), SIZE)


def test_a_deploy_point_belongs_to_the_outer_band_of_its_side(layout):
    for edge in layout.deploy.values():
        for point in edge.points:
            check_deploy_point(point, edge.name, SIZE)
            assert DEPLOY_BAND_MIN <= layout.map.distance(point) <= 1
    with pytest.raises(InputError, match="not on the se side"):
        check_deploy_point(Point(271, 464), "se", SIZE)
    with pytest.raises(InputError, match="too far inside"):
        check_deploy_point(Point(520, 400), "sw", SIZE)
    with pytest.raises(InputError, match="outside the map"):
        check_deploy_point(Point(150, 450), "sw", SIZE)
    with pytest.raises(InputError, match="edge must be one of"):
        check_deploy_point(Point(271, 464), "south", SIZE)


def test_a_smaller_map_in_the_file_does_not_move_the_edge_inwards(tmp_path):
    # The band and the side of a deploy point are those of the map of the code.
    small = (Point(330, 355), Point(870, 355), Point(600, 170))
    inside = Point(480, 440)  # 0.90 of the small map, 0.47 of the real one
    assert Diamond(*small).distance(inside) == pytest.approx(0.904, abs=0.001)
    with pytest.raises(InputError, match="too far inside"):
        check_deploy_point(inside, "sw", SIZE, Diamond(*small))
    # A map whose middle is elsewhere does not turn the south-west into the south-east.
    shifted = Diamond(Point(85, 355), Point(600, 355), Point(250, 100))
    with pytest.raises(InputError, match="not on the se side"):
        check_deploy_point(Point(271, 464), "se", SIZE, shifted)
    text = SHIPPED.read_text(encoding="utf-8")
    for old, new in [
        ("left = [85, 355]", "left = [330, 355]"),
        ("right = [1135, 355]", "right = [870, 355]"),
        ("top = [600, 0]", "top = [600, 170]"),
        ("inner_left = [165, 355]", "inner_left = [400, 355]"),
        ("inner_right = [1035, 355]", "inner_right = [800, 355]"),
        (
            "points = [[271, 464], [183, 398], [227, 431], [315, 497], [358, 529], "
            "[250, 448], [293, 481]]",
            "points = [[480, 440], [470, 430]]",
        ),
    ]:
        assert old in text
        text = text.replace(old, new)
    path = tmp_path / "battle.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(VisionError, match="too far inside"):
        load_battle_layout(path, SIZE)


def test_a_card_is_tapped_on_itself_inside_the_bar(layout):
    bar = frames.shipped_troop_bar_layout()
    assert RULES[SIZE].troop_bar == bar.band
    for _unit, x in frames.ARMY:
        card = Region(x, 641, 77, 103)
        point = card_tap_point(layout, card)
        assert point == Point(x + 38, 668)
        assert contains(card, point)
    for card in (Region(40, 641, 77, 103), Region(1080, 641, 77, 103), Region(300, 500, 77, 103)):
        with pytest.raises(InputError):
            card_tap_point(layout, card)


def test_every_button_belongs_to_one_screen_and_one_area(layout):
    assert dict(BUTTON_SCREENS) == {
        "go_home": Screen.BATTLE_RESULT,
        "notification_close": Screen.NOTIFICATION_POPUP,
        "star_bonus_claim": Screen.STAR_BONUS,
        "chest": Screen.BONUS_CHEST,
        "chest_continue": Screen.CHEST_REWARD,
        "card_pack": Screen.CARD_PACK,
    }
    for name, button in layout.buttons.items():
        assert button.screen is BUTTON_SCREENS[name]
        assert contains(BUTTON_AREAS[SIZE][name], button.tap)
        check_button(button, SIZE)
    # The window that asks for notifications: only its X is a button. Its two answers
    # (orange 392..560, green 626..796, both y 470..540) are in no area.
    for point in (Point(476, 505), Point(711, 505)):
        assert not any(contains(area, point) for area in BUTTON_AREAS[SIZE].values())


def test_a_button_cannot_be_moved_out_of_its_area():
    area = BUTTON_AREAS[SIZE]["go_home"]
    with pytest.raises(InputError, match="outside the area"):
        check_button(
            Button("go_home", Screen.BATTLE_RESULT, Point(795, 648), Region(750, 610, 91, 73)), SIZE
        )
    with pytest.raises(InputError, match="outside its rect"):
        check_button(
            Button("go_home", Screen.BATTLE_RESULT, Point(601, 645), Region(0, 0, 9, 9)), SIZE
        )
    with pytest.raises(InputError, match="no area"):
        check_button(Button("surrender", Screen.BATTLE_ACTIVE, Point(80, 590), area), SIZE)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("[271, 464]", "[550, 400]", "too far inside"),
        ("[271, 464]", "[80, 590]", "outside the map"),
        ("[271, 464]", "[500, 600]", "HUD area"),
        ("[271, 464]", "[929, 464]", "not on the sw side"),
        # The point of the earlier file that the game refused on a village built out to
        # its edge, and one on the edge of the map.
        ("[271, 464]", "[290, 450]", "too close to the buildings"),
        ("[271, 464]", "[125, 370]", "too close to the edge of the map"),
        ("[271, 464], [183, 398]", "[271, 464], [271, 464]", "listed twice"),
        (
            SPELLS,
            "points = [[1150, 430]]",
            "outside the map",
        ),
        (
            SPELLS,
            "points = [[500, 600]]",
            "HUD area",
        ),
        (
            SPELLS,
            "points = [[600, 680]]",
            "HUD area",
        ),
        # The sixth equipment icon and the battle clock.
        (
            SPELLS,
            "points = [[600, 598]]",
            "HUD area",
        ),
        (
            SPELLS,
            "points = [[600, 40]]",
            "HUD area",
        ),
        (
            SPELLS,
            "points = []",
            "needs 1 to",
        ),
        ("tap = [601, 645]", "tap = [800, 648]", "outside its rect"),
        (
            "tap = [867, 201]\nrect = [848, 183, 38, 37]",
            "tap = [711, 505]\nrect = [626, 470, 170, 70]",
            "outside the area",
        ),
        ("tap_y = 668", "tap_y = 600", "tap_y"),
        ("tap_inset = 38", "tap_inset = 90", "tap_inset"),
        ("left = [85, 355]", "left = [40, 355]", "larger than the map"),
        ("top = [600, 0]", "top = [600, 400]", "below the top corner"),
        ('edge = "ne"', 'edge = "sw"', "once"),
        ("verified = true", 'verified = "yes"', "true or false"),
        ('name = "chest"', 'name = "shop"', "name must be one of"),
        ("[cards]", "[cards]\nextra = 1", "unknown key"),
    ],
)
def test_an_unsafe_or_broken_file_is_rejected(tmp_path, old, new, message):
    with pytest.raises(VisionError, match=re.escape(message)):
        load_battle_layout(edited(tmp_path, old, new), SIZE)


def test_an_edge_can_be_marked_as_not_verified(tmp_path):
    path = edited(tmp_path, 'edge = "nw"\nverified = true', 'edge = "nw"\nverified = false')
    layout = load_battle_layout(path, SIZE)
    assert {edge: side.verified for edge, side in layout.deploy.items()} == {
        "sw": True,
        "se": True,
        "nw": False,
        "ne": True,
    }


def test_a_missing_part_is_rejected(tmp_path):
    text = SHIPPED.read_text(encoding="utf-8")
    start = text.index("# What the chest held")
    path = tmp_path / "battle.toml"
    path.write_text(text[:start], encoding="utf-8")
    with pytest.raises(VisionError, match="'chest_continue' is missing"):
        load_battle_layout(path, SIZE)
    start = text.index('[[deploy]]\nedge = "ne"')
    end = text.index("# Points on which a spell")
    path.write_text(text[:start] + text[end:], encoding="utf-8")
    with pytest.raises(VisionError, match="every edge"):
        load_battle_layout(path, SIZE)
    with pytest.raises(VisionError, match="cannot read"):
        load_battle_layout(tmp_path / "none.toml", SIZE)


def test_the_file_can_add_hud_areas_but_not_remove_one(tmp_path, layout):
    emptied = edited(tmp_path, "[150, 560, 500, 60],", "")
    assert load_battle_layout(emptied, SIZE).hud == layout.hud
    with pytest.raises(VisionError, match="HUD area"):
        load_battle_layout(
            edited(tmp_path, "forbidden = [", "forbidden = [\n  [170, 385, 30, 30],"), SIZE
        )


def test_another_frame_size_gets_no_layout(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="cocbot.battle"):
        assert load_battle_layout(SHIPPED, Size(1280, 720)) is None
        other = edited(tmp_path, "frame_size = [1200, 750]", "frame_size = [1280, 720]")
        assert load_battle_layout(other, Size(1280, 720)) is None
    assert len(caplog.records) == 2
    assert all("is not used" in record.getMessage() for record in caplog.records)
