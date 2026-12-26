"""A plan on trial: every second battle plays it, also after a restart (plan_trial)."""

import logging
import tomllib
from dataclasses import replace

import frames
import pytest
from attack_rig import KINDS, AttackSim, Card, quick_classifier, shipped_attack_layout
from test_attack_plan import rebuilt

from cocbot.attack import Attack, AttackStatus
from cocbot.attack_layout import load_attack_layout
from cocbot.attack_plan import Action, edge_first, load_attack_plan
from cocbot.config import parse_config
from cocbot.errors import VisionError
from cocbot.geometry import Point
from cocbot.plan_trial import FILE_NAME, PlanTurns, load_trial, plan_turns
from cocbot.vision import TEMPLATES_DIR

CONFIG = frames.REPO_ROOT / "config"
PLAN = load_attack_plan(CONFIG / "attack_plan.toml")
SHIPPED = CONFIG / "attack_trial.toml"
ELECTRO = ["electro_dragon", "grand_warden"]
STEP = """
name = "changed"
trial_of = "dragons"
[[step]]
unit = "grand_warden"
action = "ability"
at_s = 20
"""
SEVEN = "[[363,178],[230,277],[287,234],[439,121],[495,78],[329,202],[396,153]]"


def trial_of(tmp_path, text):
    path = tmp_path / "trial.toml"
    path.write_text(text, encoding="utf-8")
    return load_trial(path, PLAN)


def test_the_trial_is_off_by_default_and_the_shipped_one_fits_the_layout():
    data = tomllib.loads((CONFIG / "default.toml").read_text(encoding="utf-8"))
    config = parse_config(data, frames.REPO_ROOT)
    assert config.attack.trial_file is None
    assert load_attack_layout(config, TEMPLATES_DIR).plan.trials == ()
    on = replace(config, attack=replace(config.attack, trial_file=SHIPPED))
    plan = load_attack_layout(on, TEMPLATES_DIR).plan
    (trial,) = plan.trials
    electro = next(one for one in plan.others if one.name == "electro")
    assert (trial.name, trial.trial_of) == ("electro_middle", "electro")
    # The two plans differ in the deploy points and in nothing else.
    assert replace(trial, name="electro", trial_of="", deploy={}) == electro
    assert {edge for edge, _ in trial.deploy} == {"nw", "ne"} and len(trial.deploy) == 14
    for number in range(1, 8):
        left, right = trial.deploy["nw", number], trial.deploy["ne", number]
        assert Point(1200 - left.x, left.y) == right


def test_a_step_of_the_trial_takes_the_place_of_its_kind_only(tmp_path):
    (trial,) = trial_of(tmp_path, STEP).trials
    base = PLAN.others[0]
    changed = [s for s in trial.steps if s.unit == "grand_warden" and s.action is Action.ABILITY]
    assert [s.at_s for s in changed] == [20.0]
    assert len(trial.steps) == len(base.steps)
    assert set(trial.steps) - set(base.steps) == set(changed)
    assert [s.at_s for s in trial.steps] == sorted(s.at_s for s in trial.steps)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (STEP.replace('"changed"', '"electro"'), "is a plan of the plan file already"),
        (STEP.replace('"dragons"', '"nothing"'), "there is no plan 'nothing'"),
        (STEP.replace('"grand_warden"', '"archer"'), "has no step ability 'archer'"),
        (STEP.split("[[step]]")[0], r"needs a \[\[step\]\] or a \[\[deploy\]\]"),
        (STEP + "speed = 1\n", "unknown key"),
        (STEP + '[[deploy]]\nedge = "up"\npoints = []\n', "edge must be a side"),
        (STEP + '[[deploy]]\nedge = "nw"\npoints = [[1, 2]]\n', "needs 7 points"),
        (
            STEP + f'[[deploy]]\nedge = "nw"\npoints = {SEVEN.replace("363", "1.5")}\n',
            r"point 1 must be \[x, y\]",
        ),
    ],
)
def test_a_wrong_trial_file_is_refused(tmp_path, text, message):
    with pytest.raises(VisionError, match=message):
        trial_of(tmp_path, text)


def test_a_point_that_is_not_at_the_edge_is_refused():
    plan = load_trial(SHIPPED, PLAN)
    bad = {**plan.trials[0].deploy, ("nw", 1): Point(600, 355)}
    with pytest.raises(VisionError, match="plan 'electro_middle': deploy: "):
        rebuilt(replace(plan, trials=(replace(plan.trials[0], deploy=bad),)))


# --- the turns ----------------------------------------------------------------------------


def battle(turns, plan, units=ELECTRO):
    name = turns.choose(plan, units).name
    turns.played()
    return name


def test_the_turns_go_on_after_a_restart(tmp_path):
    plan = load_trial(SHIPPED, PLAN)
    names = [battle(plan_turns(tmp_path), plan) for _ in range(4)]
    assert names == ["electro", "electro_middle"] * 2
    turns = plan_turns(tmp_path)
    assert [battle(turns, plan) for _ in range(3)] == ["electro", "electro_middle", "electro"]


def test_a_battle_that_did_not_begin_takes_no_turn(tmp_path):
    plan, turns = load_trial(SHIPPED, PLAN), plan_turns(tmp_path)
    assert battle(turns, plan) == "electro"
    assert turns.choose(plan, ELECTRO).name == "electro_middle"
    assert turns.choose(plan, ELECTRO).name == "electro_middle"


def test_other_armies_and_a_plan_without_a_trial_leave_no_trace(tmp_path):
    turns = plan_turns(tmp_path)
    assert [battle(turns, PLAN) for _ in range(2)] == ["electro"] * 2
    plan = load_trial(SHIPPED, PLAN)
    assert battle(turns, plan, ["dragon"]) == "dragons"
    assert not (tmp_path / FILE_NAME).exists()


def test_a_side_that_was_asked_for_is_no_trial():
    plan = edge_first(load_trial(SHIPPED, PLAN), "se")
    assert plan.trials == ()


@pytest.mark.parametrize("text", ["", "[]", '{"last": 3}', "{"])
def test_an_unreadable_file_starts_with_the_plan_itself(tmp_path, text):
    (tmp_path / FILE_NAME).write_text(text, encoding="utf-8")
    plan = load_trial(SHIPPED, PLAN)
    turns = plan_turns(tmp_path)
    assert [battle(turns, plan) for _ in range(3)] == ["electro", "electro_middle", "electro"]


def test_a_file_that_cannot_be_written_does_not_stop_the_turns(tmp_path):
    (tmp_path / "logs").write_text("a file, no directory", encoding="utf-8")
    plan, turns = load_trial(SHIPPED, PLAN), PlanTurns(tmp_path / "logs" / FILE_NAME)
    assert [battle(turns, plan) for _ in range(3)] == ["electro", "electro_middle", "electro"]


# --- whole attacks ------------------------------------------------------------------------


def test_two_battles_play_the_two_plans(config, clock, caplog, monkeypatch, tmp_path):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot")
    layout = shipped_attack_layout()
    # The model knows no Electro Dragon: the trial of the shipped file on the Dragon plan.
    trial = load_trial(SHIPPED, layout.plan).trials[0]
    dragons = layout.plan.others[0]
    changed = replace(dragons, name="dragons_middle", trial_of="dragons", deploy=trial.deploy)
    layout = replace(layout, plan=replace(layout.plan, trials=(changed,)))
    tapped = []
    for _ in range(2):
        sim = AttackSim(clock)
        sim.cards = [Card(unit, x, *KINDS[unit]) for unit, x in frames.DRAGON_ARMY]
        result = Attack(
            config.scout,
            layout,
            frames.shipped_scout_layout(),
            quick_classifier(),
            sim,
            sleep=sim.sleep,
            clock=clock,
            read_bar=sim.read_bar,
            turns=plan_turns(tmp_path),
        ).run(0, lambda _loot: True)
        assert result.status is AttackStatus.DONE and sim.bad == []
        assert result.report.wasted == [] and result.report.deployed["dragon"] == 11
        tapped.append({point for unit, point in sim.deployed if unit == "dragon"})
    messages = [r.getMessage() for r in caplog.records]
    assert [m for m in messages if "attack_plan_chosen" in m] == [
        "event=attack_plan_chosen name=dragons",
        "event=attack_plan_chosen name=dragons_middle",
    ]
    commits = [m for m in messages if "attack_commit" in m]
    assert commits == ["event=attack_commit edge=sw", "event=attack_commit edge=nw"]
    assert tapped[0] == set(layout.battle.deploy["sw"].points)
    assert tapped[1] == {p for (edge, _), p in trial.deploy.items() if edge == "nw"}
