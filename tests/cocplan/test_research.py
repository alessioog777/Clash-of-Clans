"""Tests for cocplan.research (Laboratory, Blacksmith equipment, Pet House, and CLI sections)."""

import json
from dataclasses import replace

import pytest

from cocdata import load_game_data
from cocplan.account import (
    AccountProfile,
    BuildersState,
    HeroState,
    StorageState,
    load_account_profile,
)
from cocplan.cli import main
from cocplan.research import next_equipment, next_pet, next_research


def _th14_profile_with_pets(*, maxed: bool = False) -> AccountProfile:
    gd = load_game_data()
    th14 = gd.town_hall_limits[14]
    max_lab = th14.buildings["laboratory"].max_level
    max_bs = th14.buildings["blacksmith"].max_level
    max_ph = th14.buildings["pet_house"].max_level

    if maxed:
        troops = {
            "dragon": max(
                lv.level for lv in gd.troops["dragon"].levels if lv.laboratory_required <= max_lab
            ),
            "balloon": max(
                lv.level for lv in gd.troops["balloon"].levels if lv.laboratory_required <= max_lab
            ),
        }
        spells = {
            "rage_spell": max(
                lv.level
                for lv in gd.spells["rage_spell"].levels
                if lv.laboratory_required <= max_lab
            ),
        }
        siege = {
            "battle_blimp": max(
                lv.level
                for lv in gd.siege_machines["battle_blimp"].levels
                if lv.laboratory_required <= max_lab
            ),
        }
        equipment = {
            "eternal_tome": max(
                lv.level
                for lv in gd.hero_equipment["eternal_tome"].levels
                if lv.blacksmith_required <= max_bs
            ),
        }
        pets = {
            pid: max(lv.level for lv in pdef.levels if lv.pet_house_required <= max_ph)
            for pid, pdef in gd.pets.items()
            if pdef.pet_house_required <= max_ph
        }
    else:
        troops = {"dragon": 7, "balloon": 8, "goblin": 7, "minion": 6, "bowler": 3}
        spells = {"rage_spell": 5, "freeze_spell": 5, "lightning_spell": 8, "poison_spell": 4}
        siege = {"battle_blimp": 2, "wall_wrecker": 2}
        equipment = {
            "eternal_tome": 12,
            "rage_gem": 11,
            "giant_arrow": 12,
            "barbarian_puppet": 10,
        }
        pets = {"unicorn": 5, "electro_owl": 3, "mighty_yak": 2, "lassi": 1}

    return AccountProfile(
        town_hall_level=14,
        buildings={
            "army_camp": (11, 11, 11, 11),
            "laboratory": (max_lab,),
            "blacksmith": (max_bs,),
            "pet_house": (max_ph,),
            "spell_factory": (7,),
            "dark_spell_factory": (6,),
            "workshop": (5,),
        },
        traps={},
        walls={},
        heroes={
            "barbarian_king": HeroState(75, "ready"),
            "archer_queen": HeroState(75, "ready"),
            "grand_warden": HeroState(50, "ready"),
            "royal_champion": HeroState(25, "ready"),
        },
        troops=troops,
        spells=spells,
        siege_machines=siege,
        equipment=equipment,
        pets=pets,
        storages={
            "gold": StorageState(10_000_000, 18_000_000),
            "elixir": StorageState(10_000_000, 18_000_000),
            "dark_elixir": StorageState(200_000, 300_000),
        },
        builders=BuildersState(free=4, total=5),
    )


def test_next_research_prioritizes_chosen_meta_army_and_is_deterministic():
    base = load_account_profile("example_th12.json")
    # Lower baby_dragon & balloon (farm meta) and dragon & lightning (war meta) below TH12 max
    prof = replace(
        base,
        troops={**base.troops, "baby_dragon": 5, "balloon": 7, "dragon": 6, "minion": 5},
        spells={**base.spells, "lightning_spell": 8, "freeze_spell": 5, "poison_spell": 4},
        siege_machines={"wall_wrecker": 2, "battle_blimp": 2},
    )

    farm_a = next_research(prof, mode="farm")
    farm_b = next_research(prof, mode="farm")
    assert farm_a == farm_b
    assert len(farm_a) > 0
    # Meta army troops come before non-meta troops/spells
    first_non_meta = next(i for i, s in enumerate(farm_a) if not s.in_meta_army)
    assert all(s.in_meta_army for s in farm_a[:first_non_meta])
    assert farm_a[0].kind == "troop"
    assert farm_a[0].cost > 0
    assert farm_a[0].research_time_seconds > 0

    war_steps = next_research(prof, mode="war")
    assert war_steps[0].in_meta_army is True
    assert war_steps[0].kind == "troop"


def test_lab_already_busy_returns_empty_list():
    prof = _th14_profile_with_pets(maxed=False)
    assert len(next_research(prof, mode="farm")) > 0
    assert next_research(prof, mode="farm", lab_busy=True) == []
    assert next_research(prof, mode="war", active_research="dragon") == []


def test_next_equipment_uses_cocdata_ores_and_meta_order():
    prof = load_account_profile("example_th12.json")
    eq_a = next_equipment(prof, mode="farm")
    eq_b = next_equipment(prof, mode="farm")
    assert eq_a == eq_b
    assert len(eq_a) > 0

    # Meta equipment ranks first and carries exact Ore values from cocdata
    top = eq_a[0]
    assert top.in_meta_army is True
    assert top.shiny_ore is not None and top.shiny_ore > 0
    assert top.glowy_ore is not None
    assert top.starry_ore is not None
    assert top.ore_note is None


def test_next_pet_respects_pet_house_meta_busy_and_th12_locked():
    # TH12 has no Pet House -> empty
    th12 = load_account_profile("example_th12.json")
    assert next_pet(th12) == []

    # TH14 with Pet House L4: Unicorn beats Electro Owl, Mighty Yak, L.A.S.S.I
    th14 = _th14_profile_with_pets(maxed=False)
    pets_a = next_pet(th14)
    pets_b = next_pet(th14)
    assert pets_a == pets_b
    assert [p.entity_id for p in pets_a] == ["unicorn", "electro_owl", "mighty_yak", "lassi"]
    assert pets_a[0].from_level == 5 and pets_a[0].to_level == 6
    assert pets_a[0].cost > 0 and pets_a[0].upgrade_time_seconds > 0

    # Busy Pet House returns empty
    assert next_pet(th14, pet_house_busy=True) == []
    assert next_pet(th14, active_pet="unicorn") == []


def test_all_max_returns_empty_for_lab_blacksmith_and_pets():
    maxed = _th14_profile_with_pets(maxed=True)
    assert next_research(maxed, mode="farm") == []
    assert next_research(maxed, mode="war") == []
    assert next_equipment(maxed, mode="farm") == []
    assert next_pet(maxed) == []


def test_cli_advise_shows_labor_schmiede_haustiere_in_text_and_json(capsys):
    rc = main(["advise", "example_th12.json", "--mode", "farm"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "--- Labor ---" in out
    assert "--- Schmiede ---" in out
    assert "--- Haustiere ---" in out

    rc_json = main(["advise", "example_th12.json", "--mode", "farm", "--json", "--lab-busy"])
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["research"] == []
    assert len(payload["equipment"]) > 0
    assert payload["pets"] == []

    with pytest.raises(ValueError, match="mode"):
        next_research(load_account_profile("example_th12.json"), mode="invalid")  # type: ignore[arg-type]
