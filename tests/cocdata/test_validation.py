"""Tests for validation rules in cocdata."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from cocdata import (
    BuildingLevel,
    BuildingLimit,
    BuildingType,
    DataValidationError,
    DefenseStats,
    TownHallLimits,
    TroopLevel,
    TroopType,
    load_buildings,
    validate_building,
    validate_town_hall_limits,
    validate_troop,
)


def _sample_cannon() -> BuildingType:
    return BuildingType(
        id="cannon",
        name="Cannon",
        category="defense",
        footprint=(3, 3),
        defense=DefenseStats(
            range_tiles=9.0,
            min_range_tiles=0.0,
            target_type="ground",
            splash_damage=False,
            splash_radius_tiles=None,
            attack_speed_seconds=0.8,
        ),
        levels=(
            BuildingLevel(
                level=1,
                cost=250,
                resource="gold",
                build_time_seconds=5,
                hitpoints=300,
                town_hall_required=1,
                dps=7.0,
            ),
            BuildingLevel(
                level=2,
                cost=1_000,
                resource="gold",
                build_time_seconds=30,
                hitpoints=360,
                town_hall_required=1,
                dps=10.0,
            ),
        ),
        source="https://clashofclans.fandom.com/wiki/Cannon/Home_Village",
        fetched_at="2026-12-15",
    )


def _sample_barbarian() -> TroopType:
    return TroopType(
        id="barbarian",
        name="Barbarian",
        housing_space=1,
        movement_speed=18,
        favorite_target="any",
        damage_multiplier_vs_favorite=1.0,
        range_tiles=0.4,
        target_type="ground",
        splash_damage=False,
        attack_speed_seconds=1.0,
        barracks_required=1,
        levels=(
            TroopLevel(
                level=1,
                hitpoints=45,
                dps=9.0,
                research_cost=0,
                research_resource="elixir",
                research_time_seconds=0,
                laboratory_required=0,
            ),
            TroopLevel(
                level=2,
                hitpoints=54,
                dps=12.0,
                research_cost=10_000,
                research_resource="elixir",
                research_time_seconds=1_800,
                laboratory_required=1,
            ),
        ),
        source="https://clashofclans.fandom.com/wiki/Barbarian/Home_Village",
        fetched_at="2026-12-15",
    )


def test_building_rejects_negative_values() -> None:
    cannon = _sample_cannon()

    neg_cost = replace(cannon, levels=(replace(cannon.levels[0], cost=-1), cannon.levels[1]))
    with pytest.raises(DataValidationError, match="cost cannot be negative"):
        validate_building(neg_cost)

    neg_time = replace(
        cannon,
        levels=(replace(cannon.levels[0], build_time_seconds=-5), cannon.levels[1]),
    )
    with pytest.raises(DataValidationError, match="build_time_seconds cannot be negative"):
        validate_building(neg_time)

    zero_hp = replace(cannon, levels=(replace(cannon.levels[0], hitpoints=0), cannon.levels[1]))
    with pytest.raises(DataValidationError, match="hitpoints must be positive"):
        validate_building(zero_hp)


def test_building_rejects_non_contiguous_levels() -> None:
    cannon = _sample_cannon()

    gap = replace(cannon, levels=(cannon.levels[0], replace(cannon.levels[1], level=3)))
    with pytest.raises(DataValidationError, match="contiguous starting at 1"):
        validate_building(gap)

    wrong_start = replace(cannon, levels=(replace(cannon.levels[0], level=2),))
    with pytest.raises(DataValidationError, match="contiguous starting at 1"):
        validate_building(wrong_start)


def test_building_rejects_non_increasing_costs() -> None:
    cannon = _sample_cannon()

    equal_cost = replace(cannon, levels=(cannon.levels[0], replace(cannon.levels[1], cost=250)))
    with pytest.raises(DataValidationError, match="must increase over previous level"):
        validate_building(equal_cost)

    lower_cost = replace(cannon, levels=(cannon.levels[0], replace(cannon.levels[1], cost=100)))
    with pytest.raises(DataValidationError, match="must increase over previous level"):
        validate_building(lower_cost)


def test_building_rejects_invalid_defense_and_metadata() -> None:
    cannon = _sample_cannon()

    no_defense = replace(cannon, defense=None)
    with pytest.raises(DataValidationError, match="must define defense stats"):
        validate_building(no_defense)

    bad_splash = replace(
        cannon,
        defense=replace(cannon.defense, splash_damage=True, splash_radius_tiles=None),  # type: ignore[arg-type]
    )
    with pytest.raises(DataValidationError, match="splash_radius_tiles"):
        validate_building(bad_splash)

    bad_source = replace(cannon, source="wiki/Cannon")
    with pytest.raises(DataValidationError, match="HTTP\\(S\\) URL"):
        validate_building(bad_source)

    bad_date = replace(cannon, fetched_at="15.12.2026")
    with pytest.raises(DataValidationError, match="ISO date"):
        validate_building(bad_date)


def test_troop_validation_rules() -> None:
    barb = _sample_barbarian()
    validate_troop(barb)

    neg_research = replace(
        barb,
        levels=(replace(barb.levels[0], research_cost=-10), barb.levels[1]),
    )
    with pytest.raises(DataValidationError, match="research_cost cannot be negative"):
        validate_troop(neg_research)

    gap = replace(barb, levels=(barb.levels[0], replace(barb.levels[1], level=3)))
    with pytest.raises(DataValidationError, match="contiguous starting at 1"):
        validate_troop(gap)

    flat_cost = replace(
        barb,
        levels=(barb.levels[0], replace(barb.levels[1], research_cost=0)),
    )
    with pytest.raises(DataValidationError, match="must increase over previous level"):
        validate_troop(flat_cost)

    bad_speed = replace(barb, movement_speed=0)
    with pytest.raises(DataValidationError, match="movement_speed must be positive"):
        validate_troop(bad_speed)


def test_town_hall_limits_cross_validation() -> None:
    cannon = _sample_cannon()
    buildings = {"cannon": cannon}

    valid = {
        1: TownHallLimits(
            town_hall_level=1,
            buildings={"cannon": BuildingLimit(max_count=1, max_level=2)},
            source="https://clashofclans.fandom.com/wiki/Town_Hall",
            fetched_at="2026-12-15",
        )
    }
    validate_town_hall_limits(valid, buildings=buildings)

    # Gap in Town Hall levels (starts at TH2 instead of TH1).
    with pytest.raises(DataValidationError, match="contiguous starting at 1"):
        validate_town_hall_limits(
            {2: replace(valid[1], town_hall_level=2)},
            buildings=buildings,
        )

    # Mismatched count=0 with max_level>0.
    bad_pair = {
        1: replace(valid[1], buildings={"cannon": BuildingLimit(max_count=0, max_level=1)})
    }
    with pytest.raises(DataValidationError, match="either both be 0 or both be > 0"):
        validate_town_hall_limits(bad_pair, buildings=buildings)

    # Unknown building ID.
    unknown = {
        1: replace(valid[1], buildings={"x_bow": BuildingLimit(max_count=1, max_level=1)})
    }
    with pytest.raises(DataValidationError, match="unknown building"):
        validate_town_hall_limits(unknown, buildings=buildings)

    # max_level exceeds defined levels.
    too_high = {
        1: replace(valid[1], buildings={"cannon": BuildingLimit(max_count=1, max_level=9)})
    }
    with pytest.raises(DataValidationError, match="exceeds defined levels"):
        validate_town_hall_limits(too_high, buildings=buildings)


def test_loader_rejects_corrupt_json_file(tmp_path: Path) -> None:
    buildings_dir = tmp_path / "buildings"
    buildings_dir.mkdir()
    (buildings_dir / "broken.json").write_text(json.dumps({"id": "broken"}), encoding="utf-8")

    with pytest.raises(DataValidationError, match="missing required key"):
        load_buildings(tmp_path)
