"""The bookkeeping of ``siege_trial``: turns, lines, the configuration, the farm, the report."""

import importlib.util
import json
import random
from dataclasses import replace
from types import SimpleNamespace

import pytest
from attack_rig import quick_classifier, shipped_attack_layout
from frames import REPO_ROOT, shipped_scout_layout

from cocbot import farm
from cocbot.attack import AttackResult, AttackStatus
from cocbot.attack_layout import _check_plan
from cocbot.attack_plan import Action, load_attack_plan
from cocbot.attack_report import Report
from cocbot.battle_result import BattleResult
from cocbot.config import parse_config
from cocbot.errors import ConfigError, VisionError
from cocbot.siege_look import BANNER, BLIMP, SLAMMER
from cocbot.siege_trial import (
    CLAN_RAGE,
    LINES_NAME,
    TURNS_NAME,
    PairTurns,
    SiegeTrial,
    hall_down,
    siege_trial_for,
)

PLAN = load_attack_plan(REPO_ROOT / "config" / "attack_plan.toml")
HIGH = next(one for one in PLAN.others if one.name == "dragons_high")
UNITS = ["dragon", SLAMMER, "rage_spell", CLAN_RAGE]
BATTLE = Report(plan="dragons_high", side="nw", deployed={"dragon": 17, SLAMMER: 1})

spec = importlib.util.spec_from_file_location(
    "siege_trial_report", REPO_ROOT / "scripts" / "siege_trial_report.py"
)
siege_trial_report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(siege_trial_report)


def trial_on(config, **changes):
    return replace(config, attack=replace(config.attack, siege_trial=True, **changes))


# --- turns --------------------------------------------------------------------------------


def play(path, count: int, seed: int) -> list[str]:
    rng, sides = random.Random(seed), []
    for _ in range(count):
        turns = PairTurns(path, rng)  # a new run each time
        sides.append(turns.next("a"))
        turns.used("a")
    return sides


def test_every_pair_has_both_machines_in_an_order_of_its_own(tmp_path):
    sides = play(tmp_path / "turns.json", 60, seed=3)
    pairs = [tuple(sides[n : n + 2]) for n in range(0, 60, 2)]
    assert set(pairs) == {(SLAMMER, BLIMP), (BLIMP, SLAMMER)}
    assert 8 <= pairs.count((SLAMMER, BLIMP)) <= 22


def test_a_turn_stays_until_it_is_used_and_plans_have_their_own(tmp_path):
    path = tmp_path / "logs" / "turns.json"
    first = PairTurns(path, random.Random(1)).next("a")
    for seed in range(8):
        assert PairTurns(path, random.Random(seed)).next("a") == first
    PairTurns(path, random.Random(5)).used("b")
    assert PairTurns(path, random.Random(5)).next("a") == first


@pytest.mark.parametrize(
    "text",
    ["", "{", "[]", '{"left": 3}', '{"left": {"a": ["wall_wrecker"]}}', '{"left": {"a": [[]]}}',
     f'{{"left": {{"a": ["{SLAMMER}", "{SLAMMER}"]}}}}'],
)  # fmt: skip
def test_a_broken_file_begins_a_new_pair(tmp_path, text):
    path = tmp_path / "turns.json"
    path.write_text(text, encoding="utf-8")
    assert set(play(path, 2, seed=0)) == {SLAMMER, BLIMP}


def test_a_file_that_cannot_be_written_keeps_the_turns_in_memory(tmp_path):
    path = tmp_path / "turns.json"
    path.mkdir()  # no file can take its place
    turns, sides = PairTurns(path, random.Random(0)), []
    for _ in range(4):
        sides.append(turns.next("a"))
        turns.used("a")
    assert set(sides[:2]) == set(sides[2:]) == {SLAMMER, BLIMP}


# --- lines --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stars", "percent", "down"),
    [(0, 45, False), (1, 40, True), (1, 50, False), (1, 77, False), (1, None, None),
     (2, None, True), (3, 100, True), (None, 60, None)],
)  # fmt: skip
def test_the_stars_tell_whether_the_hall_fell(stars, percent, down):
    assert hall_down(BattleResult(stars=stars, percent=percent)) is down


def test_a_line_is_written_for_every_battle_of_the_plan_that_began(tmp_path):
    trial = SiegeTrial("dragons_high", tmp_path)
    assert not trial.begin(PLAN, UNITS, SLAMMER)
    trial.finish(BATTLE, None)
    assert not (tmp_path / LINES_NAME).exists()
    assert not trial.begin(HIGH, UNITS, None)  # a machine the bot has no picture of
    trial.finish(BATTLE, None)
    assert trial.begin(HIGH, UNITS, SLAMMER)
    trial.finish(Report(), None)  # nothing was deployed
    assert trial.begin(HIGH, UNITS, BANNER)
    side = trial.choose({SLAMMER, BLIMP, BANNER})
    trial.finish(BATTLE, None)  # its result was never seen
    trial.finish(BATTLE, None)
    found = [json.loads(line) for line in (tmp_path / LINES_NAME).read_text().splitlines()]
    assert [(line["why"], line["assigned"]) for line in found] == [("other_card", None), ("", side)]
    assert found[1]["stars"] is found[1]["hall_down"] is None
    left = json.loads((tmp_path / TURNS_NAME).read_text())["left"]["dragons_high"]
    assert [side, *left] in ([SLAMMER, BLIMP], [BLIMP, SLAMMER])


def test_a_line_that_cannot_be_written_stops_nothing(tmp_path):
    (tmp_path / LINES_NAME).mkdir()
    trial = SiegeTrial("dragons_high", tmp_path)
    trial.begin(HIGH, UNITS, SLAMMER)
    trial.finish(BATTLE, None)


# --- the configuration --------------------------------------------------------------------


def test_the_trial_is_off_by_default(config):
    assert config.attack.siege_trial is False
    assert config.attack.siege_trial_plan == "dragons_high"
    assert siege_trial_for(config, PLAN) is None
    assert siege_trial_for(trial_on(config), PLAN) is not None


@pytest.mark.parametrize(
    ("key", "value"), [("siege_trial", 1), ("siege_trial_plan", ""), ("siege_trial_plan", True)]
)
def test_wrong_values_are_refused(default_data, key, value):
    default_data["attack"][key] = value
    with pytest.raises(ConfigError, match=f"attack.{key}:"):
        parse_config(default_data, REPO_ROOT)


def test_a_plan_that_cannot_play_the_trial_is_refused_only_while_it_is_on(config):
    with pytest.raises(ConfigError, match="there is no plan 'dragon' .only pekka, dragons"):
        siege_trial_for(trial_on(config, siege_trial_plan="dragon"), PLAN)
    with pytest.raises(ConfigError, match="'pekka' has no step for stone_slammer and battle_bl"):
        siege_trial_for(trial_on(config, siege_trial_plan="pekka"), PLAN)
    old = replace(HIGH, steps=tuple(step for step in HIGH.steps if step.unit != BLIMP))
    plan = replace(PLAN, others=(old,))
    with pytest.raises(ConfigError, match="has no step for battle_blimp: add one, or set siege_t"):
        siege_trial_for(trial_on(config), plan)
    assert siege_trial_for(config, plan) is None
    layout = shipped_attack_layout()
    _check_plan(plan, layout.battle, layout.bar, REPO_ROOT)
    icons = tuple(icon for icon in layout.bar.icons if icon.unit != BLIMP)
    with pytest.raises(VisionError, match="unknown unit 'battle_blimp'"):
        _check_plan(PLAN, layout.battle, replace(layout.bar, icons=icons), REPO_ROOT)


def test_in_every_plan_the_blimp_goes_where_and_when_the_slammer_goes():
    found = 0
    for plan in (PLAN, *PLAN.others):
        sieges = {
            unit: [replace(s, unit="") for s in plan.steps if s.unit == unit]
            for unit in (SLAMMER, BLIMP)
        }
        assert sieges[SLAMMER] == sieges[BLIMP], plan.name
        found += len(sieges[BLIMP])
        assert all(s.action is Action.DEPLOY for s in sieges[BLIMP])
    assert found == 4


@pytest.fixture
def farm_files(monkeypatch):
    layout = shipped_attack_layout()
    monkeypatch.setattr("cocbot.attack_layout.load_attack_layout", lambda *_: layout)
    monkeypatch.setattr("cocbot.scout_layout.load_scout_layout", lambda *_: shipped_scout_layout())
    monkeypatch.setattr("cocbot.opponent.choice_for", lambda *_: lambda _device: None)


@pytest.mark.usefixtures("farm_files")
@pytest.mark.parametrize("on", [False, True])
def test_only_the_farm_hands_the_trial_to_its_attacks(window_config, monkeypatch, on):
    seen = []

    class Attack:
        def __init__(self, *args, **kwargs):
            seen.append(kwargs["siege_trial"])

        def run(self, *args):
            return AttackResult(status=AttackStatus.DONE, home=True)

    monkeypatch.setattr(farm, "Attack", Attack)
    config = trial_on(window_config) if on else window_config
    handle = farm.make_farm(config, quick_classifier())(lambda _ctx: None)
    for _ in range(2):
        handle.__self__._start_attack(SimpleNamespace(device=None))
    # One for the whole run: it remembers the turns when the file cannot be written.
    assert seen[0] is seen[1] and (seen[0] is not None) is on
    for name in ("attack_cli", "ranked_run", "war_attack"):
        assert "siege_trial" not in (REPO_ROOT / f"src/cocbot/{name}.py").read_text("utf-8")


@pytest.mark.usefixtures("farm_files")
def test_a_wrong_trial_stops_the_farm_before_the_run(window_config):
    with pytest.raises(ConfigError, match="siege_trial_plan"):
        farm.make_farm(trial_on(window_config, siege_trial_plan="nothing"), quick_classifier())


# --- the report ---------------------------------------------------------------------------


def line(assigned, stars, percent, *, deployed="same", level=19, why=""):
    result = BattleResult(stars=stars, percent=percent)
    return json.dumps(
        {
            "assigned": assigned,
            "deployed": assigned if deployed == "same" else deployed,
            "why": why,
            "hall_level": level,
            "stars": stars,
            "percent": percent,
            "hall_down": hall_down(result),
        }
    )


LINES = [
    line(SLAMMER, 3, 100),
    line(SLAMMER, 1, 70),
    line(BLIMP, 2, 80),
    line(BLIMP, 3, 100),
    line(BLIMP, 0, 30, deployed=SLAMMER),
    line(BLIMP, None, None),
    line(BLIMP, 3, 100, level=17),
    line(None, 1, 60, deployed=SLAMMER, why="not_offered"),
    line(None, 1, 60, deployed=SLAMMER, why="castle_empty"),
    '{"assigned": "battle',
]


def test_the_report_goes_by_turn_and_by_machine():
    found = siege_trial_report.battles(LINES)
    out = siege_trial_report.report(found, 19)
    assert out[0] == "9 battles, 7 of them with a turn, 6 of these against town hall 19"
    assert out[1] == "no turn: not_offered 1, castle_empty 1"
    by_turn, by_machine = out[2:6], out[6:10]
    assert "n=2 " in by_turn[1] and "hall fell= 50% (1/2)" in by_turn[1]
    assert "n=4 " in by_turn[2] and "hall fell= 67% (2/3)" in by_turn[2]
    assert "stars=1.67" in by_turn[2] and "percent= 70.0 (n=3)" in by_turn[2]
    assert "hall fell +17 points more often (" in by_turn[3]
    assert "hall fell= 33% (1/3)" in by_machine[1] and "(2/2)" in by_machine[2]
    assert "17 battle_blimp" in out[-1]


def test_the_report_reads_files(tmp_path, capsys):
    path = tmp_path / LINES_NAME
    path.write_text("\n".join(LINES), encoding="utf-8")
    assert siege_trial_report.main([str(path)]) == 0
    assert capsys.readouterr().out.startswith("9 battles, 7 of them")
    path.write_text("", encoding="utf-8")
    assert siege_trial_report.main([str(path)]) == 0
    assert siege_trial_report.main([str(tmp_path / "none.jsonl")]) == 1
