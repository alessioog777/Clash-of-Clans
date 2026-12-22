"""Every spell of the army is used: the Overgrowth spells one after the other, and a
"spells_left" step for whatever the plan does not name or could not cast."""

import logging
from dataclasses import replace

import frames
import pytest
from attack_rig import AttackSim, army, quick_classifier, shipped_attack_layout

from cocbot.attack import Attack, AttackStatus
from cocbot.attack_plan import ANY_SPELL, Action, Step
from cocbot.geometry import Point
from cocbot.troop_bar import CardState

SPELL_POINTS = (Point(600, 335), Point(520, 375))


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


@pytest.fixture
def sim(clock) -> AttackSim:
    return AttackSim(clock)


def run(config, sim, clock, steps=None):
    layout = shipped_attack_layout()
    if steps is not None:
        layout = replace(layout, plan=replace(layout.plan, steps=tuple(steps)))
    attack = Attack(
        config.scout,
        layout,
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
    )
    return attack.run(0, lambda _loot: True)


def casts(sim: AttackSim) -> list[tuple[str, Point]]:
    return [(unit, point) for unit, point in sim.deployed if unit.endswith("_spell")]


def events(logs, name: str) -> list[str]:
    return [r.getMessage() for r in logs.records if f"event={name}" in r.getMessage()]


PEKKA = Step("pekka", Action.DEPLOY, (1,), 2)
LEFT = Step(ANY_SPELL, Action.SPELLS_LEFT, (1, 2), 1, 20.0)


def test_the_shipped_plan_casts_all_five_overgrowth_spells_one_after_the_other(config, sim, clock):
    result = run(config, sim, clock)
    assert result.status is AttackStatus.DONE and sim.bad == []
    first, second = SPELL_POINTS
    assert casts(sim) == [
        ("overgrowth_spell", first),
        ("overgrowth_spell", second),
        ("rage_spell", second),
        ("overgrowth_spell", first),
        ("overgrowth_spell", second),
        # The fifth one: "spells_left" at 88 s.
        ("overgrowth_spell", first),
    ]
    assert sim.card("overgrowth_spell").state is CardState.EMPTY
    assert sim.card("rage_spell").state is CardState.EMPTY


def test_a_spell_step_whose_unit_is_not_in_the_bar_leaves_no_other_spell_unused(
    config, sim, clock, logs
):
    # The army has no Rage: its step is skipped, the Overgrowth spells still all go.
    sim.cards = army(["pekka", "overgrowth_spell"])
    rage = Step("rage_spell", Action.SPELL, (2,), 1, 10.0)
    result = run(config, sim, clock, [PEKKA, rage, LEFT])
    assert result.status is AttackStatus.DONE and sim.bad == []
    first, second = SPELL_POINTS
    assert casts(sim) == [("overgrowth_spell", p) for p in (first, second, first, second, first)]
    assert result.report.deployed == {"pekka": 2, "overgrowth_spell": 5}
    assert events(logs, "attack_step_skipped") == [
        "event=attack_step_skipped unit=rage_spell why=not_in_bar"
    ]


def test_spells_the_plan_does_not_name_are_cast_card_by_card(config, sim, clock):
    result = run(config, sim, clock, [PEKKA, LEFT])
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert result.report.deployed == {"pekka": 2, "overgrowth_spell": 5, "rage_spell": 1}
    # The cards in the order of the bar; each one until it is empty.
    units = [unit for unit, _ in casts(sim)]
    assert units == ["overgrowth_spell"] * 5 + ["rage_spell"]


def test_spells_left_waits_for_its_time_and_casts_only_what_is_left(config, sim, clock):
    # Two of five Overgrowth spells by name; "spells_left" adds the other three.
    named = Step("overgrowth_spell", Action.SPELL, (2,), 2, 5.0)
    result = run(config, sim, clock, [PEKKA, named, LEFT])
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert result.report.deployed["overgrowth_spell"] == 5
    assert result.report.wasted == []


def test_an_army_without_spells_skips_the_step(config, sim, clock, logs):
    sim.cards = army(["pekka", "archer"])
    result = run(config, sim, clock, [PEKKA, LEFT])
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert casts(sim) == []
    assert events(logs, "attack_step_skipped") == [
        "event=attack_step_skipped unit=spells_left why=no_spell"
    ]
