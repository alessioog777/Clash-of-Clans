"""Tests for cocplan.advisor and python -m cocplan advise CLI."""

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
from cocplan.advisor import advise
from cocplan.cli import format_advice_de, main


def _maxed_th12_profile(*, include_deco: bool = False) -> AccountProfile:
    gd = load_game_data()
    th12 = gd.town_hall_limits[12]
    deco = {"helper_hut", "guardian_shrine", "bobs_hut"}
    buildings: dict[str, tuple[int, ...]] = {}
    for bid, lim in th12.buildings.items():
        if bid in ("town_hall", "wall") or lim.max_count == 0:
            continue
        if bid in deco and not include_deco:
            continue
        buildings[bid] = (lim.max_level,) * lim.max_count
    traps = {
        tid: (lim.max_level,) * lim.max_count
        for tid, lim in th12.traps.items()
        if lim.max_count > 0
    }
    heroes = {
        hid: HeroState(lim.max_level, "ready")
        for hid, lim in th12.heroes.items()
        if lim.max_count > 0
    }
    walls = {th12.buildings["wall"].max_level: th12.buildings["wall"].max_count}
    return AccountProfile(
        town_hall_level=12,
        buildings=buildings,
        traps=traps,
        walls=walls,
        heroes=heroes,
        troops={"dragon": 7, "balloon": 8, "goblin": 8},
        spells={"lightning_spell": 9, "rage_spell": 6},
        siege_machines={"wall_wrecker": 3},
        storages={
            "gold": StorageState(14_000_000, 14_000_000),
            "elixir": StorageState(14_000_000, 14_000_000),
            "dark_elixir": StorageState(240_000, 240_000),
        },
        builders=BuildersState(free=5, total=5),
    )


def test_th12_example_farm_and_war_advice():
    profile = load_account_profile("example_th12.json")

    farm = advise(profile, mode="farm")
    war = advise(profile, mode="war")

    # 4 free builders -> up to 4 upgrades recommended
    assert len(farm.upgrades) == 4
    assert len(war.upgrades) == 4
    # Core offense (Army Camp 9 -> 10) must rank first
    assert farm.upgrades[0].entity_id == "army_camp"
    assert farm.upgrades[0].display_name == "Army Camp"
    assert farm.upgrades[0].from_level == 9
    assert farm.upgrades[0].to_level == 10
    # Archer Queen is already upgrading -> NO other hero may be selected
    assert all(u.entity_kind != "hero" for u in farm.upgrades)
    assert all(u.entity_kind != "hero" for u in war.upgrades)
    # Army, layout, and attack plan are all populated
    assert farm.army.mode == "farm"
    assert war.army.mode == "war"
    assert farm.layout is not None and farm.layout.town_hall_level == 12
    assert war.layout is not None and war.layout.mode == "war"
    assert farm.attack_plan is not None and len(farm.attack_plan.steps) > 0
    assert war.attack_plan is not None and len(war.attack_plan.steps) > 0


def test_full_storages_recommends_walls_to_prevent_overflow():
    profile = load_account_profile("example_th12.json")
    result = advise(profile, mode="farm")

    rp = result.resource_plan
    assert set(rp.full_storages) == {"gold", "elixir", "dark_elixir"}
    gold_rec = next(r for r in rp.overflow_recommendations if r.resource == "gold")
    assert gold_rec.fill_percent == 100.0
    assert gold_rec.wall_from_level == 9
    assert gold_rec.wall_to_level == 10
    assert gold_rec.wall_pieces_possible == 2  # 2 walls at level 9
    assert "Wall" in gold_rec.action


def test_no_free_builder_returns_zero_upgrades_with_note_and_resource_plan():
    base = load_account_profile("example_th12.json")
    busy = replace(base, builders=BuildersState(free=0, total=5))

    result = advise(busy, mode="farm")
    assert result.upgrades == ()
    assert any("Kein freier Bauarbeiter" in n for n in result.notes)
    assert result.resource_plan.next_expensive_upgrade is not None
    assert any(
        "kein freier Bauarbeiter" in r.action for r in result.resource_plan.overflow_recommendations
    )


def test_only_one_hero_upgrading_at_a_time():
    base = load_account_profile("example_th12.json")
    # Case 1: Archer Queen already upgrading -> 0 heroes recommended
    res_busy = advise(base, mode="farm")
    assert sum(1 for u in res_busy.upgrades if u.entity_kind == "hero") == 0

    # Case 2: All heroes ready, all core offense maxed -> at most 1 hero recommended
    maxed_offense = replace(
        base,
        buildings={**base.buildings, "army_camp": (10, 10, 10, 10)},
        heroes={
            "archer_queen": HeroState(49, "ready"),
            "barbarian_king": HeroState(41, "ready"),
            "grand_warden": HeroState(34, "ready"),
            "minion_prince": HeroState(37, "ready"),
        },
        builders=BuildersState(free=5, total=5),
    )
    res_ready = advise(maxed_offense, mode="farm")
    hero_picks = [u for u in res_ready.upgrades if u.entity_kind == "hero"]
    assert len(hero_picks) == 1
    assert hero_picks[0].entity_id == "grand_warden"


def test_walls_chosen_only_when_no_regular_upgrade_is_affordable():
    base = load_account_profile("example_th12.json")
    # 250k gold/elixir is enough for Wall 9->10 (200k), not enough for any TH12 building/trap
    low_loot = replace(
        base,
        storages={
            "gold": StorageState(250_000, 14_000_000),
            "elixir": StorageState(250_000, 14_000_000),
            "dark_elixir": StorageState(5_000, 240_000),
        },
    )
    result = advise(low_loot, mode="farm", farm_rate_per_hour=800_000)
    assert len(result.upgrades) == 1
    assert result.upgrades[0].entity_id == "wall"
    assert result.upgrades[0].from_level == 9
    assert result.upgrades[0].to_level == 10
    assert result.upgrades[0].cost == 200_000

    # Verify exact farming ETA for the next expensive upgrade (Army Camp 9->10 = 4,500,000 Elixir)
    nxt = result.resource_plan.next_expensive_upgrade
    assert nxt is not None
    assert nxt.entity_id == "army_camp"
    assert nxt.cost == 4_500_000
    expected_missing = 4_500_000 - nxt.available_after_plan
    assert nxt.missing_amount == expected_missing
    assert nxt.hours_to_afford == round(expected_missing / 800_000, 2)


def test_all_max_except_deco_proposes_town_hall_upgrade():
    maxed = _maxed_th12_profile(include_deco=False)
    result = advise(maxed, mode="farm")

    assert len(result.upgrades) == 1
    assert result.upgrades[0].entity_id == "town_hall"
    assert result.upgrades[0].display_name == "Town Hall"
    assert result.upgrades[0].from_level == 12
    assert result.upgrades[0].to_level == 13
    assert result.upgrades[0].priority_tier == "town_hall"


def test_advise_is_completely_deterministic():
    profile = load_account_profile("example_th12.json")
    a = advise(profile, mode="farm")
    b = advise(profile, mode="farm")
    assert a == b
    assert json.dumps(a.to_dict(), sort_keys=True) == json.dumps(b.to_dict(), sort_keys=True)


def test_cli_text_and_json_output(capsys):
    rc = main(["advise", "example_th12.json", "--mode", "farm"])
    assert rc == 0
    text_out = capsys.readouterr().out
    assert "Town Hall 12" in text_out
    assert "Army Camp" in text_out
    assert "Nächste Upgrades" in text_out
    assert "Empfohlene Armee" in text_out
    assert "Ressourcen-Plan" in text_out

    rc_json = main(["advise", "example_th12.json", "--mode", "war", "--json"])
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "war"
    assert payload["town_hall_level"] == 12
    assert len(payload["upgrades"]) == 4
    assert payload["army"]["mode"] == "war"
    assert payload["attack_plan"] is not None

    # Invalid mode rejected
    profile = load_account_profile("example_th12.json")
    with pytest.raises(ValueError, match="mode"):
        advise(profile, mode="invalid")  # type: ignore[arg-type]
    # Direct formatter smoke check
    assert "Town Hall 12" in format_advice_de(profile, advise(profile, mode="war"))
