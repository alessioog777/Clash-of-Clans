"""The dialog specs of the builder menu on crops of captured dialogs (no names).

title_c5_queen / dialog_lower_c5_queen: "Bogenschützen-Königin auf Level 49", 41 000 dark
elixir (green, over 82 000), 3d, no blue button. title_s5x17 / dialog_lower_s5x17:
"Bogenschützenturm auf Level 15", 650 000 gold, 12H, the blue "Hammer des Bauens".
title_s5x12 / dialog_lower_s5x12: the wall dialog "Mauer auf Level 11", 250 000 gold.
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
from cocbot.upgrade_layout import DIALOG_FORBIDDEN, HALL_HINT_BOX
from cocbot.upgrade_vision import COIN_SPOT, DIALOG_REASONS, dialog_verdict, template

QUEEN = "bogenschuetzen_koenigin"
TOWER = "bogenschuetzenturm"
STORE = 10_000_000


def queen():
    return rig.dialog(lower="dialog_lower_c5_queen", title="title_c5_queen")


def tower():
    return rig.dialog(lower="dialog_lower_s5x17", title="title_s5x17")


def hero(frame, **kwargs):
    args = dict(
        resource="dark_elixir",
        storage=100_000,
        name_id=QUEEN,
        level=49,
        list_price=41_000,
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
    [(queen, 49, QUEEN), (tower, 15, TOWER), (rig.dialog, 11, None)],
)
def test_the_title_gives_its_level_and_names_only_its_own_name(frame, level, own):
    title = read_title(frame())
    assert (title.level, title.reason) == (level, "")
    for name_id in (QUEEN, TOWER):
        score = name_score(title, name_id)
        assert score >= 0.99 if name_id == own else score < 0.5


def test_a_name_without_a_mask_never_fits():
    assert name_score(read_title(tower()), "kanone") == 0.0


def test_letters_left_of_the_name_make_it_another_name():
    # "Multi-Bogenschützenturm": the tower's name with more text in front of it.
    frame = tower()
    paint(frame, Region(195, 45, 30, 15), (255, 255, 255))
    assert name_score(read_title(frame), TOWER) == 0.0


def test_a_frame_without_a_title_has_no_name_band():
    title = read_title(np.full((750, 1200, 3), 60, np.uint8))
    assert title.reason and title.name_band.shape == (1, 1)


# -- hero dialog -------------------------------------------------------------------------


def test_the_queen_dialog_passes_the_hero_spec_with_the_list_price():
    assert hero(queen()) == hero(queen()).__class__(True, "", 41_000)


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"resource": "elixir"}, "resource"),
        ({"resource": "gold"}, "resource"),
        ({"name_id": "barbarenkoenig"}, "title"),
        ({"name_id": TOWER}, "title"),
        ({"level": 48}, "level"),
        ({"level": None}, "level"),
        ({"sale": False}, "sale"),
        ({"list_price": 82_000}, "price_mismatch"),
        ({"storage": 40_999}, "price_over_storage"),
        ({"storage": None}, "price_over_storage"),
    ],
)
def test_the_hero_dialog_refuses_what_differs_from_the_row(kwargs, reason):
    assert hero(queen(), **kwargs).reason == reason


def test_the_grand_warden_pays_elixir_only():
    assert hero(queen(), name_id="grosser_waechter", resource="dark_elixir").reason == "resource"


def test_any_blue_button_refuses_a_hero_dialog():
    frame = paint(queen(), DIALOG_FORBIDDEN["blue_confirm"], (219, 148, 27))
    assert hero(frame).reason == "blue_confirm"


def test_the_building_dialog_is_no_hero_dialog():
    assert hero(tower(), name_id=TOWER).reason == "title"
    assert hero(tower()).reason == "title"


# -- building dialog ---------------------------------------------------------------------


def test_the_tower_dialog_passes_the_menu_spec_beside_its_blue_hammer_button():
    verdict = building(tower())
    assert (verdict.ok, verdict.reason, verdict.price) == (True, "", 650_000)


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"name_id": QUEEN}, "title"),
        ({"name_id": "mauer"}, "title"),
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
    assert building(queen(), name_id=QUEEN, resource="dark_elixir").reason == "title"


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
    assert icon_at_coin_spot(queen()) == "dark_elixir"
    assert icon_at_coin_spot(rig.elixir_dialog()) in (None, "elixir")
    frame = paint(queen(), COIN_SPOT, (60, 200, 90))
    assert icon_at_coin_spot(frame) is None


def test_the_town_hall_spec_refuses_until_its_title_is_cut():
    frame = tower()
    verdict = building(frame, TH_SPEC, name_id="rathaus", level=15)
    assert verdict.reason == "title"
    assert TH_SPEC.looks == 3 and TH_SPEC.min_title_score >= 0.92


@pytest.mark.parametrize(
    ("spec", "allowed", "refused"),
    [
        (MENU_SPEC, (TOWER, "kanone", "squad_kaserne"), (QUEEN, "mauer", "rathaus", None)),
        (HERO_SPEC, (QUEEN, "grosser_waechter"), (TOWER, "mauer", "rathaus")),
        (TH_SPEC, ("rathaus",), (TOWER, QUEEN, "mauer")),
        (WALL_SPEC, ("mauer",), (TOWER, QUEEN, "rathaus")),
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
    "queen": queen,
    "hall13": lambda: rig.dialog(lower="dialog_lower_hall13"),
    "tower_lower": lambda: rig.dialog(lower="dialog_lower_s5x17"),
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
