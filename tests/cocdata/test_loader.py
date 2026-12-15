"""Tests for loading Clash of Clans game data and schema extensibility."""

import json
from pathlib import Path

import pytest

from cocdata import (
    DEFAULT_DATA_DIR,
    DataValidationError,
    load_buildings,
    load_game_data,
    load_town_hall_limits,
    load_troops,
)

EXPECTED_BUILDINGS = {
    "town_hall",
    "gold_mine",
    "elixir_collector",
    "dark_elixir_drill",
    "gold_storage",
    "elixir_storage",
    "dark_elixir_storage",
    "cannon",
    "archer_tower",
    "mortar",
    "air_defense",
    "wizard_tower",
    "hidden_tesla",
    "bomb_tower",
    "x_bow",
    "inferno_tower",
    "eagle_artillery",
    "wall",
    "barracks",
    "dark_barracks",
    "army_camp",
    "laboratory",
    "spell_factory",
    "dark_spell_factory",
    "workshop",
    "clan_castle",
}

EXPECTED_TROOPS = {
    "barbarian",
    "archer",
    "giant",
    "goblin",
    "wall_breaker",
    "balloon",
    "wizard",
}


def test_load_game_data_contains_all_th1_to_th12_entities() -> None:
    game_data = load_game_data()

    assert set(game_data.buildings) == EXPECTED_BUILDINGS
    assert set(game_data.troops) == EXPECTED_TROOPS
    assert sorted(game_data.town_hall_limits) == list(range(1, 13))


def test_every_data_file_has_source_and_fetched_at() -> None:
    game_data = load_game_data()

    for building in game_data.buildings.values():
        assert building.source.startswith("https://clashofclans.fandom.com/wiki/")
        assert building.fetched_at == "2026-12-15"

    for troop in game_data.troops.values():
        assert troop.source.startswith("https://clashofclans.fandom.com/wiki/")
        assert troop.fetched_at == "2026-12-15"

    for limits in game_data.town_hall_limits.values():
        assert limits.source.startswith("https://clashofclans.fandom.com/wiki/")
        assert limits.fetched_at == "2026-12-15"


def test_every_th_limit_covers_every_building() -> None:
    game_data = load_game_data()

    for th_level, limits in game_data.town_hall_limits.items():
        assert limits.town_hall_level == th_level
        assert set(limits.buildings) == EXPECTED_BUILDINGS


def test_th9_to_th12_cover_every_building() -> None:
    game_data = load_game_data()
    all_building_ids = set(game_data.buildings)

    for th_level in range(9, 13):
        assert th_level in game_data.town_hall_limits
        limits = game_data.town_hall_limits[th_level]
        assert limits.town_hall_level == th_level
        assert set(limits.buildings) == all_building_ids


def test_town_hall_limits_match_building_town_hall_required() -> None:
    game_data = load_game_data()

    for th_level, limits in game_data.town_hall_limits.items():
        for bid, limit in limits.buildings.items():
            building = game_data.buildings[bid]
            if bid == "town_hall":
                assert limit.max_count == 1
                assert limit.max_level == th_level
                continue

            unlocked = [lvl.level for lvl in building.levels if lvl.town_hall_required <= th_level]
            if limit.max_count == 0:
                assert limit.max_level == 0
                assert unlocked == []
            else:
                assert limit.max_level == max(unlocked)
                assert building.get_level(limit.max_level).town_hall_required <= th_level


def test_get_level_bounds_and_lookup() -> None:
    buildings = load_buildings()
    troops = load_troops()

    cannon = buildings["cannon"]
    assert cannon.get_level(1).level == 1
    assert cannon.get_level(17).level == 17
    with pytest.raises(KeyError):
        cannon.get_level(0)
    with pytest.raises(KeyError):
        cannon.get_level(18)

    barbarian = troops["barbarian"]
    assert barbarian.get_level(1).level == 1
    assert barbarian.get_level(5).level == 5
    with pytest.raises(KeyError):
        barbarian.get_level(0)
    with pytest.raises(KeyError):
        barbarian.get_level(6)


def test_schema_accepts_higher_town_hall_without_code_changes(tmp_path: Path) -> None:
    """Adding TH13+ data files requires no schema or loader refactoring."""
    buildings_dir = tmp_path / "buildings"
    troops_dir = tmp_path / "troops"
    limits_dir = tmp_path / "town_hall_limits"
    buildings_dir.mkdir()
    troops_dir.mkdir()
    limits_dir.mkdir()

    # Copy existing TH1-12 data and extend Town Hall + limits with TH13.
    for src_path in (DEFAULT_DATA_DIR / "buildings").glob("*.json"):
        payload = json.loads(src_path.read_text(encoding="utf-8"))
        if payload["id"] == "town_hall":
            payload["levels"].append(
                {
                    "level": 13,
                    "cost": 9_000_000,
                    "resource": "gold",
                    "build_time_seconds": 561_600,
                    "hitpoints": 8_200,
                    "town_hall_required": 12,
                    "storage_capacity": 2_000_000,
                    "dark_elixir_capacity": 20_000,
                }
            )
        (buildings_dir / src_path.name).write_text(json.dumps(payload), encoding="utf-8")

    for src_path in (DEFAULT_DATA_DIR / "troops").glob("*.json"):
        (troops_dir / src_path.name).write_text(
            src_path.read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    for src_path in (DEFAULT_DATA_DIR / "town_hall_limits").glob("*.json"):
        (limits_dir / src_path.name).write_text(
            src_path.read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    th12_limits = json.loads((DEFAULT_DATA_DIR / "town_hall_limits/th12.json").read_text("utf-8"))
    th12_limits["town_hall_level"] = 13
    th12_limits["buildings"]["town_hall"] = {"max_count": 1, "max_level": 13}
    (limits_dir / "th13.json").write_text(json.dumps(th12_limits), encoding="utf-8")

    extended = load_game_data(tmp_path)
    assert sorted(extended.town_hall_limits) == list(range(1, 14))
    assert extended.buildings["town_hall"].get_level(13).hitpoints == 8_200


def test_loader_rejects_missing_directories(tmp_path: Path) -> None:
    with pytest.raises(DataValidationError, match="Buildings directory not found"):
        load_buildings(tmp_path)
    with pytest.raises(DataValidationError, match="Troops directory not found"):
        load_troops(tmp_path)
    with pytest.raises(DataValidationError, match="Town Hall limits directory not found"):
        load_town_hall_limits(tmp_path)
