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
    "wall",
    "barracks",
    "army_camp",
    "laboratory",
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


def test_load_game_data_contains_all_th1_to_th8_entities() -> None:
    game_data = load_game_data()

    assert set(game_data.buildings) == EXPECTED_BUILDINGS
    assert set(game_data.troops) == EXPECTED_TROOPS
    assert sorted(game_data.town_hall_limits) == list(range(1, 9))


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


def test_get_level_bounds_and_lookup() -> None:
    buildings = load_buildings()
    troops = load_troops()

    cannon = buildings["cannon"]
    assert cannon.get_level(1).level == 1
    assert cannon.get_level(10).level == 10
    with pytest.raises(KeyError):
        cannon.get_level(0)
    with pytest.raises(KeyError):
        cannon.get_level(11)

    barbarian = troops["barbarian"]
    assert barbarian.get_level(1).level == 1
    assert barbarian.get_level(5).level == 5
    with pytest.raises(KeyError):
        barbarian.get_level(0)
    with pytest.raises(KeyError):
        barbarian.get_level(6)


def test_schema_accepts_higher_town_hall_without_code_changes(tmp_path: Path) -> None:
    """Adding TH9+ data files requires no schema or loader refactoring."""
    buildings_dir = tmp_path / "buildings"
    troops_dir = tmp_path / "troops"
    limits_dir = tmp_path / "town_hall_limits"
    buildings_dir.mkdir()
    troops_dir.mkdir()
    limits_dir.mkdir()

    # Copy existing TH1-8 data and extend Town Hall + limits with TH9.
    for src_path in (DEFAULT_DATA_DIR / "buildings").glob("*.json"):
        payload = json.loads(src_path.read_text(encoding="utf-8"))
        if payload["id"] == "town_hall":
            payload["levels"].append(
                {
                    "level": 9,
                    "cost": 2_500_000,
                    "resource": "gold",
                    "build_time_seconds": 172_800,
                    "hitpoints": 4_600,
                    "town_hall_required": 8,
                    "storage_capacity": 1_000_000,
                    "dark_elixir_capacity": 10_000,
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

    th8_limits = json.loads((DEFAULT_DATA_DIR / "town_hall_limits/th08.json").read_text("utf-8"))
    th8_limits["town_hall_level"] = 9
    th8_limits["buildings"]["town_hall"] = {"max_count": 1, "max_level": 9}
    (limits_dir / "th09.json").write_text(json.dumps(th8_limits), encoding="utf-8")

    extended = load_game_data(tmp_path)
    assert sorted(extended.town_hall_limits) == list(range(1, 10))
    assert extended.buildings["town_hall"].get_level(9).hitpoints == 4_600


def test_loader_rejects_missing_directories(tmp_path: Path) -> None:
    with pytest.raises(DataValidationError, match="Buildings directory not found"):
        load_buildings(tmp_path)
    with pytest.raises(DataValidationError, match="Troops directory not found"):
        load_troops(tmp_path)
    with pytest.raises(DataValidationError, match="Town Hall limits directory not found"):
        load_town_hall_limits(tmp_path)
