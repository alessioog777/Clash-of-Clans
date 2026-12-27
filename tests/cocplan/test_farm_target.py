"""Tests for cocplan.farm_target (wiki loot penalty, search cost, full storages, advisor ETA)."""

import pytest

from cocplan.account import StorageState
from cocplan.advisor_models import NextExpensiveUpgrade
from cocplan.attack_models import LootAvailable
from cocplan.farm_target import (
    FarmEvents,
    compute_min_threshold,
    judge_target,
    next_search_cost,
    th_loot_multiplier,
)


def _open_th12_storages() -> dict[str, StorageState]:
    return {
        "gold": StorageState(4_000_000, 14_000_000),
        "elixir": StorageState(4_000_000, 14_000_000),
        "dark_elixir": StorageState(100_000, 240_000),
    }


def _full_th12_storages() -> dict[str, StorageState]:
    return {
        "gold": StorageState(14_000_000, 14_000_000),
        "elixir": StorageState(14_000_000, 14_000_000),
        "dark_elixir": StorageState(240_000, 240_000),
    }


def test_verified_wiki_next_cost_and_th_loot_multiplier():
    # Verified from clashofclans.fandom.com/wiki/Raids on 2026-12-18
    assert next_search_cost(12) == 1_100
    assert next_search_cost(11) == 1_000
    assert next_search_cost(18) == 1_700
    assert next_search_cost(19) is None  # Beyond verified wiki table -> never invented

    assert th_loot_multiplier(12, 16) == 2.00
    assert th_loot_multiplier(12, 14) == 1.50
    assert th_loot_multiplier(12, 13) == 1.20
    assert th_loot_multiplier(12, 12) == 1.00
    assert th_loot_multiplier(12, 11) == 0.80
    assert th_loot_multiplier(12, 10) == 0.50
    assert th_loot_multiplier(12, 9) == 0.25
    assert th_loot_multiplier(12, 8) == 0.05


def test_real_th12_vs_th11_2x_loot_event_example():
    # Real attack: TH12 vs TH11 with "Loot Available 2x" (cake event) + 100% bonus
    loot = LootAvailable(gold=854_990, elixir=1_187_464, dark_elixir=23_508)
    bonus = LootAvailable(gold=30_000, elixir=30_000, dark_elixir=600)
    events = FarmEvents(
        loot_multiplier=2.0,
        league_bonus=bonus,
        loot_already_adjusted=True,
        event_name="Loot Available 2x",
    )

    verdict = judge_target(
        loot=loot,
        enemy_th=11,
        own_th=12,
        storages=_open_th12_storages(),
        mode="farm",
        events=events,
    )

    assert verdict.attack is True
    assert verdict.th_multiplier == 0.80
    assert verdict.event_multiplier == 2.0
    assert verdict.search_cost_gold == 1_100
    assert verdict.effective_loot == LootAvailable(
        gold=884_990, elixir=1_217_464, dark_elixir=24_108
    )
    expected_score = (884_990 + 1_217_464 + 24_108 * 100) - 1_100
    assert verdict.score == float(expected_score)
    assert verdict.ignored_resources == ()

    # When Gold & Elixir storages are full (14M/14M), only DE counts (Gold & Elixir count as 0!)
    only_de_open = {
        "gold": StorageState(14_000_000, 14_000_000),
        "elixir": StorageState(14_000_000, 14_000_000),
        "dark_elixir": StorageState(200_000, 240_000),
    }
    de_verdict = judge_target(
        loot=loot,
        enemy_th=11,
        own_th=12,
        storages=only_de_open,
        mode="farm",
        events=events,
    )
    assert de_verdict.attack is True
    assert de_verdict.effective_loot == LootAvailable(gold=0, elixir=0, dark_elixir=24_108)
    assert de_verdict.ignored_resources == ("gold", "elixir")
    assert de_verdict.score == float(24_108 * 100 - 1_100)


def test_full_storages_skip_in_farm_but_allow_war_stars_trophies():
    loot = LootAvailable(gold=900_000, elixir=900_000, dark_elixir=10_000)
    full = _full_th12_storages()

    farm_v = judge_target(loot, enemy_th=12, own_th=12, storages=full, mode="farm", events=None)
    assert farm_v.attack is False
    assert farm_v.score == 0.0
    assert set(farm_v.ignored_resources) == {"gold", "elixir", "dark_elixir"}
    assert "voll" in farm_v.reason.lower()

    for special_mode in ("war", "stars", "trophies"):
        v = judge_target(
            loot, enemy_th=12, own_th=12, storages=full, mode=special_mode, events=None
        )
        assert v.attack is True
        assert v.score > 0.0
        assert special_mode in v.reason


def test_th_difference_plus_minus_two_applies_wiki_penalty_and_bonus():
    # Base loot of 220k Gold + 220k Elixir + 0 DE = 440k raw.
    # At TH12 default threshold = 385,000:
    # - Against TH10 (diff = -2, 50% penalty): 220k - 1,100 = 218,900 < 385,000 -> SKIP
    # - Against TH14 (diff = +2, 150% bonus): 660k - 1,100 = 658,900 >= 385,000 -> ATTACK
    loot = LootAvailable(gold=220_000, elixir=220_000, dark_elixir=0)
    storages = _open_th12_storages()

    vs_lower = judge_target(loot, enemy_th=10, own_th=12, storages=storages, mode="farm")
    vs_higher = judge_target(loot, enemy_th=14, own_th=12, storages=storages, mode="farm")

    assert vs_lower.th_multiplier == 0.50
    assert vs_lower.effective_loot == LootAvailable(gold=110_000, elixir=110_000, dark_elixir=0)
    assert vs_lower.score == 218_900.0
    assert vs_lower.attack is False

    assert vs_higher.th_multiplier == 1.50
    assert vs_higher.effective_loot == LootAvailable(gold=330_000, elixir=330_000, dark_elixir=0)
    assert vs_higher.score == 658_900.0
    assert vs_higher.attack is True


def test_dynamic_threshold_adapts_to_advisor_next_upgrade_eta():
    soon_upgrade = NextExpensiveUpgrade(
        entity_id="archer_tower",
        display_name="Archer Tower",
        from_level=14,
        to_level=15,
        cost=1_300_000,
        resource="gold",
        available_after_plan=1_180_000,
        missing_amount=120_000,
        farm_rate_per_hour=800_000,
        hours_to_afford=0.15,
        storage_bottleneck=False,
    )
    far_upgrade = NextExpensiveUpgrade(
        entity_id="grand_warden",
        display_name="Grand Warden",
        from_level=33,
        to_level=34,
        cost=7_400_000,
        resource="elixir",
        available_after_plan=2_600_000,
        missing_amount=4_800_000,
        farm_rate_per_hour=800_000,
        hours_to_afford=6.0,
        storage_bottleneck=False,
    )

    t_soon = compute_min_threshold(12, soon_upgrade)
    t_far = compute_min_threshold(12, far_upgrade)
    assert t_soon == 120_000.0
    assert t_far == 350_000.0
    assert t_soon < t_far

    # A 150k raid is accepted when only 120k is missing, but skipped on a 6h grind
    modest = LootAvailable(gold=150_000, elixir=0, dark_elixir=0)
    storages = _open_th12_storages()
    v_soon = judge_target(modest, 12, 12, storages, "farm", next_upgrade=soon_upgrade)
    v_far = judge_target(modest, 12, 12, storages, "farm", next_upgrade=far_upgrade)
    assert v_soon.attack is True
    assert v_far.attack is False


def test_farm_target_boundary_validation():
    storages = _open_th12_storages()
    loot = LootAvailable(100_000, 100_000, 1_000)
    with pytest.raises(ValueError, match="mode"):
        judge_target(loot, 12, 12, storages, mode="invalid")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="enemy_th"):
        judge_target(loot, 0, 12, storages, mode="farm")
    with pytest.raises(ValueError, match="own_th"):
        judge_target(loot, 12, 0, storages, mode="farm")
    with pytest.raises(ValueError, match="loot_multiplier"):
        FarmEvents(loot_multiplier=0.0)
    with pytest.raises(ValueError, match="storages"):
        judge_target(loot, 12, 12, {"gold": StorageState(0, 100)}, mode="farm")
