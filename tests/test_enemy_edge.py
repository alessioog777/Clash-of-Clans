"""``[edge_points]``: refused deploy points go to the next free tile further out."""

import argparse
import logging
import math
import threading
import time
from dataclasses import replace

import enemy_frames as ef
import outline_frames as of
import pytest
from attack_rig import quick_classifier, shipped_attack_layout
from frames import shipped_scout_layout
from test_attack_aim import attack as plain_attack
from test_dragon_balloons import SelectedBalloonSim

from cocbot import attack_cli, enemy_edge
from cocbot.attack import Attack, AttackStatus
from cocbot.enemy_edge import check_edge_point, edge_finder, find_moves, next_free
from cocbot.enemy_map import EnemyMap
from cocbot.enemy_outline import FREE, REFUSED, UNKNOWN, read_outline
from cocbot.errors import InputError, VisionError
from cocbot.farm import make_farm
from cocbot.gaps_config import EdgePointsConfig
from cocbot.geometry import Point

USE, SHADOW = EdgePointsConfig("use"), EdgePointsConfig("shadow")
LAYOUT = shipped_attack_layout()
BATTLE = LAYOUT.battle
# The fixed points lie on the tiles 45 (sw, se) and -2 (nw, ne) of the plain map; on this
# one, as measured in some villages, on 44 and -1: a base out to its edge refuses them.
WIDE = EnemyMap(1.07, 600, 6)
FULL = frozenset((x, y) for x in range(-1, 45) for y in range(-1, 45))


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def tile_of(enemy_map, point):
    return tuple(math.floor(v) for v in enemy_map.to_tile(point.x, point.y))


def moves_of(refused, hidden=(), enemy_map=WIDE, line=True):
    outline = read_outline(of.village(refused, hidden, enemy_map, line), enemy_map)
    return outline, find_moves(outline, enemy_map, BATTLE)


def test_refused_points_and_no_others_move_out_on_their_column():
    bump = {(x, y) for x in range(8, 13) for y in range(39, 45)}
    outline, found = moves_of(of.BASE | bump)
    inside = {
        (edge, n)
        for edge, side in BATTLE.deploy.items()
        for n, p in enumerate(side.points, start=1)
        if tile_of(WIDE, p) in bump
    }
    assert inside and set(found.refused) == inside == set(found.moves)
    for (edge, number), new in found.moves.items():
        old, tile = tile_of(WIDE, BATTLE.deploy[edge].points[number - 1]), tile_of(WIDE, new)
        assert edge == "sw" and tile == (old[0], 45) and outline.state(tile) == FREE


def test_every_edge_moves_outwards():
    _, found = moves_of(FULL)
    out = {"sw": (1, 45), "se": (0, 45), "ne": (1, -2), "nw": (0, -2)}
    assert {edge for edge, _ in found.moves} == set(out)
    for (edge, _), new in found.moves.items():
        axis, value = out[edge]
        assert tile_of(WIDE, new)[axis] == value


def test_a_village_whose_points_are_all_free_keeps_them():
    _, found = moves_of(of.BASE, enemy_map=ef.PLAIN)
    assert found.refused == () and found.moves == {}


def outline_with(refused, hidden=(), line=True):
    return read_outline(of.village(refused, hidden, ef.PLAIN, line), ef.PLAIN)


def test_the_next_free_tile_needs_refused_ground_and_the_line_on_the_way():
    assert next_free(outline_with(of.BASE), "sw", (15, 38)) == (15, 39)
    assert next_free(outline_with(of.BASE), "sw", (15, 36)) == (15, 39)
    # Too deep inside, and a point that is not refused.
    assert next_free(outline_with(of.BASE), "sw", (15, 35)) is None
    assert next_free(outline_with(of.BASE), "sw", (15, 39)) is None
    # Never over ground that is not known, nor where the line is not seen.
    assert next_free(outline_with(of.BASE, {(15, 38)}), "sw", (15, 37)) is None
    # Not even when the line further out is seen.
    over = outline_with(of.BASE, {(15, 37)})
    assert over.state((15, 37)) == UNKNOWN and over.has_line((15, 38), (15, 39))
    assert next_free(over, "sw", (15, 38)) == (15, 39)
    assert next_free(over, "sw", (15, 36)) is None
    assert next_free(outline_with(of.BASE, line=False), "sw", (15, 38)) is None


def test_a_hole_is_no_edge_point():
    outline = outline_with(of.BASE - {(15, 37)})
    assert outline.state((15, 37)) == FREE and outline.state((15, 36)) == REFUSED
    assert next_free(outline, "sw", (15, 36)) is None


def at(tx, ty):
    return Point(*(round(v) for v in ef.PLAIN.to_pixel(tx, ty)))


def test_the_own_check_of_a_new_point():
    outline = outline_with(of.BASE - {(15, 30)})

    def check(point, edge="sw", seen=outline, enemy_map=ef.PLAIN):
        check_edge_point(point, edge, enemy_map, seen, BATTLE)

    check(at(15.5, 39.5))
    for bad in (
        at(15.5, 38.5),  # refused
        at(15.5, 30.5),  # a hole
        at(15.5, 39.05),  # on the line
        at(39.5, 5.5),  # another edge
        at(15.5, 55.5),  # off the map
        Point(100, 590),  # the red button
    ):
        with pytest.raises(InputError):
            check(bad)
    with pytest.raises(InputError):
        check(at(15.5, 39.5), edge="n")
    # The same pixel after the view has moved by three tiles.
    with pytest.raises(InputError):
        check(at(15.5, 39.5), enemy_map=EnemyMap(1.0, 600, 29 + 44))


def finder(monkeypatch, cfg=USE, enemy_map=WIDE, limit_s=30.0):
    monkeypatch.setattr(enemy_edge, "measure_enemy_map", lambda _frame, _sceneries: enemy_map)
    return edge_finder(cfg, BATTLE, limit_s)


def test_use_gives_the_points_and_shadow_only_the_log(monkeypatch, logs):
    frame = of.village(FULL, enemy_map=WIDE)
    moves = finder(monkeypatch)(frame)
    assert moves
    assert "event=edge_points mode=use refused=sw1," in logs.text
    assert finder(monkeypatch, SHADOW)(frame) == {}
    (edge, number), new = next(iter(moves.items()))
    assert "mode=shadow refused=sw1,sw2" in logs.text
    assert f"moved={edge}{number}@{new.x}:{new.y}" in logs.text.split("mode=shadow")[1]
    assert edge_finder(EdgePointsConfig("off"), BATTLE) is None


def test_without_a_map_an_outline_or_time_the_fixed_points_stay(monkeypatch, logs):
    frame = of.village(FULL, enemy_map=WIDE)
    assert finder(monkeypatch, enemy_map=None)(frame) == {}
    assert finder(monkeypatch)(of.village((), enemy_map=WIDE)) == {}
    release = threading.Event()
    monkeypatch.setattr(enemy_edge, "read_outline", lambda *_: release.wait(30))
    assert finder(monkeypatch, limit_s=0.05)(frame) == {}
    release.set()
    for why in ("no_map", "no_outline", "not_read"):
        assert f"edge_points mode=use why={why}" in logs.text


# -- whole attacks on the simulator --------------------------------------------------


def fight(config, sim, clock, find):
    return Attack(
        config.scout,
        shipped_attack_layout(),
        shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
        edge_finder=find,
    ).run(0, lambda _loot: True)


def test_a_refused_point_is_replaced_without_a_wasted_tap(config, clock):
    old, new = BATTLE.deploy["sw"].points[0], Point(262, 471)
    # The game refuses the old point; without the move the battle loses taps on it.
    lost = SelectedBalloonSim(clock)
    lost.red_points = {old}
    assert plain_attack(config, lost, clock).report.wasted
    sim, asked = SelectedBalloonSim(clock), []
    sim.red_points = {old}

    def find(frame):
        asked.append((frame.shape, sim.zoomed_out, list(sim.deployed)))
        return {("sw", 1): new}

    result = fight(config, sim, clock, find)
    assert result.status is AttackStatus.DONE and sim.bad == [] and result.report.wasted == []
    # Once, zoomed out, before anything was put down.
    assert asked == [((750, 1200, 3), True, [])]
    places = {point for _, point in sim.deployed}
    assert new in places and old not in places


def failing(_frame):
    raise VisionError("no frame")


@pytest.mark.parametrize("find", [lambda _frame: {}, failing])
def test_without_moves_the_battle_is_the_same(config, clock, find):
    plain, sim = SelectedBalloonSim(clock), SelectedBalloonSim(clock)
    plain_attack(config, plain, clock)
    assert fight(config, sim, clock, find).status is AttackStatus.DONE
    assert sim.deployed == plain.deployed and sim.bad == []


def test_a_moved_point_under_a_display_is_never_tapped(config, clock):
    """Neither "next" nor the troop bar; the battle ends the way it does without a point."""
    for under in (Point(1100, 570), Point(400, 640)):
        sim = SelectedBalloonSim(clock)
        moves = {("sw", n): under for n in range(1, 8)}
        result = fight(config, sim, clock, lambda _f, moves=moves: moves)
        assert under not in [point for _, point in sim.taps]
        assert sim.bad == [] and sim.deployed == [] and result.home


class Asked(Exception):
    pass


def asked(cfg, battle):
    raise Asked(cfg.mode, battle.size)


def test_farm_and_command_use_the_settings(window_config, monkeypatch):
    monkeypatch.setattr("cocbot.attack_layout.load_attack_layout", lambda *_: LAYOUT)
    monkeypatch.setattr(attack_cli, "load_attack_layout", lambda *_: LAYOUT)
    use = replace(window_config, edge_points=USE)
    monkeypatch.setattr(enemy_edge, "edge_finder", asked)
    monkeypatch.setattr(attack_cli, "edge_finder", asked)
    with pytest.raises(Asked, match="use"):
        make_farm(use, quick_classifier())
    args = argparse.Namespace(max_next=None, edge=None, dry_run=False)
    with pytest.raises(Asked, match="use"):
        attack_cli.cmd_attack(
            args, use, quick_classifier(), lambda: None, time.sleep, time.monotonic
        )
