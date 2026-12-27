"""Tests for cocplan.meta (TH10-15 meta armies, capacities, TOML/JSON export, profile check)."""

import json
import re
import tomllib
from pathlib import Path

import pytest

from cocdata import load_game_data
from cocplan.account import load_account_profile
from cocplan.cli import main
from cocplan.meta import (
    META_SCHEMA_VERSION,
    SUPPORTED_META_THS,
    compare_meta_research,
    format_meta_toml,
    get_meta_army,
    load_meta_catalog,
    normalize_recipe_id,
    th_capacities,
)

MENU_TH12_PATH = Path(__file__).resolve().parent / "data" / "menu_th12_en.json"
RECIPE_ID_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")


def test_recipe_id_normalization_and_verified_flags():
    assert normalize_recipe_id("TH12 - Fire in the Sky 3") == "th12_fire_in_the_sky_3"
    assert normalize_recipe_id("TH10 - Zap Dragons") == "th10_zap_dragons"

    catalog = load_meta_catalog()
    assert tuple(sorted(catalog)) == SUPPORTED_META_THS
    for th, army in catalog.items():
        assert len(army.cookbook) >= 1
        for rec in army.cookbook:
            assert RECIPE_ID_RE.match(rec.id), f"TH{th} invalid recipe id {rec.id!r}"
            assert rec.id == normalize_recipe_id(rec.title)

    th12 = catalog[12]
    assert th12.cookbook[0].id == "th12_fire_in_the_sky_3"
    assert th12.cookbook[0].title == "TH12 - Fire in the Sky 3"
    assert th12.cookbook[0].verified is True
    # Unconfirmed recipes remain explicitly marked verified=False
    assert all(not r.verified for r in th12.cookbook[1:])


def test_housing_and_spell_capacities_match_cocdata_exactly_for_th10_to_15():
    gd = load_game_data()
    catalog = load_meta_catalog(game_data=gd)

    for th in SUPPORTED_META_THS:
        army = catalog[th]
        expected_troops, expected_spells = th_capacities(th, gd)
        used_troops = sum(gd.troops[u].housing_space * cnt for u, cnt in army.troops.items())
        used_spells = sum(gd.spells[u].housing_space * cnt for u, cnt in army.spells.items())
        assert used_troops == expected_troops == army.troop_space == army.troop_space_max
        assert used_spells == expected_spells == army.spell_space == army.spell_space_max

    # Exact TH12 units specified in the bot setup
    th12 = catalog[12]
    assert th12.troops == {"balloon": 8, "dragon": 11, "baby_dragon": 2}
    assert th12.spells == {"lightning_spell": 6, "rage_spell": 1, "earthquake_spell": 3}
    assert th12.siege == ("battle_blimp", "wall_wrecker")
    assert th12.battle_heroes == ("barbarian_king", "minion_prince", "grand_warden")


def test_all_research_and_equipment_names_exist_in_cocdata():
    gd = load_game_data()
    catalog = load_meta_catalog(game_data=gd)

    known_lab = set(gd.troops) | set(gd.spells) | set(gd.siege_machines)
    for th, army in catalog.items():
        assert len(army.research) >= 5
        assert len(set(army.research)) == len(army.research)
        for uid in army.research:
            assert uid in known_lab, f"TH{th}: unknown research unit {uid!r}"
        for hid in army.hero_upgrade_order:
            assert hid in gd.heroes
            assert hid in army.hero_equipment
            for eqid in army.hero_equipment[hid]:
                assert eqid in gd.hero_equipment
                assert gd.hero_equipment[eqid].hero_id == hid


def test_cli_meta_toml_is_valid_toml_and_matches_bot_config(capsys):
    rc = main(["meta", "--th", "12", "--toml"])
    assert rc == 0
    toml_text = capsys.readouterr().out
    parsed = tomllib.loads(toml_text)
    assert parsed["recipes"]["th12"][0] == "th12_fire_in_the_sky_3"
    assert parsed["research"]["priority"][:3] == ["dragon", "balloon", "lightning_spell"]

    # All-TH TOML export is also valid TOML
    all_toml = format_meta_toml(load_meta_catalog())
    parsed_all = tomllib.loads(all_toml)
    for th in SUPPORTED_META_THS:
        assert f"th{th}" in parsed_all["recipes"]


def test_cli_meta_json_schema_and_profile_research_comparison(capsys):
    rc_json = main(["meta", "--json"])
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == META_SCHEMA_VERSION == "cocplan.meta/1"
    assert set(payload["town_halls"].keys()) == {"10", "11", "12", "13", "14", "15"}

    # Profile comparison with example_th12.json (has lab levels)
    prof = load_account_profile("example_th12.json")
    pending, has_lab = compare_meta_research(get_meta_army(12), prof)
    assert has_lab is True
    pending_ids = [p.unit_id for p in pending]
    # dragon(7), balloon(8), lightning_spell(9), rage_spell(6), earthquake_spell(5), baby_dragon(6)
    # are already TH12 max in example_th12.json; battle_blimp(2<3), wall_wrecker(2<3),
    # freeze_spell(6<7), overgrowth_spell(0<2) remain in exact research order!
    assert pending_ids == ["battle_blimp", "wall_wrecker", "freeze_spell", "overgrowth_spell"]

    # CLI with menu_th12_en.json (builder scan without lab levels) + with --base-profile
    rc_scan = main(["meta", "--th", "12", "--profile", str(MENU_TH12_PATH)])
    assert rc_scan == 0
    out_scan = capsys.readouterr().out
    assert "Meta-Armee Rathaus 12" in out_scan
    assert "Offene Forschung laut Profil" in out_scan
    assert "keine Labor-Level" in out_scan

    rc_merged = main(
        [
            "meta",
            "--th",
            "12",
            "--profile",
            str(MENU_TH12_PATH),
            "--base-profile",
            "example_th12.json",
        ]
    )
    assert rc_merged == 0
    out_merged = capsys.readouterr().out
    assert "battle_blimp: L2 -> L3" in out_merged
    assert "overgrowth_spell: L0 -> L2" in out_merged

    with pytest.raises(ValueError, match="town_hall"):
        get_meta_army(9)
