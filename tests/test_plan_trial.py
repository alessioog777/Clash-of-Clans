"""A plan on trial: every second battle plays it, also after a restart (plan_trial), and the
line that sums up a battle (attack_report)."""

import logging
import tomllib
from dataclasses import replace

import frames
import pytest
from attack_rig import KINDS, AttackSim, Card, quick_classifier, shipped_attack_layout
from conftest import logged
from test_attack_plan import rebuilt

from cocbot.attack import Attack, AttackStatus
from cocbot.attack_layout import load_attack_layout
from cocbot.attack_plan import Action, Early, edge_first, load_attack_plan
from cocbot.attack_report import Report, format_report
from cocbot.battle_result import BattleResult
from cocbot.config import parse_config
from cocbot.enemy_hall import Hall
from cocbot.errors import VisionError
from cocbot.geometry import Point
from cocbot.plan_trial import FILE_NAME, HALL_ABOVE, PlanTurns, load_trial, plan_turns
from cocbot.vision import TEMPLATES_DIR

CONFIG = frames.REPO_ROOT / "config"
PLAN = load_attack_plan(CONFIG / "attack_plan.toml")
SHIPPED = CONFIG / "attack_trial.toml"
# The trial of 26.12. with deploy points and steps of its own.
MIDDLE = frames.REPO_ROOT / "tests" / "data" / "plan" / "trial_middle.toml"
ELECTRO = ["electro_dragon", "grand_warden"]
STEP = """
name = "changed"
trial_of = "dragons"
[[step]]
unit = "grand_warden"
action = "ability"
at_s = 20
"""
EARLY = "warden_early=- warden_would_fire=-"
UPPER = Point(500, HALL_ABOVE - 1)
LOWER = Point(500, HALL_ABOVE)
SEVEN = "[[363,178],[230,277],[287,234],[439,121],[495,78],[329,202],[396,153]]"


def trial_of(tmp_path, text):
    path = tmp_path / "trial.toml"
    path.write_text(text, encoding="utf-8")
    return load_trial(path, PLAN)


def loaded(file=None):
    data = tomllib.loads((CONFIG / "default.toml").read_text(encoding="utf-8"))
    config = parse_config(data, frames.REPO_ROOT)
    assert config.attack.trial_file is None
    if file is not None:
        config = replace(config, attack=replace(config.attack, trial_file=file))
    return load_attack_layout(config, TEMPLATES_DIR).plan


def test_the_trial_is_off_by_default_and_fits_the_layout():
    assert loaded().trials == ()
    plan = loaded(MIDDLE)
    (trial,) = plan.trials
    electro = next(one for one in plan.others if one.name == "electro")
    assert (trial.name, trial.trial_of) == ("electro_middle", "electro")
    # The two plans differ in the deploy points and the steps and in nothing else.
    same = replace(trial, name="electro", trial_of="", deploy={}, steps=electro.steps)
    assert same == electro
    assert {edge for edge, _ in trial.deploy} == {"nw", "ne"} and len(trial.deploy) == 14
    for number in range(1, 8):
        left, right = trial.deploy["nw", number], trial.deploy["ne", number]
        assert Point(1200 - left.x, left.y) == right


def test_the_shipped_trial_differs_in_the_ability_of_the_warden_only():
    plan = loaded(SHIPPED)
    (trial,) = plan.trials
    electro = next(one for one in plan.others if one.name == "electro")
    assert (trial.name, trial.trial_of) == ("electro_warden", "electro")
    assert replace(trial, name="electro", trial_of="", steps=electro.steps) == electro
    assert len(trial.steps) == len(electro.steps)
    pairs = [(a, b) for a, b in zip(electro.steps, trial.steps, strict=True) if a != b]
    ((normal, tried),) = pairs
    assert (normal.unit, normal.action) == ("grand_warden", Action.ABILITY)
    assert normal.early is Early.SHADOW and tried == replace(normal, early=Early.USE)


def test_the_funnel_trial_is_the_funnel_and_changes_nothing_else():
    electro = next(one for one in PLAN.others if one.name == "electro")
    (trial,) = load_trial(MIDDLE, PLAN).trials

    def steps(plan, unit, action):
        found = [s for s in plan.steps if (s.unit, s.action) == (unit, action)]
        return [(s.at_s, s.points, s.each) for s in found]

    changed = {
        ("electro_dragon", Action.DEPLOY): [
            (0, (2, 3, 4, 5), 1),
            (8, (6, 1, 7), 2),
            (8, (1,), 1),
        ],
        ("grand_warden", Action.DEPLOY): [(9, (1,), 1)],
        ("minion_prince", Action.DEPLOY): [(12, (7,), 1)],
        ("dragon_duke", Action.DEPLOY): [(13, (1,), 1)],
        ("royal_champion", Action.DEPLOY): [(14, (1,), 1)],
        ("stone_slammer", Action.DEPLOY): [(15, (1,), 1)],
        ("balloon", Action.DEPLOY): [(20, (6, 7), 4)],
        # As many Rages as in the plan, each on its point.
        ("rage_spell", Action.SPELL): [
            (17, (3,), 1),
            (27, (4,), 1),
            (35, (5,), 1),
            (43, (2,), 1),
            (49, (1,), 1),
        ],
        ("freeze_spell", Action.SPELL): [(30, (4,), 1)],
        ("grand_warden", Action.ABILITY): [(40, (), 1)],
    }
    for (unit, action), wanted in changed.items():
        assert steps(trial, unit, action) == wanted
        old = steps(electro, unit, action)
        assert sum(len(p) * each for _, p, each in wanted) == sum(len(p) * n for _, p, n in old)
        assert sorted({q for _, p, _ in wanted for q in p}) == sorted(
            {q for _, p, _ in old for q in p}
        )
    kept = [s for s in electro.steps if (s.unit, s.action) not in changed]
    assert [s for s in trial.steps if (s.unit, s.action) not in changed] == kept
    # Every card is out before the last step takes the spells that are left.
    assert trial.steps[-1].action is Action.SPELLS_LEFT
    order = [s.unit for s in trial.steps if s.action is Action.DEPLOY]
    assert order[:4] == ["electro_dragon"] * 3 + ["grand_warden"]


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
    plan = load_trial(MIDDLE, PLAN)
    bad = {**plan.trials[0].deploy, ("nw", 1): Point(600, 355)}
    with pytest.raises(VisionError, match="plan 'electro_middle': deploy: "):
        rebuilt(replace(plan, trials=(replace(plan.trials[0], deploy=bad),)))


# --- the turns ----------------------------------------------------------------------------


def battle(turns, plan, units=ELECTRO, hall=UPPER):
    name = turns.settle(turns.choose(plan, units), hall).name
    turns.played()
    return name


def test_the_turns_go_on_after_a_restart(tmp_path):
    plan = load_trial(MIDDLE, PLAN)
    names = [battle(plan_turns(tmp_path), plan) for _ in range(4)]
    assert names == ["electro", "electro_middle"] * 2
    turns = plan_turns(tmp_path)
    assert [battle(turns, plan) for _ in range(3)] == ["electro", "electro_middle", "electro"]


def test_a_battle_that_did_not_begin_takes_no_turn(tmp_path):
    plan, turns = load_trial(MIDDLE, PLAN), plan_turns(tmp_path)
    assert battle(turns, plan) == "electro"
    assert turns.choose(plan, ELECTRO).name == "electro_middle"
    assert turns.choose(plan, ELECTRO).name == "electro_middle"


@pytest.mark.parametrize("hall", [None, LOWER])
def test_a_base_that_does_not_take_part_takes_no_turn(tmp_path, hall):
    plan, turns = load_trial(MIDDLE, PLAN), plan_turns(tmp_path)
    assert battle(turns, plan, hall=hall) == "electro" and turns.eligible is False
    assert not (tmp_path / FILE_NAME).exists()
    assert battle(turns, plan) == "electro" and turns.eligible is True
    # The turn of the trial waits for the next base that takes part.
    assert battle(turns, plan, hall=hall) == "electro" and turns.eligible is False
    assert battle(plan_turns(tmp_path), plan, hall=hall) == "electro"
    assert battle(turns, plan) == "electro_middle" and turns.eligible is True


def test_other_armies_and_a_plan_without_a_trial_leave_no_trace(tmp_path):
    turns = plan_turns(tmp_path)
    assert [battle(turns, PLAN) for _ in range(2)] == ["electro"] * 2
    plan = load_trial(MIDDLE, PLAN)
    assert battle(turns, plan, ["dragon"]) == "dragons" and turns.eligible is None
    assert not (tmp_path / FILE_NAME).exists()


def test_a_side_that_was_asked_for_is_no_trial():
    plan = edge_first(load_trial(MIDDLE, PLAN), "se")
    assert plan.trials == ()


@pytest.mark.parametrize("text", ["", "[]", '{"last": 3}', "{"])
def test_an_unreadable_file_starts_with_the_plan_itself(tmp_path, text):
    (tmp_path / FILE_NAME).write_text(text, encoding="utf-8")
    plan = load_trial(MIDDLE, PLAN)
    turns = plan_turns(tmp_path)
    assert [battle(turns, plan) for _ in range(3)] == ["electro", "electro_middle", "electro"]


def test_a_file_that_cannot_be_written_does_not_stop_the_turns(tmp_path):
    (tmp_path / "logs").write_text("a file, no directory", encoding="utf-8")
    plan, turns = load_trial(MIDDLE, PLAN), PlanTurns(tmp_path / "logs" / FILE_NAME)
    assert [battle(turns, plan) for _ in range(3)] == ["electro", "electro_middle", "electro"]


# --- whole attacks ------------------------------------------------------------------------


@pytest.fixture
def messages(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot")
    return lambda name: [m for m in logged(caplog) if m.startswith(f"event={name} ")]


def on_dragons(steps=False):
    """The shipped layout with the trial of ``MIDDLE`` on the Dragon plan: the model
    knows no Electro Dragon."""
    layout = shipped_attack_layout()
    trial = load_trial(MIDDLE, layout.plan).trials[0]
    changed = replace(
        layout.plan.others[0], name="dragons_middle", trial_of="dragons", deploy=trial.deploy
    )
    if steps:
        as_dragons = [
            replace(s, unit="dragon") if s.unit == "electro_dragon" else s for s in trial.steps
        ]
        changed = replace(changed, steps=tuple(as_dragons))
    return replace(layout, plan=replace(layout.plan, trials=(changed,)))


def fight(config, clock, layout, turns):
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
        turns=turns,
    ).run(0, lambda _loot: True)
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert result.report.wasted == [] and result.report.deployed["dragon"] == 11
    return sim


def test_two_battles_play_the_two_plans(config, clock, messages, monkeypatch, tmp_path):
    hall = Hall(Point(450, 200), 0.9, "th19_gold")
    monkeypatch.setattr("cocbot.enemy_hall.find_hall", lambda _frame: hall)
    layout = on_dragons()
    tapped = []
    for _ in range(2):
        sim = fight(config, clock, layout, plan_turns(tmp_path))
        tapped.append({point for unit, point in sim.deployed if unit == "dragon"})
    assert messages("attack_plan_chosen") == [
        "event=attack_plan_chosen name=dragons trial_eligible=true",
        "event=attack_plan_chosen name=dragons_middle trial_eligible=true",
    ]
    commits = ["event=attack_commit edge=sw", "event=attack_commit edge=nw"]
    assert messages("attack_commit") == commits
    assert tapped[0] == set(layout.battle.deploy["sw"].points)
    trial = layout.plan.trials[0]
    assert tapped[1] == {p for (edge, _), p in trial.deploy.items() if edge == "nw"}
    line = f"hall_x=450 hall_y=200 hall_level=19 left=- stars=3 percent=100 {EARLY}"
    assert messages("battle_report") == [
        f"event=battle_report plan=dragons trial_eligible=true side=sw {line}",
        f"event=battle_report plan=dragons_middle trial_eligible=true side=nw {line}",
    ]


def test_a_low_hall_is_attacked_by_the_plan_itself(config, clock, messages, monkeypatch, tmp_path):
    monkeypatch.setattr("cocbot.enemy_hall.find_hall", lambda _frame: Hall(LOWER, 0.9, "th17"))
    (tmp_path / FILE_NAME).write_text('{"last": {"dragons": "dragons"}}', encoding="utf-8")
    layout = on_dragons()
    sim = fight(config, clock, layout, plan_turns(tmp_path))
    points = {point for unit, point in sim.deployed if unit == "dragon"}
    assert points == set(layout.battle.deploy["sw"].points)
    chosen = "event=attack_plan_chosen name=dragons trial_eligible=false"
    assert messages("attack_plan_chosen") == [chosen]
    assert "plan=dragons trial_eligible=false side=sw" in messages("battle_report")[0]


def test_the_funnel_goes_out_first(config, clock, monkeypatch, tmp_path):
    """The steps of that trial: four on the flanks, seven through the middle, 8 s on."""
    monkeypatch.setattr("cocbot.enemy_hall.find_hall", lambda _: Hall(Point(800, 200), 0.9))
    (tmp_path / FILE_NAME).write_text('{"last": {"dragons": "dragons"}}', encoding="utf-8")
    layout = on_dragons(steps=True)
    sim = fight(config, clock, layout, plan_turns(tmp_path))
    # The Dragon plan has no aim for its spells, so the first side of the trial is taken.
    numbers = {point: n for (_, n), point in layout.plan.trials[0].deploy.items()}
    dragons = [numbers[point] for unit, point in sim.deployed if unit == "dragon"]
    assert dragons[:4] == [2, 3, 4, 5]
    assert sorted(dragons[4:]) == [1, 1, 1, 6, 6, 7, 7]


def test_the_report_line_says_what_is_not_known():
    report = Report(plan="electro", cards={"balloon": 8, "rage_spell": 5, "unknown": 1})
    report.deployed = {"balloon": 6, "rage_spell": 5}
    assert report.left() == {"balloon": 2, "unknown": 1}
    assert format_report(report, None) == (
        "event=battle_report plan=electro trial_eligible=- side=- hall_x=- hall_y=- "
        "hall_level=- left=balloon:2,unknown:1 stars=? percent=? " + EARLY
    )
    line = format_report(report, BattleResult(stars=0, percent=None))
    assert line.endswith("stars=0 percent=? " + EARLY)


def test_no_battle_that_counts_plays_a_trial():
    """Tournament and war build their attack without turns, so the trial has none."""
    source = frames.REPO_ROOT / "src" / "cocbot"
    users = {p.name for p in source.glob("*.py") if "plan_turns" in p.read_text(encoding="utf-8")}
    assert users == {"plan_trial.py", "attack_cli.py", "farm.py"}
    plan = load_trial(SHIPPED, PLAN)
    for _ in range(3):
        assert battle(PlanTurns(None, on=False), plan) == "electro"
