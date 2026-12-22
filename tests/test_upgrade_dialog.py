"""The dialog specs of the builder menu on crops of captured English dialogs (no names).

title_e05 / dialog_lower_e05: "Upgrade Barbarian King to Level 41?", 29 000 dark elixir
(green, over 58 000), a build time, no blue button. title_e03 / dialog_lower_e03:
"Upgrade Archer Tower to Level 15?", 650 000 gold, a build time, the blue "Hammer of
Building" beside the green "Confirm" (never a target). title_e08 / dialog_lower_e08: the
wall dialog "Upgrade Wall to Level 11?", 250 000 gold, "None".
"""

import frames
import numpy as np
import pytest
import upgrade_rig as rig

from cocbot.geometry import Point, Region
from cocbot.upgrade_dialog import (
    BLUE_ELSEWHERE,
    HERO_SPEC,
    MENU_SPEC,
    SPEC_REASONS,
    TH_SPEC,
    WALL_SPEC,
    check_dialog,
    icon_at_coin_spot,
    id_allowed,
)
from cocbot.upgrade_dialog_title import name_score, read_title
from cocbot.upgrade_layout import CONFIRM_AREA, CONFIRM_POINT, DIALOG_FORBIDDEN, HALL_HINT_BOX
from cocbot.upgrade_vision import (
    COIN_SPOT,
    DIALOG_REASONS,
    MAX_BLUE_SHARE,
    blue_share,
    dialog_verdict,
    template,
)

KING = "barbarian_king"
TOWER = "archer_tower"
STORE = 10_000_000


def king():
    return rig.dialog(lower="dialog_lower_e05", title="title_e05")


def tower():
    return rig.dialog(lower="dialog_lower_e03", title="title_e03")


def hero(frame, **kwargs):
    args = dict(
        resource="dark_elixir",
        storage=100_000,
        name_id=KING,
        level=41,
        list_price=29_000,
        sale=True,
    )
    return check_dialog(frame, HERO_SPEC, **{**args, **kwargs})


def building(frame, spec=MENU_SPEC, **kwargs):
    args = dict(
        resource="gold", storage=STORE, name_id=TOWER, level=15, list_price=650_000, sale=True
    )
    return check_dialog(frame, spec, **{**args, **kwargs})


def paint(frame, region, color):
    frame[region.y : region.y + region.h, region.x : region.x + region.w] = color
    return frame


# -- the title ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("frame", "level", "own"),
    [(king, 41, KING), (tower, 15, TOWER), (rig.dialog, 11, None)],
)
def test_the_title_gives_its_level_and_names_only_its_own_name(frame, level, own):
    title = read_title(frame())
    assert (title.level, title.reason) == (level, "")
    for name_id in (KING, TOWER):
        score = name_score(title, name_id)
        assert score >= 0.99 if name_id == own else score < 0.5


def test_a_name_without_a_mask_never_fits():
    assert name_score(read_title(tower()), "inferno_tower") == 0.0


def test_letters_left_of_the_name_make_it_another_name():
    # The tower's title with more text in front of "Upgrade" (it starts at x 292).
    frame = tower()
    paint(frame, Region(250, 45, 25, 15), (255, 255, 255))
    assert name_score(read_title(frame), TOWER) == 0.0


def test_a_frame_without_a_title_has_no_name_band():
    title = read_title(np.full((750, 1200, 3), 60, np.uint8))
    assert title.reason and title.name_band.shape == (1, 1)


# -- hero dialog -------------------------------------------------------------------------


def test_the_king_dialog_passes_the_hero_spec_with_the_list_price():
    assert hero(king()) == hero(king()).__class__(True, "", 29_000)


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"resource": "elixir"}, "resource"),
        ({"resource": "gold"}, "resource"),
        ({"name_id": "archer_queen"}, "title"),
        ({"name_id": TOWER}, "title"),
        ({"level": 40}, "level"),
        ({"level": None}, "level"),
        ({"sale": False}, "sale"),
        ({"list_price": 58_000}, "price_mismatch"),
        ({"storage": 28_999}, "price_over_storage"),
        ({"storage": None}, "price_over_storage"),
    ],
)
def test_the_hero_dialog_refuses_what_differs_from_the_row(kwargs, reason):
    assert hero(king(), **kwargs).reason == reason


def test_the_grand_warden_pays_elixir_only():
    assert hero(king(), name_id="grand_warden", resource="dark_elixir").reason == "resource"


def test_any_blue_button_refuses_a_hero_dialog():
    frame = paint(king(), DIALOG_FORBIDDEN["blue_confirm"], (219, 148, 27))
    assert hero(frame).reason == "blue_confirm"


def test_the_building_dialog_is_no_hero_dialog():
    assert hero(tower(), name_id=TOWER).reason == "title"
    assert hero(tower()).reason == "title"


# -- building dialog ---------------------------------------------------------------------


def test_the_tower_dialog_passes_the_menu_spec_beside_its_blue_hammer_button():
    verdict = building(tower())
    assert (verdict.ok, verdict.reason, verdict.price) == (True, "", 650_000)
    # The blue "Hammer of Building" is there, in its slot only.
    assert blue_share(tower(), DIALOG_FORBIDDEN["blue_confirm"]) >= MAX_BLUE_SHARE
    assert blue_share(tower(), BLUE_ELSEWHERE) < MAX_BLUE_SHARE
    # The one point that is tapped lies on the green confirm, off the blue slot.
    slot = DIALOG_FORBIDDEN["blue_confirm"]
    assert not slot.x <= CONFIRM_POINT.x < slot.x + slot.w
    assert CONFIRM_AREA.x <= CONFIRM_POINT.x < CONFIRM_AREA.x + CONFIRM_AREA.w


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"name_id": KING}, "title"),
        ({"name_id": "wall"}, "title"),
        ({"name_id": None}, "title"),
        ({"level": 14}, "level"),
        ({"resource": "elixir"}, "confirm_icon"),
        ({"resource": "dark_elixir"}, "confirm_icon"),
        ({"sale": False}, "sale"),
        ({"list_price": 1_300_000}, "price_mismatch"),
        ({"cost_cap": 649_999}, "price_over_cap"),
        ({"storage": 649_999}, "price_over_storage"),
    ],
)
def test_the_building_dialog_refuses_what_differs_from_the_row(kwargs, reason):
    assert building(tower(), **kwargs).reason == reason


def test_the_hero_dialog_is_no_building_dialog():
    assert building(king(), name_id=KING, resource="dark_elixir").reason == "title"


def test_blue_outside_the_hammer_slot_refuses_the_building_dialog():
    frame = paint(tower(), BLUE_ELSEWHERE, (219, 148, 27))
    assert building(frame).reason in ("time", "confirm_label", "blue_confirm")
    frame = tower()
    # Over the time's value (12H), below its label.
    frame[650:705, 985:1135] = (219, 148, 27)
    assert building(frame).reason == "blue_confirm"


def test_the_red_town_hall_hint_refuses_the_building_dialog():
    frame = paint(tower(), HALL_HINT_BOX, (40, 40, 230))
    assert building(frame).reason == "hall_required"


def test_a_gem_in_the_dialog_refuses_it():
    frame = tower()
    frames.put(frame, template("upgrade/gem_button.png").image, Point(1000, 650))
    assert building(frame).reason == "gem"


def test_the_icon_at_the_coin_spot_is_one_resource_or_none():
    assert icon_at_coin_spot(tower()) == "gold"
    assert icon_at_coin_spot(king()) == "dark_elixir"
    assert icon_at_coin_spot(rig.elixir_dialog()) in (None, "elixir")
    frame = paint(king(), COIN_SPOT, (60, 200, 90))
    assert icon_at_coin_spot(frame) is None


def test_the_town_hall_spec_refuses_until_its_title_is_cut():
    frame = tower()
    verdict = building(frame, TH_SPEC, name_id="town_hall", level=15)
    assert verdict.reason == "title"
    assert TH_SPEC.looks == 3 and TH_SPEC.min_title_score >= 0.92


@pytest.mark.parametrize(
    ("spec", "allowed", "refused"),
    [
        (MENU_SPEC, (TOWER, "cannon", "squad_barracks"), (KING, "wall", "town_hall", None)),
        (HERO_SPEC, (KING, "archer_queen", "grand_warden"), (TOWER, "wall", "town_hall")),
        (TH_SPEC, ("town_hall",), (TOWER, KING, "wall")),
        (WALL_SPEC, ("wall",), (TOWER, KING, "town_hall")),
    ],
)
def test_each_spec_names_only_its_own_kind(spec, allowed, refused):
    assert all(id_allowed(spec, name_id) for name_id in allowed)
    assert not any(id_allowed(spec, name_id) for name_id in refused)


def test_every_reason_is_listed():
    assert len(set(SPEC_REASONS)) == len(SPEC_REASONS)
    assert set(DIALOG_REASONS) <= set(SPEC_REASONS)


# -- the wall spec is the wall dialog's verdict ------------------------------------------


def _gem(frame):
    frames.put(frame, template("upgrade/gem_button.png").image, Point(1000, 650))
    return frame


def _blue(frame):
    return paint(frame, DIALOG_FORBIDDEN["blue_confirm"], (219, 148, 27))


WALL_FRAMES = {
    "wall": rig.dialog,
    "tower": tower,
    "king": king,
    "hall13": lambda: rig.dialog(lower="dialog_lower_hall13"),
    "tower_lower": lambda: rig.dialog(lower="dialog_lower_e03"),
    "gem": lambda: _gem(rig.dialog()),
    "blue": lambda: _blue(rig.dialog()),
    "elixir": rig.elixir_dialog,
}


@pytest.mark.parametrize("name", sorted(WALL_FRAMES))
@pytest.mark.parametrize("resource", ["gold", "elixir", "dark_elixir"])
@pytest.mark.parametrize(("cap", "storage"), [(1_500_000, STORE), (200_000, STORE), (10**6, 1)])
def test_the_wall_spec_gives_the_verdict_of_the_wall_dialog(name, resource, cap, storage):
    frame = WALL_FRAMES[name]()
    expected = dialog_verdict(frame, resource, cost_cap=cap, storage=storage)
    got = check_dialog(frame, WALL_SPEC, resource=resource, storage=storage, cost_cap=cap)
    assert (got.ok, got.reason, got.price) == (expected.ok, expected.reason, expected.price)
