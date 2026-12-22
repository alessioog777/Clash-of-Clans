"""FREE "New" rows of the builder menu: the row, the choice and the placement view.

Crops of the frames recorded by hand on 21.12. (``captures/en/more``), checked by eye, no
player name in any of them:

- ``menu/menu_m21_free``: the panel strip (x 808..1199) of 231830 menutop, the row
  "Crafting Station / i New / FREE" under "Suggested upgrades";
- ``menu/place_m21_craft``: Region(350, 482, 270, 210) of 231844 craft1, the station at
  the spot the game picked, its footprint green, the red X (439, 510) and the green
  check (529, 510) above it;
- ``menu/placed_m21_craft``: the same region of 231857 craft2, the station placed (grey
  footprint, its name banner);
- ``menu/foot_c8_green``: Region(381, 218, 260, 210) of ``captures/menu`` 214817
  c8_new_squad (the Squad Barracks at a valid spot, the check lit, a green outline);
- ``menu/foot_e12_red``: Region(463, 239, 260, 210) of ``captures/en`` 121438
  e12_new_squad (the Squad Barracks on a taken spot, the outline red, the check grey).

``red_frame`` also makes the recorded station's footprint red: it swaps the green and
red channels below the buttons (the buttons stay as they are, the check lit).
"""

from dataclasses import replace

import frames
import menu_frames as mf
import menu_rig as rig
import numpy as np
import pytest
import test_upgrade_priority as tp
from menu_rig import panel

from cocbot.geometry import Point
from cocbot.state import Screen
from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_menu_layout import Resource, RowKind
from cocbot.upgrade_menu_place import (
    GREEN,
    RED,
    UNSURE,
    confirm_point,
    footprint,
    placement_problem,
)
from cocbot.upgrade_menu_screens import Placement, find_placement
from cocbot.upgrade_menu_tap import entry_problem
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_priority import PriorityChooser

PLACE_AT = Point(350, 482)
CANCEL, CHECK = Point(439, 510), Point(529, 510)
# Rows of the crop below the buttons (their centres at crop y 28, their bottom at 51).
FOOT_ROWS = slice(56, None)


def place_frame(crop: str = "place_m21_craft", swap: bool = False):
    """The village with the crop ``crop`` at its place (``swap``: a red footprint)."""
    frame = mf.village()
    patch = frames.data(f"menu/{crop}.png").copy()
    if swap:
        patch[FOOT_ROWS] = patch[FOOT_ROWS][..., [0, 2, 1]]
    frames.put(frame, patch, PLACE_AT)
    return frame


def red_frame():
    return place_frame(swap=True)


# -- the row -------------------------------------------------------------------------------


def test_the_free_row_of_the_live_menu_is_read_new_free_and_idle():
    page = read_page(panel("menu_m21_free"))
    assert page is not None
    rows = [row for row in page.rows if row.name_id == "crafting_station"]
    assert len(rows) == 1
    (row,) = rows
    assert (row.kind, row.resource, row.price, row.count) == (RowKind.NEW, Resource.FREE, None, 1)
    assert (row.busy, row.locked, row.has_gem, row.partial) == (False, False, False, False)
    # Its name may be tapped (the "i" is kept off by the entry point); the paid "New"
    # Squad Barracks right above reads as its own row.
    assert entry_problem(row) == ""
    (paid,) = [r for r in page.rows if r.name_id == "squad_barracks"]
    assert (paid.kind, paid.resource, paid.price) == (RowKind.NEW, Resource.ELIXIR, 850_000)


# -- the choice ----------------------------------------------------------------------------


def test_with_new_free_the_free_row_comes_before_everything():
    decision = tp.choose(tp.live(), new_free=True)
    assert (decision.index, decision.item) == (3, "crafting_station")
    assert decision.reason == "priority free/crafting_station"
    # The paid "New" row stays off without new_buildings.
    assert dict(decision.rejected)[2] == "new_off"
    # Before walls first with a full storage, and before the paid "New" row.
    full = {"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 300_000}
    first = tp.choose(tp.live(full), new_free=True, walls_first_when_full=True)
    assert first.item == "crafting_station"
    assert tp.chosen(tp.live(), new_free=True, new_buildings=True) == (3, "crafting_station")


def test_the_free_row_needs_no_builder_no_resource_and_no_room_in_the_limits():
    poor = {"gold": 0, "elixir": 0, "dark_elixir": 0}
    assert tp.chosen(tp.live(poor, builders=(0, 5)), new_free=True) == (3, "crafting_station")
    limited = replace(tp.live(), buildings_allowed=False, walls_allowed=False)
    assert tp.chosen(limited, new_free=True) == (3, "crafting_station")


def test_without_new_free_or_not_proven_idle_the_free_row_is_never_chosen():
    assert dict(tp.choose(tp.live()).rejected)[3] == "free_off"
    snap = tp.live()
    rows = list(snap.rows)
    rows[3] = replace(rows[3], busy=None, locked=None)
    assert dict(tp.choose(replace(snap, rows=tuple(rows)), new_free=True).rejected)[3] == "busy"
    rows[3] = replace(snap.rows[3], price=5)
    why = dict(tp.choose(replace(snap, rows=tuple(rows)), new_free=True).rejected)[3]
    assert why == "free_not_free"
    rows[3] = replace(snap.rows[3], name="")
    why = dict(tp.choose(replace(snap, rows=tuple(rows)), new_free=True).rejected)[3]
    assert why == "not_in_game_data"


def test_only_the_allowed_free_rows_are_chosen_the_game_data_gives_gem_prices_cost_0():
    # The first Builder's Hut costs gems, B.O.B's Hut and a hero's level 1 are no free
    # buildings either: their game data cost is 0 as the Crafting Station's.
    snap = tp.live()
    for name in ("Builder's Hut", "B.O.B's Hut", "Barbarian King", "Guardian Shrine"):
        rows = list(snap.rows)
        rows[3] = replace(snap.rows[3], name=name, target_level=1)
        decision = tp.choose(replace(snap, rows=tuple(rows)), new_free=True)
        assert dict(decision.rejected)[3] == "free_not_allowed", name


def test_a_refused_free_row_leaves_the_list_to_the_other_rows_for_the_run():
    chooser = PriorityChooser(tp.table(), replace(tp.DEFAULTS, new_free=True), game_caps())
    assert chooser.choose(tp.live()).item == "crafting_station"
    chooser.refuse_free("crafting_station")
    decision = chooser.choose(tp.live())
    assert dict(decision.rejected)[3] == "free_refused"
    assert (decision.index, decision.item) == tp.chosen(tp.live())
    assert decision.item is not None


# -- the placement view --------------------------------------------------------------------


def test_the_recorded_placement_is_found_with_a_green_footprint():
    frame = place_frame()
    assert frames.shipped_classifier().classify(frame).screen is Screen.PLACEMENT
    placement = find_placement(frame)
    assert placement == Placement(CANCEL, CHECK)
    assert footprint(frame, placement) == GREEN
    assert placement_problem(frame) == (CHECK, "")
    assert confirm_point(frame) == CHECK


@pytest.mark.parametrize(
    ("crop", "at", "check", "why"),
    [
        # The Squad Barracks of 17.12. at a valid spot: its red roof beside it.
        ("foot_c8_green", Point(381, 218), Point(556, 243), ""),
        # The Squad Barracks of 18.12. on a spot taken: red footprint, grey check.
        ("foot_e12_red", Point(463, 239), None, "the footprint is red"),
    ],
)
def test_the_squad_barracks_placements_of_17_and_18_12(crop, at, check, why):
    frame = mf.village()
    frames.put(frame, frames.data(f"menu/{crop}.png"), at)
    assert frames.shipped_classifier().classify(frame).screen is Screen.PLACEMENT
    assert placement_problem(frame) == (check, why)


def test_a_red_footprint_is_never_confirmed():
    frame = red_frame()
    placement = find_placement(frame)
    assert placement == Placement(CANCEL, CHECK)
    assert footprint(frame, placement) == RED
    assert placement_problem(frame) == (None, "the footprint is red")
    assert confirm_point(frame) is None


@pytest.mark.parametrize("crop", ["grass", "grey"])
def test_no_tint_below_the_buttons_is_unsure(crop):
    frame = place_frame()
    patch = np.ascontiguousarray(frame[PLACE_AT.y + 56 : PLACE_AT.y + 210, 340:640])
    if crop == "grass":
        patch[:] = (40, 150, 110)
    else:
        patch[:] = (100, 100, 100)
    frame[PLACE_AT.y + 56 : PLACE_AT.y + 210, 340:640] = patch
    placement = find_placement(frame)
    assert placement is not None and footprint(frame, placement) == UNSURE
    assert placement_problem(frame) == (None, "the footprint is unsure")


def test_no_lit_check_or_no_placement_gives_no_point():
    assert placement_problem(mf.village()) == (None, "no placement")
    frame = place_frame()
    # The check greyed out (an invalid spot): the X alone.
    box = frame[CHECK.y - 20 : CHECK.y + 20, CHECK.x - 20 : CHECK.x + 20]
    box[:] = box.mean(axis=2, keepdims=True).astype(np.uint8)
    assert placement_problem(frame) == (None, "the green check is not lit")
    # The footprint is still read where the check would stand.
    assert footprint(frame, Placement(CANCEL, None)) == GREEN


def test_the_placed_station_shows_no_placement():
    frame = place_frame("placed_m21_craft")
    assert find_placement(frame) is None
    assert frames.shipped_classifier().classify(frame).screen is Screen.VILLAGE


def test_the_menu_panels_show_no_placement():
    for name in rig.POSITIVES[:3]:
        assert placement_problem(panel(name))[0] is None
