"""``[edge_points] step_out`` where the red line lies far outside the fixed points, and taps
that are taken late.

The battle h817 of 26.12.2026: the line lay 2.0 to 3.1 tiles outside six of the seven points
of the south-west, on ground the fixed map does not know. Nearly the whole army went to sw2."""

from dataclasses import replace

import pytest
from attack_rig import shipped_attack_layout
from test_dragon_balloons import SelectedBalloonSim
from test_edge_anchor import fight, logs, lost_taps, places_used, whole_army_out  # noqa: F401

from cocbot.attack import AttackStatus
from cocbot.attack_cards import units_gone, went_out
from cocbot.battle_layout import (
    MAX_STEPS,
    check_map_point,
    check_moved_point,
    contains,
    step_place,
)
from cocbot.errors import InputError
from cocbot.geometry import Point, Region
from cocbot.scaled import reading_wide
from cocbot.troop_bar import CardState, Slot, SlotKind

BATTLE = shipped_attack_layout().battle
SW = BATTLE.deploy["sw"].points
STEP = 0.93  # of a tile, along x and y together
FAR = {1: 3.1, 2: 0.5, 3: 2.05, 4: 3.1, 5: 2.05, 6: 2.15, 7: 3.05}


class Line:
    """The points of a side the game refuses, by how many tiles outside each the line lies."""

    def __init__(self, tiles, edge="sw"):
        self.places = {
            step_place(edge, home, steps): tiles[number] - steps * STEP
            for number, home in enumerate(BATTLE.deploy[edge].points, start=1)
            for steps in range(MAX_STEPS + 1)
        }

    def __contains__(self, point):
        return self.places.get(point, 0) > 0.87


def side(tiles):
    return dict.fromkeys(range(1, 8), tiles)


def test_a_side_with_the_line_far_out_is_played_on_all_its_points(config, clock):
    sim = SelectedBalloonSim(clock)
    sim.red_points = Line(FAR)
    result = fight(config, sim, clock, step_out="use")
    assert result.status is AttackStatus.DONE and whole_army_out(sim)
    assert len(places_used(sim)) == 7 and len(lost_taps(sim)) <= 6
    used = [point for unit, point in sim.deployed if not unit.endswith("_spell")]
    assert max(used.count(point) for point in used) <= len(used) / 3


def test_with_no_troop_out_yet_the_first_side_is_kept(config, clock):
    sim = SelectedBalloonSim(clock)
    sim.red_points = Line(side(3.05))
    result = fight(config, sim, clock, step_out="use")
    assert result.report.side == "sw" and len(lost_taps(sim)) == MAX_STEPS
    assert places_used(sim) == {step_place("sw", home, MAX_STEPS) for home in SW}


def test_a_side_out_of_reach_costs_few_taps_before_the_next(config, clock):
    sim = SelectedBalloonSim(clock)
    sim.red_points = Line(side(9))
    result = fight(config, sim, clock, step_out="use")
    # One point on every place, a second one at home.
    assert result.report.side == "se" and len(lost_taps(sim)) == MAX_STEPS + 2


def test_no_step_goes_under_a_button_of_a_16_9_screen(config, clock):
    """sw5: its third step lies under the red button there, and a refused tap ends the plan."""
    covered = step_place("sw", SW[4], MAX_STEPS)
    with reading_wide():
        with pytest.raises(InputError, match="under a button"):
            check_moved_point(covered, "sw", 5, BATTLE)
        sim = SelectedBalloonSim(clock)
        sim.red_points = Line(side(3.05))
        result = fight(config, sim, clock, step_out="use")
    assert result.status is AttackStatus.DONE and whole_army_out(sim)
    assert covered not in [*places_used(sim), *lost_taps(sim)]


@pytest.mark.parametrize("lag_s", [2.5, 3.0, 4.0])
def test_a_tap_that_is_taken_late_moves_no_point_and_is_counted(config, clock, lag_s):
    sim = SelectedBalloonSim(clock)
    deploy, usual, late = sim._map_tap, sim.lag_s, []

    def tap(point):
        # The first Dragon: the bar shows it only after a while.
        sim.lag_s = lag_s if len(sim.deployed) == 0 else usual
        if sim.lag_s == lag_s:
            late.append(point)
        deploy(point)

    sim._map_tap = tap
    result = fight(config, sim, clock, step_out="use")
    assert late == [SW[1]] and result.report.wasted == ["deploy dragon sw2"]
    out = [unit for unit, _ in sim.deployed]
    assert result.report.deployed["dragon"] == out.count("dragon") == 11
    assert places_used(sim) - set(SW) <= {step_place("sw", SW[1], 1)}
    assert whole_army_out(sim)


def card(count, state=CardState.SELECTED):
    return Slot(1, Region(207, 641, 77, 103), SlotKind.TROOP, "dragon", count, state)


def test_two_taps_that_show_together_are_two_units():
    assert units_gone(6, card(4), 2) == 2 and went_out(6, late=1)(card(4))
    assert units_gone(2, card(None, CardState.EMPTY), 2) == 2
    # Without a tap before it, and further down than there were taps, it is a misread count.
    assert not went_out(6)(card(4)) and not went_out(11, late=1)(card(1))
    assert units_gone(6, card(6), 2) == units_gone(None, card(4), 2) == units_gone(6, None, 2) == 0


def test_every_step_is_allowed_and_clear_of_the_displays_and_no_other_place_is():
    outside = 0
    for edge, deploy in BATTLE.deploy.items():
        for number, home in enumerate(deploy.points, start=1):
            for steps in range(1, MAX_STEPS + 1):
                place = step_place(edge, home, steps)
                check_moved_point(place, edge, number, BATTLE)
                assert not any(contains(area, place) for area in BATTLE.hud)
                try:
                    check_map_point(place, BATTLE.size, BATTLE.map, BATTLE.hud)
                except InputError:
                    outside += 1
                    beside = Point(place.x, place.y + (3 if home.y > 355 else -3))
                    with pytest.raises(InputError):
                        check_moved_point(beside, edge, number, BATTLE)
    assert outside
    with pytest.raises(InputError, match="outside the map"):
        check_moved_point(step_place("sw", SW[3], MAX_STEPS + 1), "sw", 4, BATTLE)
    place = step_place("sw", SW[3], MAX_STEPS)
    covered = replace(BATTLE, hud=(Region(place.x - 5, place.y - 5, 10, 10),))
    with pytest.raises(InputError, match="HUD"):
        check_moved_point(place, "sw", 4, covered)
