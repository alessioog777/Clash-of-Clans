"""Tests for cocplan.heroes (in-place substitution + real steps from attack_plan.toml)."""

import json
from pathlib import Path

import pytest

from cocplan.cli import main
from cocplan.heroes import (
    HEROES_SCHEMA_VERSION,
    format_hero_lineup_de,
    hero_lineup,
    hero_slots_for_th,
    plan_hero_lineup,
)

DRAGON_PLAN_TOML = """
name = "pekka"
edges = ["sw", "se", "nw", "ne"]

[[step]]
unit = "pekka"
action = "deploy"
points = [1]

[[plan]]
name = "dragons"
when = ["dragon"]
unless = ["pekka"]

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
  unit = "barbarian_king"
  action = "ability"
  at_s = 22

  [[plan.step]]
  unit = "archer_queen"
  action = "ability"
  at_s = 22

  [[plan.step]]
  unit = "grand_warden"
  action = "ability"
  at_s = 30
"""


def test_th12_dragons_in_place_substitution_and_real_plan_steps(tmp_path: Path):
    plan_file = tmp_path / "attack_plan.toml"
    plan_file.write_text(DRAGON_PLAN_TOML, encoding="utf-8")

    slots, verified = hero_slots_for_th(12)
    assert slots == 3
    assert verified is True

    # All free: primary order for dragons on TH12
    assert hero_lineup("dragons", 12, {}, {}, plan_path=plan_file) == [
        "barbarian_king",
        "grand_warden",
        "minion_prince",
    ]

    # Barbarian King busy -> Queen replaces King IN PLACE (King/Queen, Warden, Prince)
    plan = plan_hero_lineup(
        "dragons", 12, available={"barbarian_king": False}, levels={}, plan_path=plan_file
    )
    assert list(plan.lineup) == ["archer_queen", "grand_warden", "minion_prince"]
    assert plan.busy == ("barbarian_king",)
    assert plan.benched == ()
    assert plan.warnings == ()

    aq = plan.assignments[0]
    assert aq.hero_id == "archer_queen"
    assert aq.slot == 1
    assert aq.is_substitute is True
    assert aq.replaced_hero == "barbarian_king"
    assert [(s.action, s.points, s.at_s) for s in aq.steps] == [
        ("deploy", (6,), 4.0),
        ("ability", (), 22.0),
    ]

    gw = plan.assignments[1]
    assert gw.hero_id == "grand_warden"
    assert [(s.action, s.points, s.at_s) for s in gw.steps] == [
        ("deploy", (1,), 4.0),
        ("ability", (), 30.0),
    ]

    # Two heroes busy -> only 2 ready heroes left, Queen still in King's slot
    two_busy = hero_lineup(
        "dragons",
        12,
        available={"barbarian_king": False, "minion_prince": False},
        levels={},
        plan_path=plan_file,
    )
    assert two_busy == ["archer_queen", "grand_warden"]


def test_missing_hero_step_in_plan_emits_clear_warning(tmp_path: Path):
    # Plan without archer_queen steps -> warns that she would never be deployed!
    no_queen = "\n".join(
        line for line in DRAGON_PLAN_TOML.splitlines() if "archer_queen" not in line
    )
    # Remove broken orphan blocks cleanly by writing explicit plan without queen
    plan_file = tmp_path / "no_queen.toml"
    plan_file.write_text(
        """
[[plan]]
name = "dragons"
when = ["dragon"]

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
""",
        encoding="utf-8",
    )
    _ = no_queen

    plan = plan_hero_lineup("dragons", 12, available={"barbarian_king": False}, plan_path=plan_file)
    assert "archer_queen hat keinen Schritt im Plan dragons: sie würde im Kampf nicht gesetzt" in (
        plan.warnings
    )
    assert "archer_queen hat keinen Schritt im Plan dragons" in format_hero_lineup_de(plan)


def test_level_tie_breaks_substitutes_and_invalid_inputs():
    high_rc = hero_lineup(
        "dragons",
        13,
        available={},
        levels={"archer_queen": 45, "royal_champion": 50},
        plan_path=None,
    )
    assert high_rc == ["barbarian_king", "grand_warden", "minion_prince", "royal_champion"]

    high_aq = hero_lineup(
        "dragons",
        13,
        available={},
        levels={"archer_queen": 65, "royal_champion": 25},
        plan_path=None,
    )
    assert high_aq == ["barbarian_king", "grand_warden", "minion_prince", "archer_queen"]

    with pytest.raises(ValueError, match="Unknown archetype"):
        hero_lineup("super_secret_comp", 12, {}, {})
    with pytest.raises(ValueError, match="th="):
        hero_lineup("dragons", 99, {}, {})


def test_cli_heroes_text_and_json_schema(tmp_path: Path, capsys):
    plan_file = tmp_path / "attack_plan.toml"
    plan_file.write_text(DRAGON_PLAN_TOML, encoding="utf-8")

    rc_txt = main(
        [
            "heroes",
            "--th",
            "12",
            "--archetype",
            "dragons",
            "--busy",
            "barbarian_king",
            "--plan",
            str(plan_file),
        ]
    )
    assert rc_txt == 0
    txt = capsys.readouterr().out
    assert "Helden-Aufstellung Rathaus 12" in txt
    assert "1. Archer Queen (archer_queen) [Ersatz für Barbarian King]" in txt
    assert "deploy points=[6] at_s=4 | ability at_s=22" in txt

    rc_json = main(
        [
            "heroes",
            "--th",
            "12",
            "--archetype",
            "dragons",
            "--busy",
            "barbarian_king",
            "--levels",
            "archer_queen=49,grand_warden=34,minion_prince=37",
            "--plan",
            str(plan_file),
            "--json",
        ]
    )
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == HEROES_SCHEMA_VERSION == "cocplan.heroes/1"
    assert payload["lineup"] == ["archer_queen", "grand_warden", "minion_prince"]
    assert payload["assignments"][0]["hero_id"] == "archer_queen"
    assert payload["assignments"][0]["is_substitute"] is True
    assert payload["assignments"][0]["steps"] == [
        {"action": "deploy", "points": [6], "at_s": 4.0},
        {"action": "ability", "points": [], "at_s": 22.0},
    ]
