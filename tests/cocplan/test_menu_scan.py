"""Tests for cocplan.menu_scan (builder-menu reconstruction, warnings, and profile merging)."""

import json
from pathlib import Path

import pytest

from cocplan._account_validation import validate_account_profile
from cocplan.account import BuildersState, HeroState, StorageState, load_account_profile
from cocplan.menu_scan import (
    MenuScanWarning,
    merge_profile,
    parse_duration_seconds,
    profile_from_menu,
    scan_menu,
)

DATA_PATH = Path(__file__).resolve().parent / "data" / "menu_th12_en.json"


def _load_real_th12_fixture() -> dict:
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def test_real_th12_menu_reconstructs_exact_profile():
    fixture = _load_real_th12_fixture()
    scan = scan_menu(
        fixture["rows"],
        town_hall=fixture["town_hall"],
        storages=fixture["storages"],
        builders=fixture["builders"],
    )
    profile = scan.profile

    assert scan.warnings == ()
    assert profile.town_hall_level == 12
    assert profile.builders == BuildersState(free=4, total=5)
    assert profile.storages["gold"] == StorageState(14_000_000, 14_000_000)
    assert profile.storages["elixir"] == StorageState(14_000_000, 14_000_000)
    assert profile.storages["dark_elixir"] == StorageState(240_000, 240_000)

    # Archer Tower: 7 listed at target 15 -> 7x level 14, plus 1 unlisted at TH12 max (17)
    assert profile.buildings["archer_tower"] == (17, 14, 14, 14, 14, 14, 14, 14)
    assert profile.buildings["archer_tower"].count(14) == 7
    assert "max (nicht gelistet" in scan.unlisted_max["archer_tower"]

    # Cannon: 6x target 15 (L14) + 1x target 14 (L13) = all 7 accounted for
    assert profile.buildings["cannon"] == (14, 14, 14, 14, 14, 14, 13)
    assert "cannon" not in scan.unlisted_max

    # New buildings are not built
    assert "squad_barracks" not in profile.buildings
    assert "crafting_station" not in profile.buildings
    assert set(scan.not_built) == {"crafting_station", "squad_barracks"}

    # Unlisted buildings set to TH12 max and marked "max (nicht gelistet)"
    assert profile.buildings["air_defense"] == (10, 10, 10, 10)
    assert profile.buildings["army_camp"] == (10, 10, 10, 10)
    assert profile.buildings["eagle_artillery"] == (3,)
    assert profile.buildings["x_bow"] == (6, 6, 6, 6)
    assert scan.unlisted_max["air_defense"] == "max (nicht gelistet)"
    assert "max (nicht gelistet)" in profile.estimated["max_unlisted"]

    # B.O.B.'s Hut must NOT be added when total builders < 6
    assert "bobs_hut" not in profile.buildings
    assert profile.buildings["builder_hut"] == (1, 1, 1, 1, 1)

    # Traps: 6 listed types + unlisted tornado_trap at TH12 max (L3)
    assert profile.traps["seeking_air_mine"] == (2, 2, 2, 2, 2, 2)
    assert profile.traps["skeleton_trap"] == (3, 3, 3)
    assert profile.traps["spring_trap"] == (5, 5, 5, 5, 5, 5, 5, 5)
    assert profile.traps["giant_bomb"] == (3, 3, 3, 3, 3, 3)
    assert profile.traps["air_bomb"] == (4, 4, 4, 4, 4, 4)
    assert profile.traps["bomb"] == (7, 7, 7, 7, 7, 7)
    assert profile.traps["tornado_trap"] == (3,)
    assert scan.unlisted_max["tornado_trap"] == "max (nicht gelistet)"

    # Walls: 2x L9, 273x L10, 1x L11, 6x L12 + 18 missing walls filled as TH12 max L13 = 300
    assert profile.walls == {9: 2, 10: 273, 11: 1, 12: 6, 13: 18}
    assert sum(profile.walls.values()) == 300
    assert "max (nicht gelistet" in scan.unlisted_max["wall"]

    # Heroes: BK=40, MP=36, GW=33 ready; Archer Queen upgrading
    assert profile.heroes["barbarian_king"] == HeroState(40, "ready")
    assert profile.heroes["minion_prince"] == HeroState(36, "ready")
    assert profile.heroes["grand_warden"] == HeroState(33, "ready")
    assert profile.heroes["archer_queen"].status == "upgrading"
    assert profile.heroes["archer_queen"].level == 40
    assert "archer_queen" in scan.in_progress
    assert "heroes.archer_queen" in profile.estimated

    # Strict cocdata validation passes with zero errors
    assert validate_account_profile(profile) == []


def test_profile_from_menu_returns_account_profile_cleanly():
    fixture = _load_real_th12_fixture()
    collected: list[str] = []
    profile = profile_from_menu(
        fixture["rows"],
        town_hall=fixture["town_hall"],
        storages=fixture["storages"],
        builders=fixture["builders"],
        warnings_out=collected,
    )
    assert collected == []
    assert profile.buildings["archer_tower"].count(14) == 7
    assert profile.heroes["archer_queen"].status == "upgrading"


def test_contradictions_warn_and_are_never_silently_corrected():
    storages = {
        "gold": StorageState(10_000_000, 14_000_000),
        "elixir": StorageState(10_000_000, 14_000_000),
        "dark_elixir": StorageState(100_000, 240_000),
    }
    builders = BuildersState(free=5, total=5)
    bad_rows = [
        # 9 Archer Towers exceeds TH12 max_count=8
        {"name": "Archer Tower", "count": 9, "target_level": 15, "in_progress": False},
        # Cannon target 19 exceeds TH12 max_level=17
        {"name": "Cannon", "count": 1, "target_level": 19, "in_progress": False},
        # 305 walls exceeds TH12 max_count=300
        {"name": "Wall", "count": 305, "target_level": 11, "in_progress": False},
        # Town Hall target 14 contradicts TH12 (expected 13)
        {"name": "Town Hall", "count": 1, "target_level": 14, "in_progress": False},
        # In-progress hero with 0 busy builders (5/5 free)
        {
            "name": "Archer Queen",
            "count": 1,
            "target_level": None,
            "time": "2d",
            "in_progress": True,
        },
        # Unknown entity name
        {"name": "Laser Catapult", "count": 1, "target_level": 2, "in_progress": False},
    ]

    collected: list[str] = []
    with pytest.warns(MenuScanWarning):
        profile = profile_from_menu(
            bad_rows,
            town_hall=12,
            storages=storages,
            builders=builders,
            warnings_out=collected,
        )

    joined = "\n".join(collected)
    assert "archer_tower" in joined and "überschreitet TH12-Limit (8)" in joined
    assert "cannon" in joined and "überschreitet TH12-Maximum (17)" in joined
    assert "Wall" in joined and "überschreitet TH12-Limit (300)" in joined
    assert "Town Hall" in joined and "widerspricht aktuellem TH12" in joined
    assert "Bauarbeiter-Widerspruch" in joined
    assert "Laser Catapult" in joined

    # Contradictions must NOT be silently clamped/corrected
    assert len(profile.buildings["archer_tower"]) == 9
    assert 18 in profile.buildings["cannon"]
    assert profile.walls[10] == 305
    # Strict validator also catches the uncorrected contradictions
    assert len(validate_account_profile(profile)) >= 3


def test_merge_profile_overwrites_estimates_and_shrinks_estimated_field():
    old = load_account_profile("example_th12.json")
    fixture = _load_real_th12_fixture()
    scan = profile_from_menu(
        fixture["rows"],
        town_hall=fixture["town_hall"],
        storages=fixture["storages"],
        builders=fixture["builders"],
    )

    merged = merge_profile(old, scan)

    # Scanned values overwrite old estimates
    assert merged.buildings["archer_tower"] == (17, 14, 14, 14, 14, 14, 14, 14)
    assert merged.buildings["cannon"] == (14, 14, 14, 14, 14, 14, 13)
    assert "squad_barracks" not in merged.buildings
    assert "crafting_station" not in merged.buildings
    assert merged.walls == {9: 2, 10: 273, 11: 1, 12: 6, 13: 18}
    assert merged.heroes["barbarian_king"] == HeroState(40, "ready")
    assert merged.heroes["grand_warden"] == HeroState(33, "ready")
    assert merged.heroes["minion_prince"] == HeroState(36, "ready")
    # Archer Queen keeps known level 49 from old while status & remaining_s come from scan
    assert merged.heroes["archer_queen"] == HeroState(49, "upgrading", remaining_s=252_000)
    assert "heroes.archer_queen" not in merged.estimated

    # Unscanned sections are preserved from old
    assert merged.troops == old.troops
    assert merged.spells == old.spells
    assert merged.siege_machines == old.siege_machines
    assert merged.equipment == old.equipment
    assert merged.builder_base == old.builder_base

    # estimated field strictly shrinks (buildings, traps, storages.dark_elixir.capacity removed)
    assert len(merged.estimated) < len(old.estimated)
    assert "buildings" not in merged.estimated
    assert "traps" not in merged.estimated
    assert "storages.dark_elixir.capacity" not in merged.estimated
    assert "max_unlisted" in merged.estimated
    assert validate_account_profile(merged) == []


def test_input_boundary_validation_and_duration_parsing():
    assert parse_duration_seconds("2d 22h") == 2 * 86_400 + 22 * 3_600
    assert parse_duration_seconds("6d 12h") == 6 * 86_400 + 12 * 3_600
    assert parse_duration_seconds("-") is None
    assert parse_duration_seconds(None) is None

    storages = {"gold": 1_000, "elixir": 1_000, "dark_elixir": 100}
    with pytest.raises(ValueError, match="town_hall"):
        profile_from_menu([], town_hall=999, storages=storages, builders=(1, 2))
    with pytest.raises(ValueError, match="storages"):
        profile_from_menu([], town_hall=12, storages={"gold": 100}, builders=(1, 2))
    with pytest.raises(ValueError, match="builders"):
        profile_from_menu([], town_hall=12, storages=storages, builders="invalid")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="count"):
        profile_from_menu(
            [{"name": "Cannon", "count": 0, "target_level": 15}],
            town_hall=12,
            storages=storages,
            builders=(1, 2),
        )
