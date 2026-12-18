"""Tests for loading Clash of Clans game data and schema extensibility."""

import json
from datetime import date
from pathlib import Path

import pytest

from cocdata import (
    DEFAULT_DATA_DIR,
    DataValidationError,
    load_buildings,
    load_game_data,
    load_heroes,
    load_town_hall_limits,
    load_traps,
    load_troops,
)

CORE_BUILDINGS = {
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

# Defenses that are merged into newer buildings at high Town Halls and can reach count 0.
MERGEABLE_BUILDINGS = {"cannon", "archer_tower", "eagle_artillery", "scattershot"}


def test_load_game_data_contains_core_entities_and_contiguous_town_halls() -> None:
    game_data = load_game_data()

    assert CORE_BUILDINGS.issubset(set(game_data.buildings))
    assert EXPECTED_TROOPS.issubset(set(game_data.troops))
    assert len(game_data.traps) >= 8
    assert len(game_data.heroes) >= 6
    max_th = len(game_data.buildings["town_hall"].levels)
    assert max_th >= 17
    assert sorted(game_data.town_hall_limits) == list(range(1, max_th + 1))


def test_every_data_file_has_source_and_fetched_at() -> None:
    game_data = load_game_data()

    for entity in (
        *game_data.buildings.values(),
        *game_data.traps.values(),
        *game_data.heroes.values(),
        *game_data.troops.values(),
        *game_data.town_hall_limits.values(),
    ):
        assert entity.source.startswith("https://clashofclans.fandom.com/wiki/")
        assert date.fromisoformat(entity.fetched_at) >= date(2026, 12, 15)


def test_every_th_limit_covers_every_entity() -> None:
    game_data = load_game_data()
    all_buildings = set(game_data.buildings)
    all_traps = set(game_data.traps)
    all_heroes = set(game_data.heroes)

    for th_level, limits in game_data.town_hall_limits.items():
        assert limits.town_hall_level == th_level
        assert set(limits.buildings) == all_buildings
        assert set(limits.traps) == all_traps
        assert set(limits.heroes) == all_heroes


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
                if bid not in MERGEABLE_BUILDINGS:
                    assert unlocked == []
            else:
                assert limit.max_level == max(unlocked)
                assert building.get_level(limit.max_level).town_hall_required <= th_level


def test_get_level_bounds_and_lookup() -> None:
    buildings = load_buildings()
    troops = load_troops()
    traps = load_traps()
    heroes = load_heroes()

    cannon = buildings["cannon"]
    max_cannon = len(cannon.levels)
    assert cannon.get_level(1).level == 1
    assert cannon.get_level(max_cannon).level == max_cannon
    with pytest.raises(KeyError):
        cannon.get_level(0)
    with pytest.raises(KeyError):
        cannon.get_level(max_cannon + 1)

    barbarian = troops["barbarian"]
    max_barb = len(barbarian.levels)
    assert barbarian.get_level(1).level == 1
    assert barbarian.get_level(max_barb).level == max_barb
    with pytest.raises(KeyError):
        barbarian.get_level(0)
    with pytest.raises(KeyError):
        barbarian.get_level(max_barb + 1)

    bomb = traps["bomb"]
    assert bomb.get_level(1).level == 1
    with pytest.raises(KeyError):
        bomb.get_level(len(bomb.levels) + 1)

    king = heroes["barbarian_king"]
    assert king.get_level(1).level == 1
    with pytest.raises(KeyError):
        king.get_level(len(king.levels) + 1)


def test_schema_accepts_higher_town_hall_without_code_changes(tmp_path: Path) -> None:
    """Adding a newer Town Hall level requires no schema or loader refactoring."""
    for folder in ("buildings", "troops", "traps", "heroes", "town_hall_limits"):
        (tmp_path / folder).mkdir()

    th_raw = json.loads((DEFAULT_DATA_DIR / "buildings/town_hall.json").read_text("utf-8"))
    cur_max = len(th_raw["levels"])
    next_th = cur_max + 1
    last_lvl = th_raw["levels"][-1]

    for src_path in (DEFAULT_DATA_DIR / "buildings").glob("*.json"):
        payload = json.loads(src_path.read_text(encoding="utf-8"))
        if payload["id"] == "town_hall":
            payload["levels"].append(
                {
                    "level": next_th,
                    "cost": last_lvl["cost"] + 5_000_000,
                    "resource": "gold",
                    "build_time_seconds": last_lvl["build_time_seconds"] + 86_400,
                    "hitpoints": last_lvl["hitpoints"] + 400,
                    "town_hall_required": cur_max,
                    "storage_capacity": last_lvl["storage_capacity"],
                    "dark_elixir_capacity": last_lvl["dark_elixir_capacity"],
                }
            )
        (tmp_path / "buildings" / src_path.name).write_text(json.dumps(payload), encoding="utf-8")

    for folder in ("troops", "traps", "heroes", "town_hall_limits"):
        for src_path in (DEFAULT_DATA_DIR / folder).glob("*.json"):
            (tmp_path / folder / src_path.name).write_text(
                src_path.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

    last_limits = json.loads(
        (DEFAULT_DATA_DIR / f"town_hall_limits/th{cur_max:02d}.json").read_text("utf-8")
    )
    last_limits["town_hall_level"] = next_th
    last_limits["buildings"]["town_hall"] = {"max_count": 1, "max_level": next_th}
    (tmp_path / "town_hall_limits" / f"th{next_th:02d}.json").write_text(
        json.dumps(last_limits), encoding="utf-8"
    )

    extended = load_game_data(tmp_path)
    assert sorted(extended.town_hall_limits) == list(range(1, next_th + 1))
    assert (
        extended.buildings["town_hall"].get_level(next_th).hitpoints == last_lvl["hitpoints"] + 400
    )


def test_loader_rejects_missing_directories(tmp_path: Path) -> None:
    with pytest.raises(DataValidationError, match="Buildings directory not found"):
        load_buildings(tmp_path)
    with pytest.raises(DataValidationError, match="Traps directory not found"):
        load_traps(tmp_path)
    with pytest.raises(DataValidationError, match="Heroes directory not found"):
        load_heroes(tmp_path)
    with pytest.raises(DataValidationError, match="Troops directory not found"):
        load_troops(tmp_path)
    with pytest.raises(DataValidationError, match="Town Hall limits directory not found"):
        load_town_hall_limits(tmp_path)
