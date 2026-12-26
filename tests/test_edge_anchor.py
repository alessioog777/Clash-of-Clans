"""``[edge_points] anchor`` and ``step_out``: a base built out to the edge of the map.

The battle of 24.12.2026 06:55: its fixed points lay a quarter tile inside the field, the red
line one tile outside it. The game took troops on sw2 alone, where the line has a notch."""

import logging
import math
import threading
from dataclasses import replace
from types import SimpleNamespace

import enemy_frames as ef
import outline_frames as of
import pytest
from attack_rig import quick_classifier, shipped_attack_layout
from frames import shipped_scout_layout
from test_dragon_balloons import SelectedBalloonSim

from cocbot import attack_cli, enemy_edge, farm
from cocbot.attack import Attack, AttackStatus
from cocbot.attack_battle import Battle
from cocbot.attack_edge import MAX_LOST, STEP_OUT, EdgeOut
from cocbot.battle_layout import check_map_point, contains
from cocbot.config import _Section
from cocbot.enemy_edge import depth, edge_finder, find_anchors
from cocbot.enemy_map import EnemyMap
from cocbot.errors import ConfigError, InputError
from cocbot.gaps_config import EdgePointsConfig, parse_edge_points
from cocbot.geometry import Point

LAYOUT = shipped_attack_layout()
BATTLE = LAYOUT.battle
SW = BATTLE.deploy["sw"].points
CASE = EnemyMap(1.0545, 595.9, 23.7)
ANCHOR = EdgePointsConfig("off", anchor="use")


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


class Refused:
    """The points the game refuses on that base: more than 0.9 tiles from free ground."""

    def __init__(self, enemy_map=CASE, notch=4):
        self.map, self.notch = enemy_map, notch

    def __contains__(self, point):
        tx, ty = self.map.to_tile(point.x, point.y)
        to_line = max(min(45 - ty, 45 - tx, ty + 1, tx + 1), 0)
        to_notch = math.hypot(max(tx - self.notch, 0), max(44 - ty, 0))
        return min(to_line, to_notch) > 0.9


def test_the_model_refuses_what_the_game_refused():
    assert [n for n, p in enumerate(SW, start=1) if p not in Refused()] == [2]


def test_the_points_of_that_base_go_out_to_ground_the_game_takes():
    moves = find_anchors(CASE, BATTLE)
    assert [moves["sw", n] for n in range(1, 8)] == [
        Point(262, 471),
        Point(174, 405),
        Point(218, 438),
        Point(306, 504),
        Point(349, 536),
        Point(241, 455),
        Point(285, 487),
    ]
    assert not any(p in Refused(notch=-9) for (edge, _), p in moves.items() if edge == "sw")
    # "nw" and "ne" lie further out in this view and stay.
    assert {edge for edge, _ in moves} == {"sw", "se"}


def test_points_at_the_edge_or_further_out_stay():
    assert find_anchors(ef.PLAIN, BATTLE) == {}
    for lower in range(0, 60, 2):
        enemy_map = EnemyMap(1.0545, 595.9, lower)
        moves = find_anchors(enemy_map, BATTLE)
        for edge, side in BATTLE.deploy.items():
            for number, point in enumerate(side.points, start=1):
                new = moves.get((edge, number))
                if depth(enemy_map, edge, point) >= 44.35:
                    assert new is None
                elif new is not None:
                    before = depth(enemy_map, edge, point)
                    assert min(44.2, before + 0.4) < depth(enemy_map, edge, new) < 44.75
                    # Straight out: the place along the side is kept.
                    along = 0 if edge in ("sw", "ne") else 1
                    old_place = enemy_map.to_tile(point.x, point.y)[along]
                    assert abs(enemy_map.to_tile(new.x, new.y)[along] - old_place) < 0.1


@pytest.mark.parametrize("scale", [0.95, 1.0, 1.05, 1.1])
@pytest.mark.parametrize("shift", [(-60, 0), (0, -60), (0, 60), (60, 0), (0, 0)])
def test_no_new_point_leaves_the_map_or_lies_under_a_display(scale, shift):
    enemy_map = EnemyMap(scale, 600 + shift[0], 355 - 326 * scale + shift[1])
    for point in find_anchors(enemy_map, BATTLE).values():
        check_map_point(point, BATTLE.size, BATTLE.map, BATTLE.hud)
        assert not any(contains(area, point) for area in BATTLE.hud)


def test_a_shorter_way_out_where_the_map_ends():
    # As on 23.12.2026 13:46: 44.6 is off the map for some points, a bit less is not.
    enemy_map = EnemyMap(1.0545, 595.9, 28.0)
    depths = {
        n: depth(enemy_map, "sw", point)
        for (edge, n), point in find_anchors(enemy_map, BATTLE).items()
        if edge == "sw"
    }
    assert depths and min(depths.values()) < 44.5 < max(depths.values())


def test_where_the_map_ends_early_a_part_of_the_way_out_is_taken():
    # The view of 23.12.2026 01:41: "nw" lies 42.8 deep, and the map ends short of 44.3.
    enemy_map = EnemyMap(1.008975, 572.336, 2.222)
    moves = find_anchors(enemy_map, BATTLE)
    for number, point in enumerate(BATTLE.deploy["nw"].points, start=1):
        old = depth(enemy_map, "nw", point)
        new = depth(enemy_map, "nw", moves["nw", number])
        assert old < 43 and old + 0.45 < new < 44.7
        check_map_point(moves["nw", number], BATTLE.size, BATTLE.map, BATTLE.hud)


def finder(monkeypatch, cfg, enemy_map=CASE, limit_s=30.0):
    monkeypatch.setattr(enemy_edge, "measure_enemy_map", lambda _frame, _sceneries: enemy_map)
    return edge_finder(cfg, BATTLE, limit_s)


def test_shadow_only_logs_and_no_map_changes_nothing(monkeypatch, logs):
    frame = of.village(enemy_map=CASE)
    assert finder(monkeypatch, EdgePointsConfig("off", anchor="shadow"))(frame) == {}
    assert "event=edge_anchor mode=shadow moved=sw1@262:471,sw2@174:405" in logs.text
    assert finder(monkeypatch, ANCHOR, enemy_map=None)(frame) == {}
    assert "event=edge_anchor mode=use why=no_map" in logs.text
    assert finder(monkeypatch, ANCHOR)(frame) == find_anchors(CASE, BATTLE)
    # The outline reader is off and does not run.
    assert "event=edge_points " not in logs.text
    assert finder(monkeypatch, EdgePointsConfig("off")) is None


def test_the_anchors_count_even_when_the_outline_is_too_late(monkeypatch, logs):
    release = threading.Event()
    monkeypatch.setattr(enemy_edge, "read_outline", lambda *_: release.wait(30))
    cfg = EdgePointsConfig("shadow", anchor="use")
    found = finder(monkeypatch, cfg, limit_s=0.5)(of.village(enemy_map=CASE))
    release.set()
    assert found == find_anchors(CASE, BATTLE)
    assert "event=edge_points mode=shadow why=not_read" in logs.text


def test_points_nothing_is_known_of_are_logged_apart(monkeypatch, logs):
    hidden = {tuple(math.floor(v) for v in CASE.to_tile(SW[0].x, SW[0].y))}
    refused = {(x, y) for x in range(-1, 45) for y in range(-1, 45)}
    finder(monkeypatch, EdgePointsConfig("shadow"))(of.village(refused, hidden, CASE))
    line = next(r.getMessage() for r in logs.records if "event=edge_points " in r.getMessage())
    assert " refused=sw2," in line and line.endswith(" unknown=sw1")


def test_the_modes_of_the_settings(tmp_path):
    def parse(**values):
        table = {"mode": "off", "anchor": "off", "step_out": "off", **values}
        return parse_edge_points(_Section("edge_points", table, EdgePointsConfig, tmp_path))

    assert parse(anchor="use", step_out="shadow") == EdgePointsConfig("off", "use", "shadow")
    for key in ("anchor", "step_out"):
        with pytest.raises(ConfigError, match=f"edge_points.{key}"):
            parse(**{key: "on"})


# -- whole attacks on the simulator --------------------------------------------------


def in_one_line():
    """The eleven Dragons on every point of the edge at once, as until 23.12."""
    dragons = LAYOUT.plan.others[0]
    steps = [step for step in dragons.steps if step.unit != "dragon"]
    first = next(step for step in dragons.steps if step.unit == "dragon")
    line = [replace(first, points=points) for points in ((2, 3, 6, 1, 7, 4, 5), (3, 6, 7, 4))]
    plan = replace(LAYOUT.plan, others=(replace(dragons, steps=(*line, *steps)),))
    return replace(LAYOUT, plan=plan)


def fight(config, sim, clock, find=None, step_out="off", layout=LAYOUT):
    result = Attack(
        config.scout,
        layout,
        shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
        edge_finder=find,
        step_out=step_out,
    ).run(0, lambda _loot: True)
    assert sim.bad == [] and result.home
    return result


def lost_taps(sim):
    return [point for _, point in sim.taps if point in sim.red_points]


def places_used(sim):
    return {point for unit, point in sim.deployed if not unit.endswith("_spell")}


@pytest.fixture
def big_base(clock):
    sim = SelectedBalloonSim(clock)
    sim.red_points = Refused()
    return sim


def on_sw(sim):
    return [p for p in lost_taps(sim) if p.x < 450 and 380 < p.y < 560]


def test_without_the_fix_that_base_costs_many_taps(config, big_base, clock):
    fight(config, big_base, clock)
    assert len(on_sw(big_base)) > 2 * MAX_LOST and places_used(big_base) == {SW[1]}


def test_with_the_anchors_no_tap_is_lost(config, big_base, clock):
    result = fight(config, big_base, clock, lambda _frame: find_anchors(CASE, BATTLE))
    assert result.status is AttackStatus.DONE and result.report.wasted == []
    assert on_sw(big_base) == [] and len(places_used(big_base)) >= 5


def test_with_the_step_out_alone_few_taps_are_lost(config, big_base, clock, logs):
    result = fight(config, big_base, clock, step_out="use")
    assert result.status is AttackStatus.DONE
    # One row, whose taps are counted together: no point is refused twice.
    assert result.report.wasted == [] and len(places_used(big_base)) >= 5
    assert len(set(on_sw(big_base))) == len(on_sw(big_base)) <= 6
    assert "event=edge_step_out mode=use" in logs.text


def test_where_the_step_does_not_help_the_search_ends_early(config, big_base, clock, logs):
    allowed = SW[1]

    class OnlyOne:
        def __contains__(self, point):
            return point != allowed and point.x < 450 and 380 < point.y < 560

    big_base.red_points = OnlyOne()
    result = fight(config, big_base, clock, step_out="use")
    assert result.status is AttackStatus.DONE and places_used(big_base) == {allowed}
    # Every point gets one tap further out, only the first refused one a second.
    assert len(result.report.wasted) == 7 == len(set(result.report.wasted)) + 1
    assert "event=edge_points_given_up edge=sw" in logs.text


def lose(sim, *numbers):
    """The game takes no notice of these taps on the south-west, counted from 1. Returns the
    points of all of them."""
    points, real = [], sim._map_tap

    def tap(point):
        if point.x < 450 and 380 < point.y < 560:
            points.append(point)
            if len(points) in numbers:
                return
        real(point)

    sim._map_tap = tap
    return points


class AllBut:
    """Everything on the south-west is refused but these points."""

    def __init__(self, *good):
        self.good = good

    def __contains__(self, point):
        return point.x < 450 and 380 < point.y < 560 and point not in self.good


def stepped(number):
    return Point(SW[number - 1].x - 9, SW[number - 1].y + 7)


def whole_army_out(sim):
    return not any(card.count for card in sim.cards)


def test_points_of_a_row_that_took_some_stay_in_use(config, big_base, clock, logs):
    # The row put a troop on sw4 and sw5; the bar does not say where.
    big_base.red_points = AllBut(SW[1], SW[3], SW[4])
    fight(config, big_base, clock, step_out="use")
    assert "event=edge_points_given_up edge=sw" in logs.text
    assert whole_army_out(big_base)
    # Each took one in the row, and more after it.
    used = [p for unit, p in big_base.deployed if not unit.endswith("_spell")]
    assert used.count(SW[3]) > 2 and used.count(SW[4]) > 2


def test_missed_taps_on_the_last_good_point_leave_no_army_behind(config, big_base, clock, logs):
    big_base.red_points = AllBut(SW[1])
    taps = lose(big_base)
    fight(config, big_base, clock, step_out="use")
    # Two missed taps in a row block sw2, right after the search on the others was given up.
    good = [n for n, point in enumerate(taps, start=1) if point == SW[1]]
    sim = SelectedBalloonSim(clock)
    sim.red_points = AllBut(SW[1])
    lose(sim, good[2], good[2] + 1)
    logs.clear()
    fight(config, sim, clock, step_out="use")
    assert logs.text.count("event=attack_no_effect tap=deploy_dragon_sw2") == 2
    assert whole_army_out(sim)


def test_when_the_last_good_point_is_blocked_the_refused_ones_are_tried(clock):
    tapper = SimpleNamespace(moved={})
    battle = Battle(tapper, shipped_attack_layout(), clock.sleep, clock, step_out="use")
    battle._points_took([("sw", 2)])
    for n in (1, 3, 4, 5, 6):
        battle._points_refused([("sw", n)])
    battle._started = 0.0
    assert battle._target(3, False) == ("sw", 2) and battle._target(5, False) == ("sw", 7)
    battle._blocked.add("sw7")
    assert battle._target(3, False) == ("sw", 2)
    # Blocked itself after two missed taps, it is used again before the refused ones, once.
    battle._blocked.add("sw2")
    assert battle._target(3, False) == ("sw", 2)
    battle._blocked.add("sw2")
    assert battle._target(3, False) == ("sw", 3)


def test_missed_taps_on_good_points_give_no_point_up(config, clock, logs):
    sim = SelectedBalloonSim(clock)
    lose(sim, 2, 3, 4, 9, 13, 17, 18, 22)
    fight(config, sim, clock, step_out="use")
    assert "edge_points_given_up" not in logs.text and whole_army_out(sim)
    assert len(places_used(sim)) >= 6


def test_after_a_lost_row_the_points_go_back_where_the_step_is_refused(
    config, big_base, clock, logs
):
    big_base.red_points = AllBut(*SW)
    lose(big_base, 2, 3, 4, 5, 6, 7)
    result = fight(config, big_base, clock, step_out="use", layout=in_one_line())
    # One tap further out, then all seven at their old places.
    assert result.report.wasted == ["deploy dragon sw3"]
    assert places_used(big_base) == set(SW) and whole_army_out(big_base)
    assert "event=edge_step_back points=sw3" in logs.text


def test_a_point_that_only_takes_further_out_is_found_after_the_others_failed(
    config, big_base, clock
):
    big_base.red_points = AllBut(SW[1], stepped(7))
    fight(config, big_base, clock, step_out="use", layout=in_one_line())
    assert places_used(big_base) == {SW[1], stepped(7)} and whole_army_out(big_base)


def test_the_moves_of_the_settings_reach_the_taps(config, big_base, clock, monkeypatch):
    find = finder(monkeypatch, EdgePointsConfig("shadow", anchor="use"))
    fight(config, big_base, clock, find)
    moves = find_anchors(CASE, BATTLE)
    assert on_sw(big_base) == []
    assert places_used(big_base) <= {p for (edge, _), p in moves.items() if edge == "sw"}


def test_farm_and_command_hand_the_step_out_to_the_attack(window_config, monkeypatch):
    class Asked(Exception):
        pass

    def asked(*_args, step_out="off", **_kwargs):
        raise Asked(step_out)

    monkeypatch.setattr("cocbot.attack_layout.load_attack_layout", lambda *_: LAYOUT)
    monkeypatch.setattr("cocbot.scout_layout.load_scout_layout", lambda *_: shipped_scout_layout())
    monkeypatch.setattr(attack_cli, "load_attack_layout", lambda *_: LAYOUT)
    monkeypatch.setattr(attack_cli, "scout_layout", lambda *_: shipped_scout_layout())
    monkeypatch.setattr("cocbot.opponent.choice_for", lambda *_: lambda _device: None)
    monkeypatch.setattr(attack_cli, "choice_for", lambda *_: lambda _device: None)
    monkeypatch.setattr(farm, "Attack", asked)
    monkeypatch.setattr(attack_cli, "Attack", asked)
    use = replace(window_config, edge_points=EdgePointsConfig("off", step_out="use"))
    handler = farm.make_farm(use, quick_classifier())(lambda _ctx: None)
    with pytest.raises(Asked, match="use"):
        handler.__self__._start_attack(None)
    args = SimpleNamespace(max_next=None, edge=None, dry_run=False)
    with pytest.raises(Asked, match="use"):
        attack_cli.cmd_attack(args, use, quick_classifier(), lambda: None, None, None)


@pytest.mark.parametrize("step_out", ["shadow", "use"])
def test_a_battle_without_a_refusal_is_the_same(config, clock, step_out):
    plain, sim = SelectedBalloonSim(clock), SelectedBalloonSim(clock)
    fight(config, plain, clock)
    fight(config, sim, clock, step_out=step_out)
    assert sim.deployed == plain.deployed


def test_the_step_out_in_shadow_only_logs(config, big_base, clock, logs):
    plain = SelectedBalloonSim(clock)
    plain.red_points = Refused()
    fight(config, plain, clock)
    fight(config, big_base, clock, step_out="shadow")
    assert big_base.deployed == plain.deployed
    assert "event=edge_step_out mode=shadow" in logs.text
    assert "edge_points_given_up" not in logs.text


def test_every_step_out_stays_on_the_map_and_clear_of_the_displays():
    for edge, side in BATTLE.deploy.items():
        dx, dy = STEP_OUT[edge]
        for point in side.points:
            new = Point(point.x + dx, point.y + dy)
            check_map_point(new, BATTLE.size, BATTLE.map, BATTLE.hud)
            assert 0.8 < depth(ef.PLAIN, edge, new) - depth(ef.PLAIN, edge, point) < 1.0


class _Moves(EdgeOut):
    """Only what ``_move_out`` needs."""

    def __init__(self) -> None:
        self._battle_layout = BATTLE
        self._tapper = SimpleNamespace(moved={})
        self._init_step_out("use")


def test_a_refused_point_goes_two_steps_out():
    moves = _Moves()
    names = [
        (edge, n) for edge, side in BATTLE.deploy.items() for n in range(1, len(side.points) + 1)
    ]
    moves._move_out(names)
    assert set(moves._tapper.moved) == set(names)
    for (edge, number), new in moves._tapper.moved.items():
        old, (dx, dy) = BATTLE.deploy[edge].points[number - 1], STEP_OUT[edge]
        assert new == Point(old.x + 2 * dx, old.y + 2 * dy)


def test_where_the_map_ends_it_goes_one_step(monkeypatch):
    old, (dx, dy) = BATTLE.deploy["nw"].points[3], STEP_OUT["nw"]
    near, far = Point(old.x + dx, old.y + dy), Point(old.x + 2 * dx, old.y + 2 * dy)

    def check(point, *_):
        if point == far or point in gone:
            raise InputError("outside the map")

    gone = []
    monkeypatch.setattr("cocbot.attack_edge.check_map_point", check)
    moves = _Moves()
    moves._move_out([("nw", 4)])
    assert moves._tapper.moved == {("nw", 4): near}
    # No room at all: the point stays where it is.
    gone.append(near)
    moves = _Moves()
    moves._move_out([("nw", 4)])
    assert moves._tapper.moved == {}
