"""Rules of the attack routine that a review found without a test: a battle the run did
not start, the proof of the zoom, the battle clock under a reward popup, an empty plan."""

import logging
from dataclasses import replace

import frames
import pytest
from attack_rig import AttackSim, army, quick_classifier, shipped_attack_layout
from scout_rig import RECTS

from cocbot.attack import Attack, AttackStatus
from cocbot.battle_layout import contains
from cocbot.geometry import Point
from cocbot.state import Screen
from cocbot.troop_bar import CardState


@pytest.fixture
def cfg(config):
    return config.scout


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


@pytest.fixture
def sim(clock) -> AttackSim:
    return AttackSim(clock)


def make(cfg, sim, clock, **kwargs) -> Attack:
    return Attack(
        cfg,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
        **kwargs,
    )


def accept(_loot) -> bool:
    return True


def events(logs, name: str) -> list[str]:
    return [r.getMessage() for r in logs.records if f"event={name}" in r.getMessage()]


def running_battle(sim: AttackSim, battle_clock: float) -> None:
    """A battle an earlier run left: twelve units out, ``battle_clock`` seconds old."""
    sim.enemy_index = 0
    sim._enter("fighting")
    sim._arrive()
    sim.card("barbarian_king").state = CardState.DEPLOYED
    sim.card("pekka").count, sim.card("pekka").state = 0, CardState.EMPTY
    sim.deployed = [("barbarian_king", Point(271, 464))] + [("pekka", Point(183, 398))] * 11
    sim._battle_clock = battle_clock
    sim._changed()


@pytest.mark.parametrize("battle_clock", [5.0, 40.0])
def test_a_second_run_never_taps_the_red_button_of_a_battle_with_troops_out(
    cfg, sim, clock, battle_clock, home_wait, logs
):
    # With the first star (30 s) the button says "end battle" again and the frame is
    # the screen "battle", as after a countdown nobody deployed in.
    sim.battle_s = 100000.0
    running_battle(sim, battle_clock)
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.ABORTED and not result.home
    assert "not on the home village" in result.reason
    assert sim.bad == [] and sim.taps == [] and sim.wheels == []
    assert not any(contains(RECTS["end_battle"], point) for _, point in sim.taps)
    assert sim.state == "fighting"
    # The star came while the run waited: both battles end on the screen "battle".
    assert result.left_on is Screen.BATTLE
    assert len(events(logs, "scout_end_withheld")) == 1


# --- the proof of the zoom ---------------------------------------------------------------


def assert_free_end(sim: AttackSim, result) -> None:
    assert sim.bad == []
    assert result.status is AttackStatus.ABORTED and not result.committed
    assert result.home and sim.state == "village"
    assert sim.map_taps == [] and sim.deployed == [] and sim.pressed[-1] == "end_battle"


@pytest.mark.parametrize(
    ("dropped", "wheels", "turn"),
    [
        # The game takes no wheel message at all: the view arrives zoomed in and stays.
        (["wheel"] * 10, [1], "+1"),
        # Only the turn out is lost: the view stays one notch closer than it arrived.
        (["keep", "wheel"], [1, -6], "-6"),
    ],
)
def test_a_wheel_the_game_does_not_take_is_no_proof_of_the_zoom(
    cfg, sim, clock, logs, dropped, wheels, turn
):
    sim.drop = [name for name in dropped if name != "keep"]
    if "keep" in dropped:
        wheel = sim.wheel
        calls = []

        def second_dropped(point, notches):
            calls.append(notches)
            if len(calls) != 2:
                sim.drop = []
            else:
                sim.drop = ["wheel"]
            wheel(point, notches)

        sim.wheel = second_dropped
    result = make(cfg, sim, clock).run(0, accept)
    assert_free_end(sim, result)
    assert result.reason == (
        f"a turn of the mouse wheel ({turn}) did not move the view: nothing is deployed"
    )
    assert [w[2] for w in sim.wheels] == wheels
    assert not sim.zoomed_out and events(logs, "attack_zoomed_out") == []


def test_a_test_turn_that_is_lost_after_too_few_notches_is_the_remaining_gap(cfg, sim, clock):
    # What the proof cannot see: the turn out moved the view, but not to the limit, and
    # the test turn is swallowed. It takes more notches than one turn sends to get there.
    sim.zoom_needed = 100
    result = make(cfg, sim, clock).run(0, accept)
    assert_free_end(sim, result)
    assert "not known to be zoomed out" in result.reason
    assert [w[2] for w in sim.wheels] == [1, -6, -2, -2, -2, -2, -2]


def test_a_village_that_arrives_zoomed_out_is_proven_by_a_notch_in_and_back(cfg, sim, clock, logs):
    arrive = sim._arrive

    def zoomed_out() -> None:
        arrive()
        sim._zoom = sim.zoom_needed

    sim._arrive = zoomed_out
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert [w[2] for w in sim.wheels] == [1, -6, -2]
    assert len(events(logs, "attack_zoomed_out")) == 1
    assert sim.zoomed_out and len(sim.deployed) == 26


# --- the battle clock --------------------------------------------------------------------


class Timed(AttackSim):
    """Every look takes ``look_s`` (a screenshot is not free); the battle clock at each
    hero ability is kept."""

    look_s = 0.05

    def __init__(self, clock, **kwargs) -> None:
        super().__init__(clock, **kwargs)
        self.ability_at: dict[str, float] = {}

    def screenshot(self):
        self._clock.advance(self.look_s)
        return super().screenshot()

    def _card_tap(self, point: Point) -> None:
        before = list(self.abilities)
        super()._card_tap(point)
        if self.abilities != before:
            self.ability_at[self.abilities[-1]] = self._battle_clock


@pytest.mark.parametrize("popups", [[], [31.0], [20.0, 33.0]])
def test_the_steps_of_the_plan_wait_in_battle_time_not_in_wall_time(cfg, clock, popups):
    # A reward popup stops the battle for 21 s. The plan: King 30 s, Warden 36 s and
    # Queen 40 s after the first deployment, on the clock of the battle.
    sim = Timed(clock)
    sim.popups, sim.battle_s, sim.star_at = list(popups), 90.0, 80.0
    plan = {step.unit: step.at_s for step in shipped_attack_layout().plan.steps if step.at_s}
    assert (plan["barbarian_king"], plan["grand_warden"], plan["archer_queen"]) == (30, 36, 40)
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert sorted(sim.ability_at) == ["archer_queen", "barbarian_king", "grand_warden"]
    for unit, at in sim.ability_at.items():
        # Never early by more than the one look in which a popup is first seen; late
        # only by the looks and taps of the steps before it.
        assert plan[unit] - 0.5 <= at <= plan[unit] + 1, (unit, at)


# --- a plan that deploys nothing ---------------------------------------------------------


def test_a_battle_in_which_nothing_was_deployed_says_why(cfg, sim, clock):
    # No unit of the plan is in the troop bar: every step is skipped.
    layout = shipped_attack_layout()
    step = next(s for s in layout.plan.steps if s.unit == "rage_spell")
    lone = replace(layout, plan=replace(layout.plan, steps=(step,)))
    sim.cards = army(["archer", "pekka"])
    attack = Attack(
        cfg,
        lone,
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
    )
    result = attack.run(0, accept)
    assert_free_end(sim, result)
    assert result.reason == "nothing was deployed: no step of the plan put a unit down"


# --- the edge of an attack ---------------------------------------------------------------


def test_the_edge_is_not_changed_once_a_unit_is_out(cfg, sim, clock, logs):
    put = sim._map_tap

    def red_after_the_first(point: Point) -> None:
        put(point)
        if sim.deployed:
            sim.red = {"sw"}

    sim._map_tap = red_after_the_first
    result = make(cfg, sim, clock).run(0, accept)
    assert sim.bad == [] and result.home
    troops = [(unit, point) for unit, point in sim.deployed if "spell" not in unit]
    assert troops == [("barbarian_king", Point(271, 464))]
    assert events(logs, "attack_next_edge") == []
    # Every map tap for a troop stayed on the south-west side.
    assert all(sim.edge_of(p) == "sw" for p in sim.map_taps if p not in (Point(600, 335),))
