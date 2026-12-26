"""Tests for Home Village army data: troops, super troops, sieges, spells, pets, equipment, meta."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from cocdata import (
    DataValidationError,
    load_army_meta,
    load_game_data,
    load_hero_equipment,
    load_pets,
    load_siege_machines,
    load_spells,
    load_troops,
    validate_army_meta,
    validate_hero_equipment,
    validate_pet,
    validate_siege_machine,
    validate_spell,
    validate_super_troop_links,
    validate_troop,
)


def test_full_home_village_army_catalog_loaded_and_counted() -> None:
    gd = load_game_data()

    elixir_troops = [t for t in gd.troops.values() if t.troop_kind == "elixir"]
    dark_troops = [t for t in gd.troops.values() if t.troop_kind == "dark_elixir"]
    super_troops = [t for t in gd.troops.values() if t.is_super]

    assert len(elixir_troops) >= 19
    assert len(dark_troops) >= 13
    assert len(super_troops) >= 17
    assert len(gd.siege_machines) >= 9
    assert len([s for s in gd.spells.values() if s.spell_kind == "elixir"]) >= 11
    assert len([s for s in gd.spells.values() if s.spell_kind == "dark_elixir"]) >= 8
    assert len(gd.pets) >= 12
    assert len(gd.hero_equipment) >= 44
    assert gd.army_meta is not None


def test_every_army_entity_has_metadata_and_unique_name_de() -> None:
    gd = load_game_data()
    seen_de: set[str] = set()

    for entity in (
        *gd.troops.values(),
        *gd.siege_machines.values(),
        *gd.spells.values(),
        *gd.pets.values(),
        *gd.hero_equipment.values(),
    ):
        assert entity.source.startswith("https://clashofclans.fandom.com/wiki/")
        assert date.fromisoformat(entity.fetched_at) >= date(2026, 12, 18)
        assert entity.name_de.strip() != ""
        key = entity.name_de.casefold()
        assert key not in seen_de, f"Duplicate German army name: {entity.name_de!r}"
        seen_de.add(key)


def test_wiki_spot_checks_for_troops_super_sieges_spells_pets_equipment() -> None:
    gd = load_game_data()

    # Elixir & Dark Elixir troops
    dragon = gd.troops["dragon"]
    assert dragon.name_de == "Drache"
    assert dragon.name_de_verified is True
    assert dragon.housing_space == 20
    assert dragon.barracks_required == 9
    assert dragon.get_level(1).hitpoints == 1_900
    assert dragon.get_level(1).dps == 140.0
    assert dragon.get_level(2).research_cost == 1_000_000
    assert dragon.get_level(2).laboratory_required == 5

    root_rider = gd.troops["root_rider"]
    assert root_rider.troop_kind == "elixir"
    assert root_rider.housing_space == 20
    assert root_rider.unlock_town_hall == 15

    furnace = gd.troops["furnace"]
    assert furnace.troop_kind == "dark_elixir"
    assert furnace.housing_space == 18
    assert furnace.movement_speed == 0

    # Super troop linking & non-1-based get_level
    sneaky = gd.troops["sneaky_goblin"]
    assert sneaky.is_super is True
    assert sneaky.base_troop == "goblin"
    assert sneaky.min_base_level == 7
    assert sneaky.boost_cost == 25_000
    assert sneaky.boost_resource == "dark_elixir"
    assert sneaky.name_de == "Schleichkobold"
    assert sneaky.get_level(7).hitpoints == 270
    assert sneaky.get_level(7).dps == 155.0
    with pytest.raises(KeyError):
        sneaky.get_level(1)

    # Siege Machine
    blimp = gd.siege_machines["battle_blimp"]
    assert blimp.name_de == "Kampfzeppelin"
    assert blimp.workshop_required == 2
    assert blimp.unlock_town_hall == 12
    assert blimp.get_level(1).laboratory_required == 0

    # Spells (Elixir & Dark)
    rage = gd.spells["rage_spell"]
    assert rage.spell_kind == "elixir"
    assert rage.housing_space == 2
    assert rage.get_level(2).research_cost == 400_000
    assert rage.get_level(2).laboratory_required == 3
    assert rage.get_level(7).research_cost == 24_000_000
    assert rage.get_level(7).laboratory_required == 16

    overgrowth = gd.spells["overgrowth_spell"]
    assert overgrowth.spell_kind == "dark_elixir"
    assert overgrowth.housing_space == 2

    # Hero Pets
    unicorn = gd.pets["unicorn"]
    assert unicorn.name_de == "Einhorn"
    assert unicorn.pet_house_required == 4
    assert unicorn.get_level(1).hitpoints == 1_400
    assert unicorn.get_level(1).healing_per_second == 50.0
    assert unicorn.get_level(2).upgrade_cost == 50_000
    assert unicorn.get_level(2).upgrade_resource == "dark_elixir"

    # Hero Equipment (Common, Epic, Legendary)
    fireball = gd.hero_equipment["fireball"]
    assert fireball.hero_id == "grand_warden"
    assert fireball.rarity == "epic"
    assert fireball.ability_type == "active"
    assert len(fireball.levels) == 27
    assert fireball.get_level(2).shiny_ore == 120
    assert fireball.get_level(3).glowy_ore == 20
    assert fireball.get_level(3).blacksmith_required == 1

    eternal_tome = gd.hero_equipment["eternal_tome"]
    assert eternal_tome.hero_id == "grand_warden"
    assert eternal_tome.rarity == "common"
    assert len(eternal_tome.levels) == 18
    assert all(lvl.starry_ore == 0 for lvl in eternal_tome.levels)

    blizzard_axe = gd.hero_equipment["blizzard_axe"]
    assert blizzard_axe.hero_id == "barbarian_king"
    assert blizzard_axe.rarity == "legendary"
    assert len(blizzard_axe.levels) == 33
    assert blizzard_axe.get_level(33).starry_ore == 140
    assert blizzard_axe.get_level(33).blacksmith_required == 11


def test_army_meta_has_3_to_5_farming_and_war_armies_per_th12_to_th17() -> None:
    gd = load_game_data()
    assert gd.army_meta is not None
    assert "community" in gd.army_meta.disclaimer.lower()

    camp_caps = {12: 280, 13: 300, 14: 300, 15: 320, 16: 320, 17: 340}
    for th in range(12, 18):
        farming = [
            a for a in gd.army_meta.armies if a.town_hall_level == th and a.purpose == "farming"
        ]
        war = [a for a in gd.army_meta.armies if a.town_hall_level == th and a.purpose == "war"]
        assert 3 <= len(farming) <= 5, f"TH{th} farming count {len(farming)}"
        assert 3 <= len(war) <= 5, f"TH{th} war count {len(war)}"
        for army in (*farming, *war):
            assert army.is_community_recommendation is True
            assert army.source.startswith("https://")
            assert date.fromisoformat(army.fetched_at) >= date(2026, 12, 18)
            troop_space = sum(
                gd.troops[tid].housing_space * cnt for tid, cnt in army.troops.items()
            )
            spell_space = sum(
                gd.spells[sid].housing_space * cnt for sid, cnt in army.spells.items()
            )
            assert troop_space <= camp_caps[th], f"{army.id} exceeds TH{th} camp cap"
            assert spell_space <= 11, f"{army.id} exceeds spell cap"


def test_army_validation_rejects_invalid_mutations() -> None:
    troops = load_troops()
    sieges = load_siege_machines()
    spells = load_spells()
    pets = load_pets()
    equips = load_hero_equipment()
    meta = load_army_meta()

    # Broken super troop link.
    bad_super = replace(troops["sneaky_goblin"], base_troop="nonexistent")
    with pytest.raises(DataValidationError, match="not found in troops"):
        validate_super_troop_links({**troops, "sneaky_goblin": bad_super})

    # Super troop missing boost_cost.
    no_boost = replace(troops["sneaky_goblin"], boost_cost=None)
    with pytest.raises(DataValidationError, match="boost_cost"):
        validate_troop(no_boost)

    # Siege level gap.
    blimp = sieges["battle_blimp"]
    bad_siege = replace(blimp, levels=(blimp.levels[0], replace(blimp.levels[1], level=3)))
    with pytest.raises(DataValidationError, match="contiguous starting at 1"):
        validate_siege_machine(bad_siege)

    # Spell invalid resource.
    rage = spells["rage_spell"]
    bad_spell = replace(
        rage, levels=(replace(rage.levels[0], research_resource="gems"), *rage.levels[1:])
    )
    with pytest.raises(DataValidationError, match="invalid research_resource"):
        validate_spell(bad_spell)

    # Pet decreasing cost.
    uni = pets["unicorn"]
    bad_pet = replace(
        uni,
        levels=(uni.levels[0], uni.levels[1], replace(uni.levels[2], upgrade_cost=1)),
    )
    with pytest.raises(DataValidationError, match="must increase"):
        validate_pet(bad_pet)

    # Common equipment cannot cost starry ore.
    tome = equips["eternal_tome"]
    bad_eq = replace(
        tome,
        levels=(tome.levels[0], replace(tome.levels[1], starry_ore=10), *tome.levels[2:]),
    )
    with pytest.raises(DataValidationError, match="starry_ore == 0"):
        validate_hero_equipment(bad_eq)

    # Community recommendation flag required on army_meta.
    bad_meta = replace(
        meta,
        armies=(replace(meta.armies[0], is_community_recommendation=False), *meta.armies[1:]),
    )
    with pytest.raises(DataValidationError, match="is_community_recommendation"):
        validate_army_meta(bad_meta)


def test_army_loaders_reject_missing_directories(tmp_path: Path) -> None:
    with pytest.raises(DataValidationError, match="Siege machines directory not found"):
        load_siege_machines(tmp_path)
    with pytest.raises(DataValidationError, match="Spells directory not found"):
        load_spells(tmp_path)
    with pytest.raises(DataValidationError, match="Pets directory not found"):
        load_pets(tmp_path)
    with pytest.raises(DataValidationError, match="Hero equipment directory not found"):
        load_hero_equipment(tmp_path)
    with pytest.raises(DataValidationError, match="Army meta file not found"):
        load_army_meta(tmp_path)
