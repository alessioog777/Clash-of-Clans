"""A ranked battle is done only when nothing is left in the troop bar: what the game ignored or
the reader missed is tried again, and what stays all the same ends the run."""

from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest
from attack_rig import KINDS, Card, shipped_attack_layout
from frames import shipped_scout_layout, texture
from ranked_rig import RankedRig, RankedSim, wire
from test_ranked_battle import fail_at, fought

from cocbot.attack_drag import map_shift
from cocbot.attack_home import CLOUDS_S
from cocbot.attack_rest import RestOut
from cocbot.attack_zap import Zap
from cocbot.battle_layout import contains
from cocbot.geometry import Point, Region
from cocbot.panel_ranked import OVER_S
from cocbot.plan_trial import FILE_NAME
from cocbot.scout_tap import UNSTICK_DRAGS
from cocbot.troop_bar import CardState, SlotKind


@pytest.fixture
def rig(config, clock, tmp_path, monkeypatch):
    def make(once=True, **kwargs) -> RankedRig:
        sim = RankedSim(clock, **kwargs)
        sim.on_swipe = lambda: None
        wire(monkeypatch, sim)
        return RankedRig(config.scout, sim, clock, tmp_path, once)

    return make


def in_bar(sim) -> set[str]:
    return {c.unit for c in sim.cards if c.state in (CardState.READY, CardState.SELECTED)}


@pytest.mark.parametrize("lost", [2, 4, 8, 20, 30])
def test_taps_on_cards_the_game_ignores_leave_nothing_in_the_bar(rig, lost):
    r = rig()
    r.sim.drop = ["card"] * lost
    fought(r)
    assert in_bar(r.sim) == set()
    # No spell on a village without troops.
    assert not r.sim.deployed[0][0].endswith("_spell")
    # The army goes in together, not once the last spell is out.
    units = [unit for unit, _ in r.sim.deployed]
    assert units.index("rage_spell") > max(n for n, unit in enumerate(units) if unit == "pekka")


@pytest.mark.parametrize("lost", [4, 8])
def test_cards_that_are_ignored_in_the_middle_of_the_battle_are_tried_again(rig, lost):
    r = rig()
    real = r.sim.tap

    def tap(point):
        before = len(r.sim.deployed)
        real(point)
        if before == 11 and len(r.sim.deployed) == 12:
            r.sim.drop = ["card"] * lost

    r.sim.tap = tap
    fought(r)
    assert in_bar(r.sim) == set() and "card" not in r.sim.drop


@pytest.mark.parametrize("seconds", [8, 25])
@pytest.mark.parametrize("out", [0, 2])
def test_a_bar_that_cannot_be_read_for_a_while_leaves_nothing_in_it(rig, seconds, out):
    r = rig()
    real, since = r.sim.read_bar, []

    def read_bar(frame):
        zoomed = r.sim.wheels and r.sim.clock_now() - r.sim.wheeled > 5
        if len(r.sim.deployed) >= out and (out or zoomed):
            since.append(r.clock.now)
            if r.clock.now - since[0] < seconds:
                return None
        return real(frame)

    wheel = r.sim.wheel

    def turn(point, notches):
        r.sim.wheeled = r.clock.now
        wheel(point, notches)

    r.sim.clock_now, r.sim.wheel, r.sim.read_bar = (lambda: r.clock.now), turn, read_bar
    fought(r)
    assert since and in_bar(r.sim) == set()


def test_ignored_cards_before_the_spells_on_buildings(rig):
    r = rig()
    r.aim = lambda _frame, _spells: [Zap("overgrowth_spell", Point(600, 300), 3)]
    r.sim.drop = ["card"] * 4
    fought(r)
    assert r.sim.deployed[:3] == [("overgrowth_spell", Point(600, 300))] * 3


def test_a_drag_of_the_map_releases_the_taps(rig):
    """Every tap on a card is ignored until the map was dragged, once, with no card selected."""
    r = rig()
    r.sim.drop = ["card"] * 1000
    r.sim.on_swipe = lambda: r.sim.drop.clear()
    fought(r)
    (_, start, end, _), *more = r.sim.swipes
    assert (start, end) == UNSTICK_DRAGS[shipped_attack_layout().size] and not more
    assert not any(contains(b.rect, start) for b in shipped_scout_layout().buttons.values())
    assert in_bar(r.sim) == set()


def test_the_map_is_dragged_seldom_and_never_with_a_selected_card(rig):
    r = rig()
    r.sim.drop = ["card"] * 1000
    real = r.sim.swipe

    def swipe(*args):
        assert not any(card.state is CardState.SELECTED for card in r.sim.cards)
        real(*args)

    r.sim.swipe = swipe
    assert r.run() == "unsure" and r.sim.deployed == []
    assert len(r.sim.swipes) == 2


def test_how_far_the_map_moved():
    # A picture with something on it, like a village; the bar and the buttons do not move.
    big = np.kron(texture(3)[:200, :300], np.ones((5, 5, 1), np.uint8))
    before = big[100:850, 100:1300]
    assert map_shift(before, big[142:892, 100:1300]) == Point(0, -42)
    assert map_shift(before, big[100:850, 79:1279]) == Point(21, 0)
    assert map_shift(before, before) is None and map_shift(before, texture(9)) is None


def broken(r, unit: str) -> None:
    """The game takes no tap on this card."""
    card, real = r.sim.card(unit), r.sim.tap

    def tap(point):
        if not contains(Region(card.x, 620, 77, 130), point):
            real(point)

    r.sim.tap = tap


def test_what_stays_in_the_bar_ends_the_run_and_the_rest_goes_out(rig):
    r = rig(once=False, total=3)
    broken(r, "archer_queen")
    assert r.run() == "unsure" and r.sim.fights == 1
    assert "archer_queen" in r.status.reason
    out = Counter(unit for unit, _ in r.sim.deployed)
    assert out["pekka"] == 11 and out["archer"] == 5 and out["grand_warden"] == 1
    assert in_bar(r.sim) == {"archer_queen"} and len(r.status.attacks) == 1
    r.clean()


def test_a_spell_that_stays_in_the_bar_does_not_end_the_run(rig):
    r = rig(once=False, total=2)
    broken(r, "rage_spell")
    assert r.run() == "done" and r.sim.fights == 2


def with_card(r, unit: str, kind=SlotKind.TROOP, count=3) -> None:
    """A card at the right end of the bar that no step of the plan names."""
    r.sim.cards.append(Card(unit, max(c.x for c in r.sim.cards) + 86, kind, count))


def test_a_troop_the_plan_does_not_name_goes_out_too(rig, monkeypatch):
    monkeypatch.setitem(KINDS, "ice_golem", (SlotKind.TROOP, 3))
    r = rig()
    with_card(r, "ice_golem")
    fought(r)
    assert Counter(unit for unit, _ in r.sim.deployed)["ice_golem"] == 3


@pytest.mark.parametrize("later", [False, True])
def test_a_troop_the_game_adds_during_the_battle_goes_out(rig, later):
    r = rig()
    real, added = r.sim.screenshot, []

    def screenshot():
        frame = real()
        due = r.sim._battle_clock >= (100 if later else 25)
        if r.sim.state == "fighting" and due and not added:
            added.append(1)
            with_card(r, "ice_golem", count=2)
            r.sim._changed()
        return frame

    r.sim.screenshot = screenshot
    assert r.run() == "done"
    assert added and Counter(unit for unit, _ in r.sim.deployed)["ice_golem"] == 2
    r.clean()


def test_a_battle_that_ends_before_everything_is_out_is_the_last_one(rig):
    r = rig(once=False, total=3)
    r.sim.battle_s = 6.0
    assert r.run() == "unsure" and r.sim.fights == 1
    assert "still in the troop bar" in r.status.reason
    r.clean()


def test_no_battle_ever_takes_a_turn_of_a_trial_and_each_is_reported_once(rig, caplog, tmp_path):
    r = rig()
    fail_at(r.sim, "battle", {15})
    with caplog.at_level("INFO"):
        fought(r)
    lines = [record.getMessage() for record in caplog.records]
    reports = [line for line in lines if "battle_report" in line]
    assert len(reports) == 1 and "trial_eligible=-" in reports[0] and "plan=pekka" in reports[0]
    assert "left=-" in reports[0] and "side=sw" in reports[0]
    chosen = [line for line in lines if "attack_plan_chosen" in line]
    assert chosen and not any("trial" in line for line in chosen)
    assert not (tmp_path / FILE_NAME).exists()


def test_the_time_in_the_clouds_is_not_given_twice(rig):
    r = rig(clouds_s=10**7)
    start = r.clock.now
    r.tick()
    assert r.routine.ended == "unsure" and r.sim.fights == 1
    assert CLOUDS_S < r.clock.now - start < OVER_S
    r.clean()


@pytest.mark.parametrize("counted", [False, True])
def test_an_ignored_start_and_an_army_that_is_unclear_from_then_on(rig, counted):
    r = rig()
    real = r.sim.tap

    def tap(point):
        if r.sim.state == "army_window" and point.y > 590 and not r.sim.plain_window:
            r.sim.plain_window = True
            r.sim.used += counted
            return
        if r.sim.state == "village":
            r.sim.plain_window = False
        real(point)

    r.sim.tap = tap
    # The window is closed and the card decides whether that tap was an attack after all.
    end = r.run(ticks=1 if not counted else 12)
    assert r.sim.state == "village" and r.sim.fights == 0
    if counted:
        assert end == "unsure" and "counts 1 used attacks" in r.status.reason
    else:
        assert end == "" and r.status.attacks == []
        r.sim.tap = real
        r.sim.plain_window = False
        assert r.run() == "done" and r.sim.fights == 1
    r.clean()


def test_a_half_done_step_keeps_its_place_and_its_points():
    """The points left belong to the first step: sorting waits until it is done."""
    half, first = SimpleNamespace(at_s=9.0), SimpleNamespace(at_s=1.0)
    battle = SimpleNamespace(
        _steps=[half, first], _counted=True, _started=5.0, _shuffled=True, _points_left=[2]
    )
    RestOut._troops_first(battle)
    assert battle._steps == [half, first] and battle._shuffled
    battle._points_left = None
    RestOut._troops_first(battle)
    assert battle._steps == [first, half] and not battle._shuffled
