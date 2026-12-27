"""Tests for Builder Base (Nachtwelt) game data, loaders, validation, and BH1..10 limits."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from cocdata import (
    DEFAULT_BUILDER_BASE_DATA_DIR,
    BuildingLimit,
    DataValidationError,
    load_builder_base_data,
    load_builder_buildings,
    load_builder_hall_limits,
    load_builder_heroes,
    load_builder_traps,
    load_builder_troops,
    load_game_data,
    validate_builder_building,
    validate_builder_hall_limits,
    validate_builder_hero,
    validate_builder_trap,
    validate_builder_troop,
    validate_unique_builder_german_names,
)

CORE_BB_BUILDINGS = {
    "builder_hall",
    "ottos_outpost",
    "bob_control",
    "gold_mine",
    "elixir_collector",
    "gold_storage",
    "elixir_storage",
    "gem_mine",
    "clock_tower",
    "builder_barracks",
    "army_camp",
    "reinforcement_camp",
    "star_laboratory",
    "healing_hut",
    "battle_machine_altar",
    "battle_copter_altar",
    "cannon",
    "double_cannon",
    "archer_tower",
    "hidden_tesla",
    "firecrackers",
    "crusher",
    "guard_post",
    "air_bombs",
    "multi_mortar",
    "roaster",
    "giant_cannon",
    "mega_tesla",
    "lava_launcher",
    "x_bow",
    "wall",
}


def test_builder_base_catalog_loads_and_matches_individual_loaders() -> None:
    bb = load_builder_base_data()

    assert CORE_BB_BUILDINGS.issubset(set(bb.buildings))
    assert len(bb.traps) >= 4
    assert len(bb.troops) >= 12
    assert set(bb.heroes) >= {"battle_machine", "battle_copter"}

    max_bh = len(bb.buildings["builder_hall"].levels)
    assert max_bh >= 10
    assert sorted(bb.builder_hall_limits) == list(range(1, max_bh + 1))

    assert set(load_builder_buildings()) == set(bb.buildings)
    assert set(load_builder_traps()) == set(bb.traps)
    assert set(load_builder_troops()) == set(bb.troops)
    assert set(load_builder_heroes()) == set(bb.heroes)
    assert set(load_builder_hall_limits()) == set(bb.builder_hall_limits)

    # Separate namespace: Home Village loader stays untouched.
    hv = load_game_data()
    assert "builder_hall" not in hv.buildings


def test_every_builder_base_entity_has_metadata_and_unique_name_de() -> None:
    bb = load_builder_base_data()
    seen_de: set[str] = set()

    for entity in (
        *bb.buildings.values(),
        *bb.traps.values(),
        *bb.troops.values(),
        *bb.heroes.values(),
    ):
        assert entity.source.startswith("https://clashofclans.fandom.com/wiki/")
        assert date.fromisoformat(entity.fetched_at) >= date(2026, 12, 18)
        assert entity.name_de.strip() != ""
        key = entity.name_de.casefold()
        assert key not in seen_de, f"Duplicate Builder Base German name: {entity.name_de!r}"
        seen_de.add(key)

    for limits in bb.builder_hall_limits.values():
        assert limits.source.startswith("https://clashofclans.fandom.com/wiki/")
        assert date.fromisoformat(limits.fetched_at) >= date(2026, 12, 18)


def test_builder_hall_limits_cover_every_entity_and_match_bh_required() -> None:
    bb = load_builder_base_data()
    all_buildings = set(bb.buildings)
    all_traps = set(bb.traps)
    all_heroes = set(bb.heroes)

    for bh, limits in bb.builder_hall_limits.items():
        assert limits.builder_hall_level == bh
        assert set(limits.buildings) == all_buildings
        assert set(limits.traps) == all_traps
        assert set(limits.heroes) == all_heroes

        for bid, lim in limits.buildings.items():
            bdef = bb.buildings[bid]
            if bid == "builder_hall":
                assert lim.max_count == 1
                assert lim.max_level == bh
                continue
            unlocked = [lvl.level for lvl in bdef.levels if lvl.builder_hall_required <= bh]
            if lim.max_count == 0:
                assert lim.max_level == 0
                assert unlocked == []
            else:
                assert lim.max_level == max(unlocked)


def test_builder_base_wiki_spot_checks() -> None:
    bb = load_builder_base_data()

    # Buildings
    bh = bb.buildings["builder_hall"]
    assert bh.name_de == "Meisterhütte"
    assert bh.name_de_verified is True
    assert bh.footprint == (4, 4)
    assert bh.get_level(1).hitpoints == 650
    assert bh.get_level(1).storage_capacity == 50_000
    assert bh.get_level(10).cost == 4_800_000
    assert bh.get_level(10).hitpoints == 2_750
    assert bh.get_level(10).storage_capacity == 1_500_000

    otto = bb.buildings["ottos_outpost"]
    assert otto.get_level(1).builder_hall_required == 6
    assert otto.get_level(10).cost == 6_000_000

    gem_mine = bb.buildings["gem_mine"]
    assert gem_mine.name_de == "Juwelenmine"
    assert gem_mine.get_level(1).cost == 120_000
    assert gem_mine.get_level(1).resource == "builder_elixir"
    assert gem_mine.get_level(10).cost == 5_500_000

    clock = bb.buildings["clock_tower"]
    assert clock.name_de == "Uhrenturm"
    assert clock.get_level(1).builder_hall_required == 4
    assert clock.get_level(10).cost == 3_700_000

    star_lab = bb.buildings["star_laboratory"]
    assert star_lab.name_de == "Sternenlabor"
    assert star_lab.get_level(10).cost == 5_000_000
    assert star_lab.get_level(10).resource == "builder_elixir"

    xbow = bb.buildings["x_bow"]
    assert xbow.get_level(1).builder_hall_required == 10
    assert xbow.get_level(5).cost == 6_000_000
    assert xbow.get_level(5).dps == 116.0

    # Traps
    push = bb.traps["push_trap"]
    assert push.name_de == "Stoßfalle"
    assert push.get_level(1).spring_capacity == 8
    assert push.get_level(10).spring_capacity == 26

    mega_mine = bb.traps["mega_mine"]
    assert mega_mine.name_de == "Megamine"
    assert mega_mine.get_level(1).damage == 250
    assert mega_mine.get_level(10).damage == 550

    # Troops
    barb = bb.troops["raged_barbarian"]
    assert barb.name_de == "Tobender Barbar"
    assert barb.get_level(1).hitpoints == 500
    assert barb.get_level(1).dps == 45.0
    assert barb.get_level(20).research_cost == 5_200_000
    assert barb.get_level(20).star_laboratory_required == 10

    beta = bb.troops["beta_minion"]
    assert beta.unlock_level == 3
    assert beta.get_level(20).research_cost == 5_400_000
    assert beta.get_level(20).star_laboratory_required == 10

    efw = bb.troops["electrofire_wizard"]
    assert efw.unlock_level == 17
    assert efw.get_level(17).dps == 220.0
    assert efw.get_level(20).research_cost == 5_800_000
    assert efw.get_level(20).star_laboratory_required == 10
    with pytest.raises(KeyError):
        efw.get_level(1)

    # Heroes
    bm = bb.heroes["battle_machine"]
    assert bm.name_de == "Kampfmaschine"
    assert bm.unlock_level == 1
    assert bm.get_level(1).cost == 900_000
    assert bm.get_level(1).hitpoints == 3_000
    assert bm.get_level(35).cost == 4_500_000
    assert bm.get_level(35).dps == 290.0

    bc = bb.heroes["battle_copter"]
    assert bc.name_de == "Kampfschrauber"
    assert bc.unlock_level == 15
    assert bc.get_level(15).cost == 2_500_000
    assert bc.get_level(15).builder_hall_required == 8
    assert bc.get_level(35).dps == 193.0
    with pytest.raises(KeyError):
        bc.get_level(1)


def test_builder_base_schema_accepts_higher_builder_hall_without_code_changes(
    tmp_path: Path,
) -> None:
    for folder in ("buildings", "traps", "troops", "heroes", "builder_hall_limits"):
        (tmp_path / folder).mkdir()
        for src in (DEFAULT_BUILDER_BASE_DATA_DIR / folder).glob("*.json"):
            (tmp_path / folder / src.name).write_text(src.read_text("utf-8"), encoding="utf-8")

    bh_path = tmp_path / "buildings" / "builder_hall.json"
    bh_raw = json.loads(bh_path.read_text("utf-8"))
    cur_max = len(bh_raw["levels"])
    next_bh = cur_max + 1
    last = bh_raw["levels"][-1]
    bh_raw["levels"].append(
        {
            "level": next_bh,
            "cost": last["cost"] + 1_000_000,
            "resource": "builder_gold",
            "build_time_seconds": last["build_time_seconds"] + 86_400,
            "hitpoints": last["hitpoints"] + 250,
            "builder_hall_required": cur_max,
            "storage_capacity": last["storage_capacity"] + 250_000,
        }
    )
    bh_path.write_text(json.dumps(bh_raw), encoding="utf-8")

    last_lim = json.loads(
        (tmp_path / "builder_hall_limits" / f"bh{cur_max:02d}.json").read_text("utf-8")
    )
    last_lim["builder_hall_level"] = next_bh
    last_lim["buildings"]["builder_hall"] = {"max_count": 1, "max_level": next_bh}
    (tmp_path / "builder_hall_limits" / f"bh{next_bh:02d}.json").write_text(
        json.dumps(last_lim), encoding="utf-8"
    )

    extended = load_builder_base_data(tmp_path)
    assert sorted(extended.builder_hall_limits) == list(range(1, next_bh + 1))
    assert (
        extended.buildings["builder_hall"].get_level(next_bh).hitpoints == last["hitpoints"] + 250
    )


def test_builder_base_validation_rules_and_missing_dirs(tmp_path: Path) -> None:
    bb = load_builder_base_data()

    # Invalid resource (Home Village 'gold' rejected in Builder Base).
    cannon = bb.buildings["cannon"]
    bad_res = replace(
        cannon,
        levels=(replace(cannon.levels[0], resource="gold"), *cannon.levels[1:]),  # type: ignore[arg-type]
    )
    with pytest.raises(DataValidationError, match="invalid resource"):
        validate_builder_building(bad_res)

    # Non-contiguous trap levels.
    push = bb.traps["push_trap"]
    bad_trap = replace(push, levels=(push.levels[0], replace(push.levels[1], level=3)))
    with pytest.raises(DataValidationError, match="contiguous starting at 1"):
        validate_builder_trap(bad_trap)

    # Decreasing troop research cost.
    barb = bb.troops["raged_barbarian"]
    bad_troop = replace(
        barb,
        levels=(barb.levels[0], barb.levels[1], replace(barb.levels[2], research_cost=1)),
    )
    with pytest.raises(DataValidationError, match="must increase"):
        validate_builder_troop(bad_troop)

    # Hero invalid level start.
    bc = bb.heroes["battle_copter"]
    bad_hero = replace(bc, levels=(replace(bc.levels[0], level=14), *bc.levels[1:]))
    with pytest.raises(DataValidationError, match="contiguous starting at 15"):
        validate_builder_hero(bad_hero)

    # BH limits mismatch (max_level requires higher BH).
    bh1 = bb.builder_hall_limits[1]
    bad_lim = {
        1: replace(
            bh1, buildings={**bh1.buildings, "x_bow": BuildingLimit(max_count=1, max_level=1)}
        )
    }
    with pytest.raises(DataValidationError, match="requires BH10"):
        validate_builder_hall_limits(bad_lim, buildings=bb.buildings)

    # Duplicate German names across Builder Base entities.
    dup_trap = replace(push, name_de=cannon.name_de)
    with pytest.raises(DataValidationError, match="duplicate Builder Base name_de"):
        validate_unique_builder_german_names(bb.buildings, traps={"push_trap": dup_trap})

    # Missing directories raise cleanly.
    with pytest.raises(DataValidationError, match="Builder Base buildings directory not found"):
        load_builder_buildings(tmp_path)
    with pytest.raises(DataValidationError, match="Builder Base traps directory not found"):
        load_builder_traps(tmp_path)
    with pytest.raises(DataValidationError, match="Builder Base troops directory not found"):
        load_builder_troops(tmp_path)
    with pytest.raises(DataValidationError, match="Builder Base heroes directory not found"):
        load_builder_heroes(tmp_path)
    with pytest.raises(DataValidationError, match="Builder Hall limits directory not found"):
        load_builder_hall_limits(tmp_path)
