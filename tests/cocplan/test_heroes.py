"""Tests for cocplan.heroes and CLI `python -m cocplan heroes`."""

import json

import pytest

from cocplan.cli import main
from cocplan.heroes import (
    HEROES_SCHEMA_VERSION,
    format_hero_lineup_de,
    hero_lineup,
    hero_slots_for_th,
    plan_hero_lineup,
)


def test_th12_dragons_all_free_king_busy_and_two_busy():
    slots, verified = hero_slots_for_th(12)
    assert slots == 3
    assert verified is True

    # All free: primary order for dragons on TH12
    assert hero_lineup("dragons", 12, {}, {}) == [
        "barbarian_king",
        "grand_warden",
        "minion_prince",
    ]

    # Barbarian King busy -> Archer Queen substitutes into the 3-hero lineup
    plan = plan_hero_lineup("dragons", 12, available={"barbarian_king": False}, levels={})
    assert list(plan.lineup) == ["grand_warden", "minion_prince", "archer_queen"]
    assert plan.busy == ("barbarian_king",)
    assert plan.benched == ()

    aq_role = next(a for a in plan.assignments if a.hero_id == "archer_queen")
    assert aq_role.is_substitute is True
    assert aq_role.replaced_hero == "barbarian_king"
    assert aq_role.plan_step == "funnel_edge"
    assert aq_role.ability_hint == "ability_at_12s"

    gw_role = next(a for a in plan.assignments if a.hero_id == "grand_warden")
    assert gw_role.plan_step == "deploy_with_dragons"
    assert gw_role.ability_hint == "ability_at_22s"

    # Two heroes busy -> only 2 ready heroes left out of 3 slots
    two_busy = hero_lineup(
        "dragons", 12, available={"barbarian_king": False, "minion_prince": False}, levels={}
    )
    assert two_busy == ["grand_warden", "archer_queen"]


def test_level_tie_breaks_substitutes_deterministically():
    # On TH13 (4 slots, 5 unlocked heroes), dragons has 3 primary heroes (bk, gw, mp)
    # and 2 substitutes (archer_queen, royal_champion) competing for slot 4 -> higher level wins!
    high_rc = hero_lineup(
        "dragons",
        13,
        available={},
        levels={"archer_queen": 45, "royal_champion": 50},
    )
    assert high_rc == ["barbarian_king", "grand_warden", "minion_prince", "royal_champion"]

    high_aq = hero_lineup(
        "dragons",
        13,
        available={},
        levels={"archer_queen": 65, "royal_champion": 25},
    )
    assert high_aq == ["barbarian_king", "grand_warden", "minion_prince", "archer_queen"]


def test_unknown_archetype_raises_clear_error():
    with pytest.raises(ValueError, match="Unknown archetype"):
        hero_lineup("super_secret_comp", 12, {}, {})
    with pytest.raises(ValueError, match="th="):
        hero_lineup("dragons", 99, {}, {})


def test_cli_heroes_text_and_json_schema(capsys):
    rc_txt = main(["heroes", "--th", "12", "--archetype", "dragons", "--busy", "barbarian_king"])
    assert rc_txt == 0
    txt = capsys.readouterr().out
    assert "Helden-Aufstellung Rathaus 12" in txt
    assert "Archer Queen (archer_queen)" in txt
    assert "Ersatz für Barbarian King" in txt
    assert "deploy_with_dragons" in txt
    assert "ability_at_22s" in txt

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
            "--json",
        ]
    )
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == HEROES_SCHEMA_VERSION == "cocplan.heroes/1"
    assert payload["town_hall"] == 12
    assert payload["hero_slots"] == 3
    assert payload["slots_verified"] is True
    assert payload["busy"] == ["barbarian_king"]
    assert payload["lineup"] == ["grand_warden", "minion_prince", "archer_queen"]
    assert payload["assignments"][2]["hero_id"] == "archer_queen"
    assert payload["assignments"][2]["is_substitute"] is True
    assert payload["assignments"][2]["level"] == 49
    assert "Helden-Aufstellung" in format_hero_lineup_de(
        plan_hero_lineup("dragons", 12, available={"barbarian_king": False})
    )
