"""Tests for AccountProfile loading, serialization, cocdata validation, and example_th12.json."""

from dataclasses import replace

import pytest

from cocplan._account_validation import assert_valid_account_profile, validate_account_profile
from cocplan.account import (
    AccountValidationError,
    BuildersState,
    HeroState,
    StorageState,
    load_account_profile,
    save_account_profile,
)


def test_example_th12_loads_and_passes_strict_validation():
    profile = load_account_profile("example_th12.json")

    assert profile.town_hall_level == 12
    assert profile.heroes["archer_queen"] == HeroState(49, "upgrading")
    assert profile.heroes["barbarian_king"] == HeroState(41, "ready")
    assert profile.heroes["grand_warden"] == HeroState(34, "ready")
    assert profile.heroes["minion_prince"] == HeroState(37, "ready")
    assert profile.walls == {9: 2, 10: 278, 11: 10, 12: 3}
    assert sum(profile.walls.values()) == 293
    assert profile.storages["gold"] == StorageState(14_000_000, 14_000_000)
    assert profile.storages["elixir"] == StorageState(14_000_000, 14_000_000)
    assert profile.storages["dark_elixir"] == StorageState(233_900, 240_000)
    assert profile.builders == BuildersState(free=4, total=5)
    assert profile.builder_base is not None
    assert profile.builder_base.builder_hall_level == 6
    assert "buildings" in profile.estimated
    assert "geschätzt" in profile.estimated["buildings"]
    assert validate_account_profile(profile) == []


def test_roundtrip_json_serialization(tmp_path):
    profile = load_account_profile("example_th12.json")
    out = tmp_path / "copy.json"
    save_account_profile(profile, out)
    reloaded = load_account_profile(out)
    assert reloaded == profile


def test_validation_catches_multiple_cocdata_violations_with_clear_messages():
    base = load_account_profile("example_th12.json")
    bad = replace(
        base,
        buildings={
            **base.buildings,
            # Too many cannons for TH12 (max 7) and one overlevelled (max 17)
            "cannon": (15, 15, 15, 15, 15, 15, 15, 18),
            # Scattershot is not unlocked at TH12 (max_count = 0)
            "scattershot": (1,),
        },
        walls={10: 290, 14: 20},  # total 310 > 300 AND level 14 > 13
        heroes={
            **base.heroes,
            "archer_queen": HeroState(70, "upgrading"),  # max 65 at TH12
            "royal_champion": HeroState(5, "ready"),  # not unlocked at TH12
        },
        troops={**base.troops, "dragon": 12},  # exceeds TH12 max
        storages={
            **base.storages,
            "gold": StorageState(15_000_000, 14_000_000),  # amount > capacity
        },
    )

    errors = validate_account_profile(bad)
    joined = "\n".join(errors)

    assert len(errors) >= 8
    assert "buildings['cannon']: count 8 exceeds TH12 limit of 7" in joined
    assert "buildings['cannon'][7]: level 18 exceeds TH12 max level 17" in joined
    assert "buildings['scattershot']: count 1 exceeds TH12 limit of 0" in joined
    assert "walls: total count 310 exceeds TH12 limit of 300" in joined
    assert "walls[14]: wall level 14 exceeds TH12 max level 13" in joined
    assert "heroes['archer_queen']: level 70 exceeds TH12 max level 65" in joined
    assert "heroes['royal_champion']: not unlocked at TH12" in joined
    assert "troops['dragon']: level 12 exceeds TH12 max level" in joined
    assert "storages['gold']: amount 15000000 exceeds capacity 14000000" in joined

    with pytest.raises(AccountValidationError) as exc_info:
        assert_valid_account_profile(bad)
    assert exc_info.value.errors == tuple(errors)


def test_validation_catches_upgrading_hero_without_busy_builder():
    base = load_account_profile("example_th12.json")
    inconsistent = replace(base, builders=BuildersState(free=5, total=5))
    errors = validate_account_profile(inconsistent)
    assert any("upgrading exceeds busy builders" in e for e in errors)


def test_validation_catches_builder_base_violations():
    base = load_account_profile("example_th12.json")
    assert base.builder_base is not None
    bad_bb = replace(
        base.builder_base,
        buildings={**base.builder_base.buildings, "crusher": (5, 5, 7)},  # count 3 > 2, lvl 7 > 6
        heroes={
            **base.builder_base.heroes,
            "battle_machine": HeroState(15, "ready"),  # BH6 max is 10
            "battle_copter": HeroState(15, "ready"),  # unlocked at BH8
        },
    )
    bad = replace(base, builder_base=bad_bb)
    errors = validate_account_profile(bad)
    joined = "\n".join(errors)

    assert "builder_base.buildings['crusher']: count 3 exceeds BH6 limit of 2" in joined
    assert "builder_base.buildings['crusher'][2]: level 7 exceeds BH6 max level 6" in joined
    assert "builder_base.heroes['battle_machine']: level 15 exceeds BH6 max level 10" in joined
    assert "builder_base.heroes['battle_copter']: not unlocked at BH6" in joined
