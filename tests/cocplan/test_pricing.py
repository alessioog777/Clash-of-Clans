"""Tests for cocplan.pricing (discount detection, mixed-factor warnings, advisor pricing)."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from cocplan.account import BuildersState, HeroState, StorageState, load_account_profile
from cocplan.advisor import advise
from cocplan.menu_scan import merge_profile, profile_from_menu
from cocplan.pricing import (
    DiscountWarning,
    analyze_pricing,
    apply_discount,
    detect_discount,
    resolve_effective_cost,
)

DATA_PATH = Path(__file__).resolve().parent / "data" / "menu_th12_en.json"


def _load_real_th12_fixture() -> dict:
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def test_detect_discount_real_th12_rows_returns_exact_half():
    fixture = _load_real_th12_fixture()
    collected: list[str] = []
    factor = detect_discount(fixture["rows"], warnings_out=collected)

    assert factor == 0.5
    assert collected == []

    analysis = analyze_pricing(fixture["rows"])
    assert analysis.discount_factor == 0.5
    assert analysis.is_mixed is False
    assert len(analysis.comparisons) == 18
    assert all(c.factor == 0.5 for c in analysis.comparisons)
    # Real scanned menu prices are captured in price_overrides
    assert analysis.price_overrides[("archer_tower", 15)] == 650_000
    assert analysis.price_overrides[("squad_barracks", 1)] == 850_000
    assert analysis.price_overrides[("crafting_station", 1)] == 0
    assert analysis.price_overrides[("town_hall", 13)] == 4_500_000


def test_detect_discount_normal_prices_returns_none_without_warning():
    normal_rows = [
        {"name": "Archer Tower", "count": 7, "target_level": 15, "price": 1_300_000},
        {"name": "Cannon", "count": 6, "target_level": 15, "price": 1_200_000},
        {"name": "Barbarian King", "count": 1, "target_level": 41, "price": 58_000},
    ]
    collected: list[str] = []
    assert detect_discount(normal_rows, warnings_out=collected) is None
    assert collected == []


def test_detect_discount_mixed_factors_emits_warning_and_returns_none():
    mixed_rows = [
        # 50% of 1,300,000
        {"name": "Archer Tower", "count": 7, "target_level": 15, "price": 650_000},
        # 80% of 1,200,000 (Gold Pass)
        {"name": "Cannon", "count": 6, "target_level": 15, "price": 960_000},
        # 100% of 58,000
        {"name": "Barbarian King", "count": 1, "target_level": 41, "price": 58_000},
    ]
    collected: list[str] = []
    with pytest.warns(DiscountWarning, match="Gemischte Preisfaktoren"):
        factor = detect_discount(mixed_rows, warnings_out=collected)

    assert factor is None
    assert len(collected) == 1
    assert "0.5" in collected[0] and "0.8" in collected[0] and "1.0" in collected[0]
    analysis = analyze_pricing(mixed_rows)
    assert analysis.is_mixed is True
    assert analysis.discount_factor is None


def test_advisor_uses_real_menu_prices_and_falls_back_to_discount_factor():
    fixture = _load_real_th12_fixture()
    old = load_account_profile("example_th12.json")
    scan = profile_from_menu(
        fixture["rows"],
        town_hall=fixture["town_hall"],
        storages=fixture["storages"],
        builders=fixture["builders"],
    )
    profile = merge_profile(old, scan)

    # With real menu_rows: uses scanned prices (Squad Barracks 850k, Archer Tower 650k)
    with_scan = advise(profile, mode="farm", menu_rows=fixture["rows"])
    assert with_scan.upgrades[0].entity_id == "squad_barracks"
    assert with_scan.upgrades[0].cost == 850_000
    assert with_scan.upgrades[1].entity_id == "archer_tower"
    assert with_scan.upgrades[1].cost == 650_000
    assert any("Rabatt-Event aktiv (50% Rabatt" in n for n in with_scan.notes)

    # Overflow wall cost also reflects real discounted price (Wall 9->10 = 100,000)
    gold_rec = next(
        r for r in with_scan.resource_plan.overflow_recommendations if r.resource == "gold"
    )
    assert gold_rec.wall_unit_cost == 100_000

    # Without menu_rows, explicit discount_factor=0.5 applies uniformly
    with_factor = advise(profile, mode="farm", discount_factor=0.5)
    assert [(u.entity_id, u.cost) for u in with_factor.upgrades] == [
        (u.entity_id, u.cost) for u in with_scan.upgrades
    ]

    # Without discount: normal cocdata prices apply
    no_discount = advise(profile, mode="farm")
    sb_normal = next(u for u in no_discount.upgrades if u.entity_id == "squad_barracks")
    at_normal = next(u for u in no_discount.upgrades if u.entity_id == "archer_tower")
    assert sb_normal.cost == 1_700_000
    assert at_normal.cost == 1_300_000


def test_discount_event_prioritizes_expensive_upgrades_over_free_and_cheap():
    fixture = _load_real_th12_fixture()
    old = load_account_profile("example_th12.json")
    scan = profile_from_menu(
        fixture["rows"],
        town_hall=fixture["town_hall"],
        storages=fixture["storages"],
        builders=fixture["builders"],
    )
    profile = merge_profile(old, scan)

    # Case 1: On scanned TH12 (AQ busy), without discount Crafting Station (FREE) comes 1st;
    # WITH 50% discount, paid upgrades with real savings (Squad Barracks, Archer Towers) come first.
    no_disc = advise(profile, mode="farm")
    with_disc = advise(profile, mode="farm", menu_rows=fixture["rows"])
    assert no_disc.upgrades[0].entity_id == "crafting_station"
    assert no_disc.upgrades[0].cost == 0
    assert with_disc.upgrades[0].entity_id == "squad_barracks"
    assert all(u.entity_id != "crafting_station" for u in with_disc.upgrades)

    # Case 2: When heroes are ready, Archer Queen 49->50 (saves 42.5k DE = 4.25M eq) beats
    # Squad Barracks (saves 850k) during a 50% discount; without discount new_building comes first.
    heroes_ready = replace(
        profile,
        heroes={
            **profile.heroes,
            "archer_queen": HeroState(49, "ready"),
        },
        builders=BuildersState(free=5, total=5),
    )
    ready_no_disc = advise(heroes_ready, mode="farm")
    ready_with_disc = advise(heroes_ready, mode="farm", discount_factor=0.5)
    assert ready_no_disc.upgrades[0].entity_id == "crafting_station"
    assert ready_with_disc.upgrades[0].entity_id == "archer_queen"
    assert ready_with_disc.upgrades[0].cost == 42_500

    # Case 3: Within same defense tier, Cannon 14->15 (saves 600k) beats Cannon 13->14 (saves 500k)
    # during a discount, whereas without discount lower-level Cannon 13->14 ranks first.
    cannons_only = replace(
        profile,
        buildings={
            **profile.buildings,
            "squad_barracks": (5,),
            "crafting_station": (1,),
            "archer_tower": (17,) * 8,
            "cannon": (17, 17, 17, 17, 17, 14, 13),
        },
        storages={
            "gold": StorageState(10_000_000, 14_000_000),
            "elixir": StorageState(10_000_000, 14_000_000),
            "dark_elixir": StorageState(100_000, 240_000),
        },
    )
    c_no_disc = advise(cannons_only, mode="farm", max_upgrades=1)
    c_with_disc = advise(cannons_only, mode="farm", max_upgrades=1, discount_factor=0.5)
    assert c_no_disc.upgrades[0].from_level == 13
    assert c_with_disc.upgrades[0].from_level == 14


def test_pricing_boundary_validation():
    assert apply_discount(1_300_000, 0.5) == 650_000
    assert apply_discount(1_300_000, None) == 1_300_000
    assert (
        resolve_effective_cost(
            "archer_tower", 15, 1_300_000, price_overrides={("archer_tower", 15): 600_000}
        )
        == 600_000
    )

    with pytest.raises(ValueError, match="discount_factor"):
        apply_discount(1_000, 0.0)
    with pytest.raises(ValueError, match="discount_factor"):
        apply_discount(1_000, 1.5)
    with pytest.raises(ValueError, match="tolerance"):
        detect_discount([], tolerance=0.9)
    with pytest.raises(ValueError, match="discount_factor"):
        advise(load_account_profile("example_th12.json"), discount_factor=0.0)
