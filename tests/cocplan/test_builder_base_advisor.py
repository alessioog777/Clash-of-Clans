"""Tests for cocplan.builder_base priority advisor."""

from dataclasses import replace

import pytest

from cocdata import load_builder_base_data
from cocplan.account import (
    BuilderBaseProfile,
    BuildersState,
    HeroState,
    StorageState,
    load_account_profile,
)
from cocplan.builder_base import advise_builder_base


def _maxed_bh_profile(bh_level: int) -> BuilderBaseProfile:
    bb = load_builder_base_data()
    lim = bb.builder_hall_limits[bh_level]
    buildings = {
        bid: (blim.max_level,) * blim.max_count
        for bid, blim in lim.buildings.items()
        if bid not in ("builder_hall", "wall") and blim.max_count > 0
    }
    traps = {
        tid: (tlim.max_level,) * tlim.max_count
        for tid, tlim in lim.traps.items()
        if tlim.max_count > 0
    }
    heroes = {
        hid: HeroState(hlim.max_level, "ready")
        for hid, hlim in lim.heroes.items()
        if hlim.max_count > 0
    }
    wall_lim = lim.buildings["wall"]
    walls = {wall_lim.max_level: wall_lim.max_count} if wall_lim.max_count > 0 else {}
    total_b = 1 if bh_level < 6 else 2
    return BuilderBaseProfile(
        builder_hall_level=bh_level,
        buildings=buildings,
        traps=traps,
        walls=walls,
        heroes=heroes,
        troops={},
        storages={
            "builder_gold": StorageState(5_000_000, 5_000_000),
            "builder_elixir": StorageState(5_000_000, 5_000_000),
        },
        builders=BuildersState(free=total_b, total=total_b),
    )


def test_example_th12_builder_base_offense_vs_defense_priority():
    profile = load_account_profile("example_th12.json")

    off = advise_builder_base(profile, priority="offense_first")
    defn = advise_builder_base(profile, priority="defense_first")

    assert off.builder_hall_level == 6
    assert off.free_builders == 2
    assert off.total_builders == 2
    assert off.otto_status.second_builder_unlocked is True
    assert off.otto_status.ottos_outpost_level == 5
    assert len(off.upgrades) == 2
    assert len(defn.upgrades) == 2

    # Offense-first picks Star Laboratory (core_offense) first
    assert off.upgrades[0].entity_id == "star_laboratory"
    assert off.upgrades[0].display_name == "Star Laboratory"
    assert off.upgrades[0].priority_tier == "core_offense"

    # Defense-first picks a key defense (e.g. Multi Mortar / Crusher / Roaster) first
    assert defn.upgrades[0].priority_tier == "key_defenses"
    assert defn.upgrades[0].entity_id != off.upgrades[0].entity_id


def test_ottos_outpost_missing_at_bh6_is_top_priority():
    base = load_account_profile("example_th12.json")
    assert base.builder_base is not None
    bldgs = dict(base.builder_base.buildings)
    bldgs.pop("ottos_outpost")
    bb_no_otto = replace(
        base.builder_base,
        buildings=bldgs,
        builders=BuildersState(free=1, total=1),
    )
    res = advise_builder_base(bb_no_otto)

    assert res.otto_status.second_builder_unlocked is False
    assert len(res.upgrades) == 1
    assert res.upgrades[0].entity_id == "ottos_outpost"
    assert res.upgrades[0].display_name == "O.T.T.O's Outpost"
    assert res.upgrades[0].from_level == 0
    assert res.upgrades[0].to_level == 1


def test_bob_control_prioritized_at_bh9_for_sixth_home_builder():
    bh9 = _maxed_bh_profile(9)
    bh9_in_progress = replace(
        bh9,
        buildings={
            **bh9.buildings,
            "bob_control": (3,),
            "crusher": (8, 9),
            "star_laboratory": (8,),
        },
    )
    res = advise_builder_base(bh9_in_progress, priority="offense_first")
    assert res.otto_status.sixth_home_builder_unlocked is False
    assert res.otto_status.bob_control_level == 3
    assert res.upgrades[0].entity_id == "bob_control"
    assert res.upgrades[0].display_name == "B.O.B Control"
    assert res.upgrades[0].from_level == 3
    assert res.upgrades[0].to_level == 4


def test_builder_base_no_free_builder_and_hero_limit():
    base = load_account_profile("example_th12.json")
    assert base.builder_base is not None
    no_builder = replace(base.builder_base, builders=BuildersState(free=0, total=2))
    res_busy = advise_builder_base(no_builder)
    assert res_busy.upgrades == ()
    assert any("Kein freier Builder-Base-Bauarbeiter" in n for n in res_busy.notes)

    # BH8 with Battle Machine already upgrading -> Battle Copter must be skipped
    bh8 = _maxed_bh_profile(8)
    bh8_hero_busy = replace(
        bh8,
        heroes={
            "battle_machine": HeroState(20, "upgrading"),
            "battle_copter": HeroState(18, "ready"),
        },
        builders=BuildersState(free=1, total=2),
    )
    res_hero = advise_builder_base(bh8_hero_busy)
    assert all(u.entity_kind != "hero" for u in res_hero.upgrades)
    assert any("Battle Machine" in n for n in res_hero.notes)


def test_builder_base_wall_fallback_and_maxed_builder_hall():
    bh6_max = _maxed_bh_profile(6)
    # Only Crusher (5->6, 1.2M gold) and Walls (4->5, 150k gold) remain; 160k gold affords only Wall
    low_res = replace(
        bh6_max,
        buildings={**bh6_max.buildings, "crusher": (5, 6)},
        walls={4: 20, 6: 100},
        storages={
            "builder_gold": StorageState(160_000, 2_500_000),
            "builder_elixir": StorageState(50_000, 2_500_000),
        },
    )
    res_wall = advise_builder_base(low_res)
    assert len(res_wall.upgrades) == 1
    assert res_wall.upgrades[0].entity_id == "wall"
    assert res_wall.upgrades[0].from_level == 4
    assert res_wall.upgrades[0].to_level == 5

    # Everything maxed at BH6 -> proposes Builder Hall 6 -> 7
    res_bh = advise_builder_base(bh6_max)
    assert len(res_bh.upgrades) == 1
    assert res_bh.upgrades[0].entity_id == "builder_hall"
    assert res_bh.upgrades[0].display_name == "Builder Hall"
    assert res_bh.upgrades[0].from_level == 6
    assert res_bh.upgrades[0].to_level == 7


def test_builder_base_determinism_and_validation_errors():
    profile = load_account_profile("example_th12.json")
    assert advise_builder_base(profile) == advise_builder_base(profile)

    no_bb = replace(profile, builder_base=None)
    with pytest.raises(ValueError, match="builder_base"):
        advise_builder_base(no_bb)
    with pytest.raises(ValueError, match="priority"):
        advise_builder_base(profile, priority="invalid")  # type: ignore[arg-type]
