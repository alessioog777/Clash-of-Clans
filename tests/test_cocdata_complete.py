"""Tests for complete Home Village cocdata (TH1..TH19), traps, heroes, and German names."""

from dataclasses import replace

import pytest

from cocdata import (
    BuildingLevel,
    BuildingLimit,
    DataValidationError,
    HeroLevel,
    HeroType,
    TownHallLimits,
    TownHallWeapon,
    TrapLevel,
    TrapType,
    load_buildings,
    load_game_data,
    load_heroes,
    load_town_hall_limits,
    load_traps,
    validate_building,
    validate_hero,
    validate_town_hall_limits,
    validate_trap,
    validate_unique_german_names,
)


def test_complete_catalog_loads_and_covers_all_entity_types() -> None:
    gd = load_game_data()

    assert len(gd.buildings) == 47
    assert len(gd.traps) == 8
    assert len(gd.heroes) == 6
    assert len(gd.troops) >= 49
    assert len(gd.siege_machines) >= 9
    assert len(gd.spells) >= 19
    assert len(gd.pets) >= 12
    assert len(gd.hero_equipment) >= 44
    assert gd.army_meta is not None
    assert len(gd.town_hall_limits) >= 19

    # Backward-compatible individual loaders agree with aggregate loader.
    assert set(load_buildings()) == set(gd.buildings)
    assert set(load_traps()) == set(gd.traps)
    assert set(load_heroes()) == set(gd.heroes)
    assert set(load_town_hall_limits()) == set(gd.town_hall_limits)


def test_normal_non_event_prices_spot_checks() -> None:
    """Explicit normal (non-50%-event) prices verified against the Fandom wiki."""
    gd = load_game_data()

    # Prompt check: live client 50% event showed 650,000; normal wiki price is 1,300,000 Gold.
    at15 = gd.buildings["archer_tower"].get_level(15)
    assert at15.cost == 1_300_000
    assert at15.resource == "gold"
    assert at15.town_hall_required == 11

    # Prompt check: live client 50% event showed 850,000; normal wiki price is 1,700,000 Elixir.
    sb1 = gd.buildings["squad_barracks"].get_level(1)
    assert sb1.cost == 1_700_000
    assert sb1.resource == "elixir"
    assert sb1.town_hall_required == 8
    assert sb1.hitpoints == 500
    assert gd.buildings["squad_barracks"].get_level(12).cost == 32_000_000
    assert gd.buildings["squad_barracks"].get_level(12).town_hall_required == 19

    # Crafting Station ("Fertigungsstation") is free at TH11.
    cs1 = gd.buildings["crafting_station"].get_level(1)
    assert cs1.cost == 0
    assert cs1.hitpoints == 1_000
    assert cs1.town_hall_required == 11


def test_town_hall_high_levels_and_weapons_spot_checks() -> None:
    gd = load_game_data()
    th = gd.buildings["town_hall"]

    assert th.get_level(13).cost == 9_000_000
    assert th.get_level(13).hitpoints == 8_200
    assert th.get_level(16).cost == 15_000_000
    assert th.get_level(16).storage_capacity == 4_000_000
    assert th.get_level(16).dark_elixir_capacity == 40_000
    assert th.get_level(17).cost == 16_000_000
    assert th.get_level(17).hitpoints == 10_400
    assert th.get_level(18).cost == 20_000_000
    assert th.get_level(18).storage_capacity == 5_000_000
    assert th.get_level(18).dark_elixir_capacity == 50_000
    assert th.get_level(19).cost == 27_000_000
    assert th.get_level(19).hitpoints == 11_200

    weapons_by_th = {w.town_hall_level: w for w in th.weapons}
    assert set(weapons_by_th) == {12, 13, 14, 15, 16, 17}
    assert weapons_by_th[12].id == "giga_tesla"
    assert weapons_by_th[12].dps == 140.0
    assert weapons_by_th[12].death_damage == 500
    assert weapons_by_th[13].dps == 220.0
    assert weapons_by_th[16].dps == 300.0
    assert weapons_by_th[16].death_damage == 1_100
    assert weapons_by_th[17].id == "inferno_artillery"
    assert weapons_by_th[17].dps == 60.0
    assert weapons_by_th[17].range_tiles == 12.0


def test_new_buildings_and_hero_hall_spot_checks() -> None:
    gd = load_game_data()

    # Hero Hall
    hh = gd.buildings["hero_hall"]
    assert hh.footprint == (4, 4)
    assert hh.get_level(1).cost == 30_000
    assert hh.get_level(1).resource == "elixir"
    assert hh.get_level(1).town_hall_required == 4
    assert hh.get_level(1).unlocked_hero == "barbarian_king"
    assert hh.get_level(1).hero_slots == 1
    assert hh.get_level(1).hero_level_caps == {"barbarian_king": 10}
    assert hh.get_level(9).unlocked_hero == "dragon_duke"
    assert hh.get_level(13).cost == 30_500_000
    assert hh.get_level(13).town_hall_required == 19
    assert hh.get_level(13).hero_level_caps == {
        "barbarian_king": 115,
        "archer_queen": 115,
        "minion_prince": 100,
        "grand_warden": 90,
        "royal_champion": 60,
        "dragon_duke": 30,
    }

    # Builder's Hut (gem_priced flag + TH14..19 gold upgrades)
    bh = gd.buildings["builder_hut"]
    assert bh.gem_priced is True
    assert bh.get_level(1).cost == 0
    assert bh.get_level(2).cost == 3_000_000
    assert bh.get_level(2).town_hall_required == 14
    assert bh.get_level(9).cost == 26_000_000
    assert bh.get_level(9).town_hall_required == 19

    # Key newer defenses & army buildings
    assert gd.buildings["air_sweeper"].get_level(1).cost == 200_000
    assert gd.buildings["air_sweeper"].get_level(7).town_hall_required == 11
    assert gd.buildings["scattershot"].get_level(1).cost == 8_000_000
    assert gd.buildings["spell_tower"].get_level(1).cost == 9_000_000
    assert gd.buildings["spell_tower"].get_level(4).cost == 17_000_000
    assert gd.buildings["monolith"].get_level(1).resource == "dark_elixir"
    assert gd.buildings["monolith"].get_level(1).cost == 200_000
    assert gd.buildings["multi_archer_tower"].get_level(1).cost == 12_000_000
    assert gd.buildings["ricochet_cannon"].get_level(5).cost == 28_000_000
    assert gd.buildings["multi_gear_tower"].get_level(1).cost == 17_000_000
    assert gd.buildings["firespitter"].get_level(1).cost == 15_500_000
    assert gd.buildings["revenge_tower"].get_level(1).resource == "dark_elixir"
    assert gd.buildings["revenge_tower"].get_level(1).cost == 335_000
    assert gd.buildings["super_wizard_tower"].get_level(1).cost == 24_000_000
    assert gd.buildings["spiky_tower"].get_level(1).resource == "dark_elixir"
    assert gd.buildings["spiky_tower"].get_level(1).cost == 500_000
    assert gd.buildings["firecracker_tower"].get_level(2).cost == 32_000_000
    assert gd.buildings["blacksmith"].get_level(1).cost == 600_000
    assert gd.buildings["blacksmith"].get_level(11).cost == 31_000_000
    assert gd.buildings["pet_house"].get_level(1).cost == 3_000_000
    assert gd.buildings["pet_house"].get_level(12).cost == 23_000_000
    assert gd.buildings["helper_hut"].get_level(1).cost == 1_000_000
    assert gd.buildings["bobs_hut"].get_level(1).cost == 0
    assert gd.buildings["guardian_shrine"].get_level(1).cost == 0
    assert gd.buildings["guardian_shrine"].get_level(1).town_hall_required == 19


def test_traps_spot_checks() -> None:
    traps = load_traps()
    assert set(traps) == {
        "bomb",
        "spring_trap",
        "giant_bomb",
        "air_bomb",
        "seeking_air_mine",
        "skeleton_trap",
        "tornado_trap",
        "giga_bomb",
    }
    assert traps["bomb"].get_level(1).cost == 400
    assert traps["bomb"].get_level(14).cost == 9_000_000
    assert traps["spring_trap"].get_level(1).spring_capacity == 10
    assert traps["spring_trap"].get_level(14).cost == 17_000_000
    assert traps["giant_bomb"].get_level(1).damage == 175
    assert traps["giant_bomb"].get_level(12).cost == 9_000_000
    assert traps["air_bomb"].get_level(14).cost == 17_500_000
    assert traps["seeking_air_mine"].get_level(8).cost == 11_500_000
    assert traps["skeleton_trap"].get_level(6).spawned_units == 6
    assert traps["tornado_trap"].get_level(3).duration_seconds == 7.0
    assert traps["giga_bomb"].get_level(1).town_hall_required == 17
    assert traps["giga_bomb"].get_level(4).damage == 1_400


def test_heroes_spot_checks() -> None:
    heroes = load_heroes()
    assert set(heroes) == {
        "barbarian_king",
        "archer_queen",
        "minion_prince",
        "grand_warden",
        "royal_champion",
        "dragon_duke",
    }

    bk = heroes["barbarian_king"]
    assert bk.resource == "dark_elixir"
    assert bk.get_level(1).town_hall_required == 4
    assert bk.get_level(1).hero_hall_required == 1
    assert bk.get_level(2).cost == 5_000
    assert bk.get_level(115).cost == 520_000
    assert bk.get_level(115).town_hall_required == 19

    aq = heroes["archer_queen"]
    assert aq.get_level(1).town_hall_required == 8
    assert aq.get_level(115).hitpoints == 3_696

    mp = heroes["minion_prince"]
    assert mp.get_level(1).town_hall_required == 9
    assert mp.get_level(100).dps == 780.0

    gw = heroes["grand_warden"]
    assert gw.resource == "elixir"
    assert gw.get_level(1).town_hall_required == 11
    assert gw.get_level(90).cost == 32_000_000

    rc = heroes["royal_champion"]
    assert rc.get_level(1).town_hall_required == 13
    assert rc.get_level(60).cost == 520_000

    dd = heroes["dragon_duke"]
    assert dd.get_level(1).town_hall_required == 15
    assert dd.get_level(1).hero_hall_required == 9
    assert dd.get_level(30).cost == 520_000
    assert dd.get_level(30).hitpoints == 11_275


def test_german_names_complete_unique_and_live_verified() -> None:
    gd = load_game_data()

    # Exact spellings confirmed on the live German client (2026-12-17).
    live_confirmed_buildings = {
        "town_hall": "Rathaus",
        "archer_tower": "Bogenschützenturm",
        "cannon": "Kanone",
        "wall": "Mauer",
        "squad_barracks": "Squad-Kaserne",
        "crafting_station": "Fertigungsstation",
        "hero_hall": "Heldenhalle",
    }
    for bid, expected_de in live_confirmed_buildings.items():
        b = gd.buildings[bid]
        assert b.name_de == expected_de
        assert b.name_de_verified is True
        assert b.name_de_source is not None

    live_confirmed_heroes = {
        "barbarian_king": "Barbarenkönig",
        "archer_queen": "Bogenschützen-Königin",
        "minion_prince": "Lakaienprinz",
        "grand_warden": "Großer Wächter",
    }
    for hid, expected_de in live_confirmed_heroes.items():
        h = gd.heroes[hid]
        assert h.name_de == expected_de
        assert h.name_de_verified is True
        assert h.name_de_source is not None

    # Every building, trap, hero, and weapon has a non-empty German name.
    all_names: list[str] = []
    for entity in (*gd.buildings.values(), *gd.traps.values(), *gd.heroes.values()):
        assert entity.name_de.strip() != ""
        if entity.name_de_verified:
            assert entity.name_de_source
        all_names.append(entity.name_de.casefold())
    assert len(all_names) == len(set(all_names))

    for weapon in gd.buildings["town_hall"].weapons:
        assert weapon.name_de.strip() != ""

    # Explicitly unverified German names must be flagged rather than silently marked verified.
    assert gd.buildings["bobs_hut"].name_de_verified is False
    assert gd.buildings["guardian_shrine"].name_de_verified is False


def test_high_th_limits_and_merged_buildings() -> None:
    gd = load_game_data()

    th16 = gd.town_hall_limits[16]
    assert th16.buildings["cannon"].max_count == 3
    assert th16.buildings["ricochet_cannon"].max_count == 2
    assert th16.buildings["archer_tower"].max_count == 4
    assert th16.buildings["multi_archer_tower"].max_count == 2

    th17 = gd.town_hall_limits[17]
    assert th17.buildings["cannon"].max_count == 0
    assert th17.buildings["eagle_artillery"].max_count == 0
    assert th17.buildings["firespitter"].max_count == 2
    assert th17.traps["giga_bomb"].max_count == 1
    assert th17.traps["giga_bomb"].max_level == 3

    th19 = gd.town_hall_limits[19]
    assert th19.buildings["wall"].max_count == 350
    assert th19.buildings["wall"].max_level == 20
    assert th19.buildings["archer_tower"].max_count == 0
    assert th19.buildings["scattershot"].max_count == 0
    assert th19.buildings["spiky_tower"].max_count == 2
    assert th19.buildings["firecracker_tower"].max_count == 2
    assert th19.buildings["guardian_shrine"].max_count == 1
    assert th19.heroes["barbarian_king"].max_level == 115
    assert th19.heroes["dragon_duke"].max_level == 30


def test_validation_rules_for_traps_heroes_gems_weapons_and_german_names() -> None:
    gd = load_game_data()

    # Gems rejected unless gem_priced=True.
    cannon = gd.buildings["cannon"]
    gem_cannon = replace(cannon, levels=(replace(cannon.levels[0], resource="gems"),))
    with pytest.raises(DataValidationError, match="invalid resource 'gems'"):
        validate_building(gem_cannon)
    validate_building(replace(gem_cannon, gem_priced=True))

    # Non-free building cannot have cost == 0.
    free_cannon = replace(cannon, levels=(replace(cannon.levels[0], cost=0),))
    with pytest.raises(DataValidationError, match="cost must be positive"):
        validate_building(free_cannon)

    # Non-town_hall building cannot carry weapons.
    weapon = gd.buildings["town_hall"].weapons[0]
    with pytest.raises(DataValidationError, match="only town_hall may define weapons"):
        validate_building(replace(cannon, weapons=(weapon,)))

    # Duplicate TH weapon rejected.
    th = gd.buildings["town_hall"]
    with pytest.raises(DataValidationError, match="duplicate weapon for TH12"):
        validate_building(replace(th, weapons=(weapon, replace(weapon, id="dup_w"))))

    # Invalid negative death damage on weapon rejected.
    bad_w = TownHallWeapon(
        town_hall_level=12,
        id="bad",
        name="Bad",
        name_de="Bad",
        name_de_verified=False,
        dps=100.0,
        range_tiles=10.0,
        target_type="ground_and_air",
        targets=4,
        death_damage=-1,
        source="https://clashofclans.fandom.com/wiki/Town_Hall",
        fetched_at="2026-12-17",
    )
    with pytest.raises(DataValidationError, match="death_damage cannot be negative"):
        validate_building(replace(th, weapons=(bad_w,)))

    # Trap validation: non-consecutive levels, zero cost, decreasing TH required.
    bomb = gd.traps["bomb"]
    with pytest.raises(DataValidationError, match="contiguous starting at 1"):
        validate_trap(replace(bomb, levels=(replace(bomb.levels[0], level=2),)))
    with pytest.raises(DataValidationError, match="cost must be positive"):
        validate_trap(replace(bomb, levels=(replace(bomb.levels[0], cost=0),)))
    bad_trap_th = TrapType(
        id="t",
        name="T",
        name_de="T",
        name_de_verified=True,
        footprint=(1, 1),
        target_type="ground",
        trigger_radius_tiles=1.0,
        levels=(
            TrapLevel(1, 100, "gold", 0, 5, damage=10),
            TrapLevel(2, 200, "gold", 60, 4, damage=20),
        ),
        source="https://clashofclans.fandom.com/wiki/Bomb",
        fetched_at="2026-12-17",
    )
    with pytest.raises(DataValidationError, match="town_hall_required"):
        validate_trap(bad_trap_th)

    # Hero validation: non-consecutive levels, zero L2 cost, decreasing cost/HH/TH.
    king = gd.heroes["barbarian_king"]
    with pytest.raises(DataValidationError, match="contiguous starting at 1"):
        validate_hero(replace(king, levels=(replace(king.levels[0], level=2),)))
    with pytest.raises(DataValidationError, match="cost must be positive for level > 1"):
        validate_hero(replace(king, levels=(king.levels[0], replace(king.levels[1], cost=0))))
    bad_hero = HeroType(
        id="h",
        name="H",
        name_de="H",
        name_de_verified=True,
        resource="dark_elixir",
        target_type="ground",
        range_tiles=1.0,
        movement_speed=16,
        attack_speed_seconds=1.2,
        levels=(
            HeroLevel(1, 0, "dark_elixir", 0, 1000, 100.0, 2, 8),
            HeroLevel(2, 5000, "dark_elixir", 60, 1100, 105.0, 1, 8),
        ),
        source="https://clashofclans.fandom.com/wiki/Heroes",
        fetched_at="2026-12-17",
    )
    with pytest.raises(DataValidationError, match="hero_hall_required"):
        validate_hero(bad_hero)

    # Duplicate German display name across building & hero rejected.
    dup_heroes = dict(gd.heroes)
    dup_heroes["barbarian_king"] = replace(king, name_de="Kanone")
    with pytest.raises(DataValidationError, match="duplicate name_de"):
        validate_unique_german_names(gd.buildings, traps=gd.traps, heroes=dup_heroes)

    # TH limits cross-check rejects unknown trap / hero and TH-above-limit max_level.
    bad_lim = TownHallLimits(
        town_hall_level=1,
        buildings={"town_hall": BuildingLimit(1, 1)},
        traps={"no_such_trap": BuildingLimit(1, 1)},
        heroes={},
        source="https://clashofclans.fandom.com/wiki/Town_Hall",
        fetched_at="2026-12-17",
    )
    with pytest.raises(DataValidationError, match="unknown trap 'no_such_trap'"):
        validate_town_hall_limits({1: bad_lim}, buildings=gd.buildings, traps=gd.traps)

    bad_hero_lim = TownHallLimits(
        town_hall_level=1,
        buildings={"town_hall": BuildingLimit(1, 1)},
        traps={},
        heroes={"barbarian_king": BuildingLimit(1, 1)},
        source="https://clashofclans.fandom.com/wiki/Town_Hall",
        fetched_at="2026-12-17",
    )
    with pytest.raises(DataValidationError, match="requires TH4"):
        validate_town_hall_limits({1: bad_hero_lim}, buildings=gd.buildings, heroes=gd.heroes)

    # Hero Hall cap pointing to unknown hero rejected.
    hh = gd.buildings["hero_hall"]
    bad_hh = replace(
        hh,
        levels=(
            BuildingLevel(
                level=1,
                cost=30_000,
                resource="elixir",
                build_time_seconds=3600,
                hitpoints=800,
                town_hall_required=4,
                hero_level_caps={"ghost_hero": 10},
            ),
        ),
    )
    bad_buildings = dict(gd.buildings)
    bad_buildings["hero_hall"] = bad_hh
    with pytest.raises(DataValidationError, match="unknown hero 'ghost_hero'"):
        validate_town_hall_limits(
            {1: gd.town_hall_limits[1]},
            buildings=bad_buildings,
            heroes=gd.heroes,
        )
