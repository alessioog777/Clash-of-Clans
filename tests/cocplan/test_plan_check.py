"""Tests for cocplan.plan_check and CLI `python -m cocplan plan-check`."""

import json
from pathlib import Path

from cocplan.cli import main
from cocplan.plan_check import (
    DEFAULT_ATTACK_PLAN_PATH,
    PLANCHECK_SCHEMA_VERSION,
    check_plan_file,
    format_plan_check_de,
)

# Synthetic complete TH12 dragons plan matching config/attack_plan.toml multi-plan syntax.
CLEAN_TH12_DRAGONS_TOML = """
name = "pekka"
edges = ["sw", "se", "nw", "ne"]

[[step]]
unit = "pekka"
action = "deploy"
points = [1]

[[step]]
unit = "barbarian_king"
action = "deploy"
points = [1]

[[step]]
unit = "archer_queen"
action = "deploy"
points = [1]

[[step]]
unit = "grand_warden"
action = "deploy"
points = [1]

[[step]]
unit = "minion_prince"
action = "deploy"
points = [1]

[[step]]
unit = "barbarian_king"
action = "ability"
at_s = 10

[[step]]
unit = "archer_queen"
action = "ability"
at_s = 10

[[step]]
unit = "grand_warden"
action = "ability"
at_s = 10

[[step]]
unit = "minion_prince"
action = "ability"
at_s = 10

[[step]]
action = "spells_left"
points = [1]
at_s = 20

[[plan]]
name = "dragons"
when = ["dragon"]
unless = ["pekka"]

  [[plan.step]]
  unit = "dragon"
  action = "deploy"
  points = [2, 3, 6, 1, 7, 4, 5]

  [[plan.step]]
  unit = "dragon"
  action = "deploy"
  points = [3, 6, 7, 4]

  [[plan.step]]
  unit = "baby_dragon"
  action = "deploy"
  points = [2, 5]

  [[plan.step]]
  unit = "barbarian_king"
  action = "deploy"
  points = [6]
  at_s = 4

  [[plan.step]]
  unit = "archer_queen"
  action = "deploy"
  points = [6]
  at_s = 4

  [[plan.step]]
  unit = "grand_warden"
  action = "deploy"
  points = [1]
  at_s = 4

  [[plan.step]]
  unit = "minion_prince"
  action = "deploy"
  points = [7]
  at_s = 4

  [[plan.step]]
  unit = "wall_wrecker"
  action = "deploy"
  points = [1]
  at_s = 6

  [[plan.step]]
  unit = "battle_blimp"
  action = "deploy"
  points = [1]
  at_s = 6

  [[plan.step]]
  unit = "balloon"
  action = "deploy"
  points = [3, 6, 7, 4]
  each = 2
  at_s = 16

  [[plan.step]]
  unit = "rage_spell"
  action = "spell"
  points = [2]
  at_s = 20

  [[plan.step]]
  unit = "barbarian_king"
  action = "ability"
  at_s = 22

  [[plan.step]]
  unit = "archer_queen"
  action = "ability"
  at_s = 22

  [[plan.step]]
  unit = "earthquake_spell"
  action = "spell"
  points = [1]
  each = 3
  at_s = 24

  [[plan.step]]
  unit = "lightning_spell"
  action = "spell"
  points = [1, 2]
  each = 3
  at_s = 26

  [[plan.step]]
  unit = "minion_prince"
  action = "ability"
  at_s = 28

  [[plan.step]]
  unit = "grand_warden"
  action = "ability"
  at_s = 30

  [[plan.step]]
  action = "spells_left"
  points = [1, 2]
  at_s = 40
"""


def test_clean_dragons_plan_passes_with_zero_errors_and_zero_warnings(tmp_path: Path, capsys):
    plan_file = tmp_path / "attack_plan.toml"
    plan_file.write_text(CLEAN_TH12_DRAGONS_TOML, encoding="utf-8")

    rc = main(["plan-check", "--plan", str(plan_file), "--th", "12", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == PLANCHECK_SCHEMA_VERSION == "cocplan.plancheck/1"
    assert payload["ok"] is True
    assert payload["error_count"] == 0

    dragons = next(p for p in payload["plans"] if p["plan_name"] == "dragons")
    assert dragons["ok"] is True
    assert dragons["issues"] == []


def test_missing_queen_gives_error_and_exit_code_1(tmp_path: Path, capsys):
    # Remove archer_queen deploy & ability, underdeploy balloons (5 instead of 8), overdeploy dragon
    broken = """
[[plan]]
name = "dragons"
when = ["dragon"]

  [[plan.step]]
  unit = "dragon"
  action = "deploy"
  points = [2, 3, 6, 1, 7, 4]
  each = 2

  [[plan.step]]
  unit = "baby_dragon"
  action = "deploy"
  points = [2, 5]

  [[plan.step]]
  unit = "barbarian_king"
  action = "deploy"
  points = [6]
  at_s = 4

  [[plan.step]]
  unit = "grand_warden"
  action = "deploy"
  points = [1]
  at_s = 4

  [[plan.step]]
  unit = "minion_prince"
  action = "deploy"
  points = [7]
  at_s = 4

  [[plan.step]]
  unit = "wall_wrecker"
  action = "deploy"
  points = [1]
  at_s = 6

  [[plan.step]]
  unit = "battle_blimp"
  action = "deploy"
  points = [1]
  at_s = 6

  [[plan.step]]
  unit = "balloon"
  action = "deploy"
  points = [2, 3, 6, 7, 4]
  at_s = 16

  [[plan.step]]
  unit = "barbarian_king"
  action = "ability"
  at_s = 22

  [[plan.step]]
  unit = "earthquake_spell"
  action = "spell"
  points = [1]
  each = 3
  at_s = 24

  [[plan.step]]
  unit = "lightning_spell"
  action = "spell"
  points = [1, 2]
  each = 3
  at_s = 26

  [[plan.step]]
  unit = "grand_warden"
  action = "ability"
  at_s = 30
"""
    plan_file = tmp_path / "broken_plan.toml"
    plan_file.write_text(broken, encoding="utf-8")

    rc = main(["plan-check", "--plan", str(plan_file), "--th", "12"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "FEHLER" in out
    assert "archer_queen hat keinen Schritt im Plan dragons" in out
    assert "3 Balloon bleiben übrig" in out
    assert "Plan setzt 12 Dragon, Armee hat 11" in out
    assert "rage_spell" in out


def test_ability_before_deploy_is_flagged_as_error(tmp_path: Path):
    plan_file = tmp_path / "bad_ability.toml"
    plan_file.write_text(
        CLEAN_TH12_DRAGONS_TOML.replace(
            '  unit = "barbarian_king"\n  action = "ability"\n  at_s = 22',
            '  unit = "barbarian_king"\n  action = "ability"\n  at_s = 2',
        ),
        encoding="utf-8",
    )
    report = check_plan_file(plan_file, th=12)
    assert report.ok is False
    codes = {iss.code for p in report.plans for iss in p.issues if iss.severity == "error"}
    assert "ability_before_deploy" in codes


def test_real_repo_attack_plan_toml_is_checked_cleanly():
    report = check_plan_file(DEFAULT_ATTACK_PLAN_PATH, th=12)
    assert len(report.plans) >= 1
    assert "Angriffsplan-Prüfung (TH12" in format_plan_check_de(report)


def test_non_meta_plan_missing_hero_is_flagged_in_tmp_path(tmp_path: Path):
    plan_file = tmp_path / "pekka_missing_hero.toml"
    plan_file.write_text(
        """
name = "pekka"
edges = ["sw"]

[[step]]
unit = "pekka"
action = "deploy"
points = [1]

[[step]]
unit = "barbarian_king"
action = "deploy"
points = [1]

[[step]]
unit = "archer_queen"
action = "deploy"
points = [1]

[[step]]
unit = "grand_warden"
action = "deploy"
points = [1]
""",
        encoding="utf-8",
    )
    report = check_plan_file(plan_file, th=12)
    pekka = next(p for p in report.plans if p.plan_name == "pekka")
    assert pekka.ok is False
    assert any(i.code == "missing_hero" and i.unit == "minion_prince" for i in pekka.issues)


def test_non_meta_and_unnamed_default_plans_are_checked(tmp_path: Path):
    # Top-level plan without `name` uses "default" (even if pekka appears) and checks heroes/steps.
    plan_file = tmp_path / "custom.toml"
    plan_file.write_text(
        """
edges = ["sw"]

[[step]]
unit = "pekka"
action = "deploy"
points = [1]

[[plan]]
name = "my_custom_hybrid"
when = ["hog_rider"]

  [[plan.step]]
  unit = "hog_rider"
  action = "deploy"
  points = [1]

  [[plan.step]]
  unit = "barbarian_king"
  action = "deploy"
  points = [1]
  at_s = 10

  [[plan.step]]
  unit = "barbarian_king"
  action = "ability"
  at_s = 5
""",
        encoding="utf-8",
    )
    report = check_plan_file(plan_file, th=12)
    assert report.ok is False
    names = [p.plan_name for p in report.plans]
    assert names == ["default", "my_custom_hybrid"]

    default_res = report.plans[0]
    assert any(i.code == "archetype_not_th_meta" for i in default_res.issues)
    assert any(i.code == "missing_hero" and i.unit == "minion_prince" for i in default_res.issues)
    assert not any(i.code == "missing_troop" for i in default_res.issues)

    custom_res = report.plans[1]
    assert any(i.code == "archetype_not_th_meta" for i in custom_res.issues)
    assert any(i.code == "unordered_step_time" for i in custom_res.issues)
    assert any(i.code == "ability_before_deploy" for i in custom_res.issues)
    assert any(i.code == "missing_hero" and i.unit == "archer_queen" for i in custom_res.issues)
    assert any(i.code == "no_spells_in_plan" for i in custom_res.issues)
