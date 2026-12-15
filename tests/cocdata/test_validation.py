"""Tests for validation rules in cocdata."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from cocdata import (
    DEFAULT_DATA_DIR,
    BuildingLevel,
    BuildingLimit,
    BuildingType,
    DataValidationError,
    DefenseStats,
    TownHallLimits,
    TroopLevel,
    TroopType,
    load_buildings,
    load_town_hall_limits,
    load_troops,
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


def test_building_rejects_equal_or_decreasing_costs() -> None:
    cannon = _sample_cannon()

    equal_cost = replace(cannon, levels=(cannon.levels[0], replace(cannon.levels[1], cost=250)))
    with pytest.raises(DataValidationError, match="must increase over previous level"):
        validate_building(equal_cost)

    lower_cost = replace(cannon, levels=(cannon.levels[0], replace(cannon.levels[1], cost=100)))
    with pytest.raises(DataValidationError, match="must increase over previous level"):
        validate_building(lower_cost)


def test_equal_cost_is_allowed_only_for_the_listed_clan_castle_level() -> None:
    castle = load_buildings(DEFAULT_DATA_DIR)["clan_castle"]
    assert castle.get_level(7).cost == castle.get_level(8).cost
    validate_building(castle)

    levels = list(castle.levels)
    levels[6] = replace(levels[6], cost=levels[5].cost)
    with pytest.raises(DataValidationError, match="clan_castle L7: cost"):
        validate_building(replace(castle, levels=tuple(levels)))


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
    bad_pair = {1: replace(valid[1], buildings={"cannon": BuildingLimit(max_count=0, max_level=1)})}
    with pytest.raises(DataValidationError, match="either both be 0 or both be > 0"):
        validate_town_hall_limits(bad_pair, buildings=buildings)

    # Unknown building ID.
    unknown = {1: replace(valid[1], buildings={"x_bow": BuildingLimit(max_count=1, max_level=1)})}
    with pytest.raises(DataValidationError, match="unknown building"):
        validate_town_hall_limits(unknown, buildings=buildings)

    # max_level exceeds defined levels.
    too_high = {1: replace(valid[1], buildings={"cannon": BuildingLimit(max_count=1, max_level=9)})}
    with pytest.raises(DataValidationError, match="exceeds defined levels"):
        validate_town_hall_limits(too_high, buildings=buildings)


def test_loader_rejects_corrupt_json_file(tmp_path: Path) -> None:
    buildings_dir = tmp_path / "buildings"
    buildings_dir.mkdir()
    (buildings_dir / "broken.json").write_text(json.dumps({"id": "broken"}), encoding="utf-8")

    with pytest.raises(DataValidationError, match=r"broken\.json.*missing required key"):
        load_buildings(tmp_path)


def test_loader_rejects_invalid_json_syntax_with_filename(tmp_path: Path) -> None:
    buildings_dir = tmp_path / "buildings"
    buildings_dir.mkdir()
    (buildings_dir / "bad_syntax.json").write_text("{not valid json", encoding="utf-8")

    with pytest.raises(DataValidationError, match=r"bad_syntax\.json: invalid JSON"):
        load_buildings(tmp_path)


def test_loader_rejects_unknown_keys_with_filename(tmp_path: Path) -> None:
    buildings_dir = tmp_path / "buildings"
    buildings_dir.mkdir()
    cannon = json.loads((DEFAULT_DATA_DIR / "buildings/cannon.json").read_text(encoding="utf-8"))
    cannon["unexpected_field"] = 123
    (buildings_dir / "cannon.json").write_text(json.dumps(cannon), encoding="utf-8")

    with pytest.raises(
        DataValidationError, match=r"cannon\.json: unknown key\(s\): unexpected_field"
    ):
        load_buildings(tmp_path)

    # Also reject unknown keys inside nested level objects and Town Hall limits.
    cannon.pop("unexpected_field")
    cannon["levels"][0]["typo_hp"] = 300
    (buildings_dir / "cannon.json").write_text(json.dumps(cannon), encoding="utf-8")
    with pytest.raises(DataValidationError, match=r"cannon\.json\.levels\[0\]: unknown key"):
        load_buildings(tmp_path)

    limits_dir = tmp_path / "town_hall_limits"
    limits_dir.mkdir()
    th1 = json.loads((DEFAULT_DATA_DIR / "town_hall_limits/th01.json").read_text(encoding="utf-8"))
    th1["extra"] = True
    (limits_dir / "th01.json").write_text(json.dumps(th1), encoding="utf-8")
    with pytest.raises(DataValidationError, match=r"th01\.json: unknown key\(s\): extra"):
        load_town_hall_limits(tmp_path)


def test_loader_rejects_wrong_types_without_coercion(tmp_path: Path) -> None:
    buildings_dir = tmp_path / "buildings"
    buildings_dir.mkdir()
    cannon = json.loads((DEFAULT_DATA_DIR / "buildings/cannon.json").read_text(encoding="utf-8"))
    cannon["levels"][0]["cost"] = "250"
    (buildings_dir / "cannon.json").write_text(json.dumps(cannon), encoding="utf-8")

    with pytest.raises(
        DataValidationError, match=r"cannon\.json\.levels\[0\]: 'cost' must be an integer, got str"
    ):
        load_buildings(tmp_path)

    # Booleans must not be accepted as integers.
    cannon["levels"][0]["cost"] = True
    (buildings_dir / "cannon.json").write_text(json.dumps(cannon), encoding="utf-8")
    with pytest.raises(
        DataValidationError,
        match=r"cannon\.json\.levels\[0\]: 'cost' must be an integer, got bool",
    ):
        load_buildings(tmp_path)

    # String instead of number in troop definitions.
    troops_dir = tmp_path / "troops"
    troops_dir.mkdir()
    barb = json.loads((DEFAULT_DATA_DIR / "troops/barbarian.json").read_text(encoding="utf-8"))
    barb["range_tiles"] = "0.4"
    (troops_dir / "barbarian.json").write_text(json.dumps(barb), encoding="utf-8")
    with pytest.raises(
        DataValidationError, match=r"barbarian\.json: 'range_tiles' must be a number, got str"
    ):
        load_troops(tmp_path)


def test_town_hall_requires_previous_level() -> None:
    th = BuildingType(
        id="town_hall",
        name="Town Hall",
        category="town_hall",
        footprint=(4, 4),
        levels=(
            BuildingLevel(
                level=1,
                cost=0,
                resource="gold",
                build_time_seconds=0,
                hitpoints=400,
                town_hall_required=0,
            ),
            BuildingLevel(
                level=2,
                cost=1_000,
                resource="gold",
                build_time_seconds=10,
                hitpoints=800,
                town_hall_required=2,
            ),
        ),
        source="https://clashofclans.fandom.com/wiki/Town_Hall",
        fetched_at="2026-12-15",
    )
    with pytest.raises(DataValidationError, match="town_hall_required must be 1, got 2"):
        validate_building(th)


def test_loader_rejects_nan_and_infinity_with_filename(tmp_path: Path) -> None:
    buildings_dir = tmp_path / "buildings"
    buildings_dir.mkdir()
    cannon_text = (DEFAULT_DATA_DIR / "buildings/cannon.json").read_text(encoding="utf-8")

    (buildings_dir / "cannon.json").write_text(
        cannon_text.replace('"range_tiles": 9.0', '"range_tiles": NaN'),
        encoding="utf-8",
    )
    with pytest.raises(DataValidationError, match=r"cannon\.json: invalid JSON constant 'NaN'"):
        load_buildings(tmp_path)

    (buildings_dir / "cannon.json").write_text(
        cannon_text.replace('"range_tiles": 9.0', '"range_tiles": Infinity'),
        encoding="utf-8",
    )
    with pytest.raises(
        DataValidationError, match=r"cannon\.json: invalid JSON constant 'Infinity'"
    ):
        load_buildings(tmp_path)


def test_loader_rejects_non_utf8_file_with_filename(tmp_path: Path) -> None:
    buildings_dir = tmp_path / "buildings"
    buildings_dir.mkdir()
    (buildings_dir / "latin1.json").write_bytes(b'{"name": "M\xf6rser"}')

    with pytest.raises(DataValidationError, match=r"latin1\.json: file is not valid UTF-8"):
        load_buildings(tmp_path)


def test_loader_rejects_duplicate_json_keys_with_filename(tmp_path: Path) -> None:
    buildings_dir = tmp_path / "buildings"
    buildings_dir.mkdir()
    (buildings_dir / "dup.json").write_text('{"id": "cannon", "id": "mortar"}', encoding="utf-8")

    with pytest.raises(DataValidationError, match=r"dup\.json: duplicate JSON key 'id'"):
        load_buildings(tmp_path)


def test_town_hall_limits_validation_error_includes_filename(tmp_path: Path) -> None:
    limits_dir = tmp_path / "town_hall_limits"
    limits_dir.mkdir()
    for name in ("th01.json", "th02.json", "th03.json"):
        payload = json.loads(
            (DEFAULT_DATA_DIR / "town_hall_limits" / name).read_text(encoding="utf-8")
        )
        if name == "th03.json":
            payload["buildings"]["cannon"] = {"max_count": 0, "max_level": 4}
        (limits_dir / name).write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(DataValidationError, match=r"th03\.json"):
        load_town_hall_limits(tmp_path)


def test_loader_rejects_overflowing_floats_with_filename(tmp_path: Path) -> None:
    buildings_dir = tmp_path / "buildings"
    buildings_dir.mkdir()
    cannon_text = (DEFAULT_DATA_DIR / "buildings/cannon.json").read_text(encoding="utf-8")

    for literal in ("1e999", "-1e999"):
        (buildings_dir / "cannon.json").write_text(
            cannon_text.replace('"range_tiles": 9.0', f'"range_tiles": {literal}'),
            encoding="utf-8",
        )
        with pytest.raises(
            DataValidationError,
            match=rf"cannon\.json: non-finite JSON number '{literal}'",
        ):
            load_buildings(tmp_path)


def test_loader_rejects_excessive_json_nesting_with_filename(tmp_path: Path) -> None:
    buildings_dir = tmp_path / "buildings"
    buildings_dir.mkdir()
    depth = 3_000
    (buildings_dir / "deep.json").write_text(
        '{"a":' * depth + "1" + "}" * depth,
        encoding="utf-8",
    )

    with pytest.raises(DataValidationError, match=r"deep\.json: JSON nesting depth exceeded"):
        load_buildings(tmp_path)


def test_town_hall_limits_rejects_filename_level_mismatch_blaming_bad_file(tmp_path: Path) -> None:
    limits_dir = tmp_path / "town_hall_limits"
    limits_dir.mkdir()
    for name in ("th01.json", "th02.json"):
        payload = json.loads(
            (DEFAULT_DATA_DIR / "town_hall_limits" / name).read_text(encoding="utf-8")
        )
        if name == "th02.json":
            payload["town_hall_level"] = 3
        (limits_dir / name).write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(
        DataValidationError,
        match=r"th02\.json: town_hall_level 3 does not match filename \(expected 2\)",
    ):
        load_town_hall_limits(tmp_path)
