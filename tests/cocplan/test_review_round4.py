"""Regression tests for PR review round 4 fixes (bugs 1-4 and minor cleanups)."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from cocdata import (
    BuildingLimit,
    DataValidationError,
    TownHallLimits,
    TownHallWeaponLevel,
    load_game_data,
    load_names_en,
    validate_building,
    validate_town_hall_limits,
)
from coclayout import Layout, Placement
from cocplan.account import (
    BuildersState,
    InProgressUpgrade,
    StorageState,
    load_account_profile,
)
from cocplan.advisor import advise
from cocplan.attack_models import AttackStep, EnemyBase, LootAvailable
from cocplan.attack_sim import simulate_attack
from cocplan.bot_chooser import BotChooserConfig, CocplanChooser
from cocplan.build_queue import build_queue
from cocplan.candidates import collect_candidates, is_village_maxed_for_th
from cocplan.config import PlannerConfig
from cocplan.menu_engine import decide_menu_upgrade
from cocplan.menu_models import MenuRow, MenuSnapshot, UpgradeDecision
from cocplan.models import BuildingInstance, VillageState
from cocplan.pricing import analyze_pricing

REPO_ROOT = Path(__file__).resolve().parents[2]


def _synthetic_giga_tesla_gd():
    """Return a copy of GameData where TH12 Giga Tesla has 5 upgradeable levels."""
    gd = load_game_data()
    th = gd.buildings["town_hall"]
    giga_levels = (
        TownHallWeaponLevel(1, 0, "gold", 0, 7500, 100.0, 0),
        TownHallWeaponLevel(2, 1_500_000, "gold", 43_200, 7500, 120.0, 0),
        TownHallWeaponLevel(3, 2_000_000, "gold", 86_400, 7500, 120.0, 0),
        TownHallWeaponLevel(4, 3_000_000, "gold", 172_800, 7500, 140.0, 0),
        TownHallWeaponLevel(5, 4_000_000, "gold", 259_200, 7500, 140.0, 500),
    )
    new_weapons = tuple(
        replace(w, levels=giga_levels) if w.id == "giga_tesla" else w for w in th.weapons
    )
    new_th = replace(th, weapons=new_weapons)
    new_buildings = dict(gd.buildings)
    new_buildings["town_hall"] = new_th
    return replace(gd, buildings=new_buildings)


def test_bug1_busy_upgrades_are_never_scheduled_twice():
    profile = load_account_profile("example_th12.json")
    start_dt = datetime(2026, 12, 22, 10, 0)
    q = build_queue(
        profile,
        builders=5,
        loot_per_hour={"gold": 1_500_000, "elixir": 1_500_000, "dark_elixir": 10_000},
        start=start_dt,
        busy=["army_camp=1d", "archer_queen=2d"],
    )

    # Army Camp had two level-9 camps ([10, 10, 9, 9]); idx 1 is already upgrading 9->10,
    # so only idx 2 (9->10) may appear in the queue.
    camp_steps = [
        (it.index, it.from_level, it.to_level) for it in q.items if it.name == "army_camp"
    ]
    assert camp_steps == [(2, 9, 10)]

    # Archer Queen is already upgrading 49->50; first scheduled step must be 50->51.
    aq_steps = [(it.from_level, it.to_level) for it in q.items if it.name == "archer_queen"]
    assert (49, 50) not in aq_steps
    assert aq_steps[0] == (50, 51)


def test_bug1_in_progress_target_level_marks_exact_instance():
    profile = load_account_profile("example_th12.json")
    # Archer towers are [15, 15, 15, 15, 15, 14, 14, 14]. Mark one L15->16 as in progress.
    with_prog = replace(
        profile,
        builders=BuildersState(free=3, total=5),
        in_progress=(
            InProgressUpgrade("archer_tower", "building", remaining_s=3_600, target_level=16),
            InProgressUpgrade("archer_queen", "hero", remaining_s=7_200, target_level=50),
        ),
    )
    q = build_queue(
        with_prog,
        builders=5,
        loot_per_hour={"gold": 1_500_000, "elixir": 1_500_000, "dark_elixir": 10_000},
        start=datetime(2026, 12, 22, 10, 0),
    )

    at_14_15 = [it for it in q.items if it.name == "archer_tower" and it.from_level == 14]
    at_15_16 = [it for it in q.items if it.name == "archer_tower" and it.from_level == 15]
    # All three L14 towers still upgrade 14->15 and then 15->16; of the five L15 towers,
    # one is already upgrading 15->16, leaving 4 + 3 = 7 transitions from 15->16.
    assert len(at_14_15) == 3
    assert len(at_15_16) == 7


def test_bug3_mortar_splash_scales_with_grouped_archer_agents():
    gd = load_game_data()
    # One Mortar L12 (DPS=38, range 4..11, splash_radius=1.5) in an otherwise empty TH12 layout.
    layout = Layout(
        town_hall_level=12,
        mode="farm",
        placements=(Placement(entity_id="mortar", instance=1, x=20, y=20, level=12),),
        walls=(),
    )
    enemy = EnemyBase(layout=layout, loot=LootAvailable())
    # Place Archers at tile (14, 21) -> distance ~7.5 tiles (inside mortar's 4..11 range, outside
    # archer's 3.5+1.0 attack range so archers must walk toward mortar and take identical splash).
    # Better: use Archers L1 (HP=20, DPS=7) vs Mortar L12 (DPS=38 -> 9.5 dmg per 0.25s tick).
    # Single Archer (scale=1, HP=20): takes 9.5 dmg/tick -> dies on tick 3 (0.75s).
    # 40 Archers (10 agents of scale=4, HP=80 each): must take 9.5*4 = 38 dmg/tick -> also die on
    # tick 3! Before the fix, each 4-archer agent only lost 9.5 HP/tick (taking 9 ticks = 2.25s!).
    one_step = (AttackStep(0.0, "archer", "troop", 1, (14, 21), "single"),)
    forty_steps = (AttackStep(0.0, "archer", "troop", 40, (14, 21), "swarm"),)

    res_one = simulate_attack(
        one_step, enemy, attacker_levels={"archer": 1}, game_data=gd, max_time=10.0, dt=0.25
    )
    res_forty = simulate_attack(
        forty_steps, enemy, attacker_levels={"archer": 1}, game_data=gd, max_time=10.0, dt=0.25
    )
    assert res_one.surviving_units == 0
    assert res_forty.surviving_units == 0
    # With 4x splash damage per hit on scale=4 agents, 40 archers die in the exact same time as 1!
    assert res_forty.duration_seconds == res_one.duration_seconds


def test_bug4_town_hall_weapons_have_validated_levels_and_plan_integration():
    gd = load_game_data()
    th = gd.buildings["town_hall"]
    for wp in th.weapons:
        assert len(wp.levels) >= 1
        assert wp.source.startswith("https://clashofclans.fandom.com/wiki/")
        assert wp.fetched_at == "2026-12-22"
        l1 = wp.get_level(1)
        assert l1.level == 1 and l1.hitpoints > 0 and l1.dps == wp.dps

    # Validation rejects empty levels and non-positive L2 cost.
    w0 = th.weapons[0]
    with pytest.raises(DataValidationError, match="at least one level"):
        validate_building(replace(th, weapons=(replace(w0, levels=()),)))
    bad_l2 = replace(
        w0,
        levels=(w0.levels[0], TownHallWeaponLevel(2, 0, "gold", 3600, 7500, 140.0, 500)),
    )
    with pytest.raises(DataValidationError, match="cost must be positive for level > 1"):
        validate_building(replace(th, weapons=(bad_l2,)))

    # Multi-level Giga Tesla integrates into build_queue, candidates, and pricing.
    gd_multi = _synthetic_giga_tesla_gd()
    validate_building(gd_multi.buildings["town_hall"])

    # Pricing detects 50% discount on Giga Tesla L2 (normal 1.5M -> menu 750k).
    analysis = analyze_pricing(
        [{"name": "Giga Tesla", "target_level": 2, "price": 750_000, "resource": "gold"}],
        game_data=gd_multi,
    )
    assert analysis.discount_factor == 0.5
    assert analysis.price_overrides[("giga_tesla", 2)] == 750_000

    # Candidates & maxed-for-TH gate check Giga Tesla L1->5 before TH13.
    th12_lims = gd_multi.town_hall_limits[12].buildings
    all_max_bldgs = []
    for bid, lim in th12_lims.items():
        if bid in ("town_hall", "wall") or lim.max_count == 0:
            continue
        for i in range(lim.max_count):
            all_max_bldgs.append(BuildingInstance(bid, lim.max_level, f"{bid}_{i}"))
    state = VillageState(
        town_hall_level=12,
        buildings=tuple(all_max_bldgs),
        gold=14_000_000,
        elixir=14_000_000,
        gold_capacity=14_000_000,
        elixir_capacity=14_000_000,
        free_builders=5,
        dark_elixir=240_000,
        dark_elixir_capacity=240_000,
    )
    cfg = PlannerConfig()
    assert is_village_maxed_for_th(state, gd_multi, cfg) is False
    cands = collect_candidates(state, gd_multi, cfg, set(), {}, require_affordable=True)
    assert any(c.building_type == "giga_tesla" and c.target_level == 2 for c in cands)
    assert not any(c.building_type == "town_hall" for c in cands)

    # build_queue schedules Giga Tesla L1->2..5 and respects --busy giga_tesla=1d.
    profile = load_account_profile("example_th12.json", game_data=gd_multi)
    q = build_queue(
        profile,
        builders=5,
        loot_per_hour={"gold": 1_500_000, "elixir": 1_500_000, "dark_elixir": 10_000},
        start=datetime(2026, 12, 22, 10, 0),
        busy=["giga_tesla=1d", "archer_queen=2d"],
        game_data=gd_multi,
    )
    gt_steps = [(it.from_level, it.to_level, it.kind) for it in q.items if it.name == "giga_tesla"]
    assert gt_steps == [(2, 3, "weapon"), (3, 4, "weapon"), (4, 5, "weapon")]


def test_minor_event_discount_consistent_meaning_at_non_half_value():
    gd = load_game_data()
    # Cannon L15 normal cost is 1,200,000 Gold.
    # With event_discount = 0.2 (20% off), discounted price is 960,000 (NOT 240,000!).
    assert gd.buildings["cannon"].get_level(15).cost == 1_200_000

    # 1. menu_engine / MenuSnapshot: 0.2 means 20% off -> 960,000 accepted, 240,000 rejected.
    snap_ok = MenuSnapshot(
        rows=[MenuRow("Kanone", "building", 1, 15, 960_000, "gold")],
        complete=True,
        resources={"gold": 5_000_000, "elixir": 5_000_000, "dark_elixir": 100_000},
        storage_caps={"gold": 14_000_000},
        free_builders=2,
        total_builders=5,
        town_hall_level=12,
        event_discount=0.2,
    )
    res_ok = decide_menu_upgrade(snap_ok, game_data=gd)
    assert isinstance(res_ok.decision, UpgradeDecision)
    assert res_ok.decision.price == 960_000

    snap_bad = MenuSnapshot(
        rows=[MenuRow("Kanone", "building", 1, 15, 240_000, "gold")],
        complete=True,
        resources={"gold": 5_000_000, "elixir": 5_000_000, "dark_elixir": 100_000},
        storage_caps={"gold": 14_000_000},
        free_builders=2,
        total_builders=5,
        town_hall_level=12,
        event_discount=0.2,
    )
    res_bad = decide_menu_upgrade(snap_bad, game_data=gd)
    assert res_bad.skipped[0].skip_code == "price_mismatch"

    # Boundary: 0.0 (no discount) is valid; 1.0 (100% off) is rejected.
    snap_zero = MenuSnapshot((), True, {}, {}, 1, 5, 12, event_discount=0.0)
    assert snap_zero.event_discount == 0.0
    with pytest.raises(ValueError, match="MenuSnapshot.event_discount"):
        MenuSnapshot((), True, {}, {}, 1, 5, 12, event_discount=1.0)

    # 2. CocplanChooser uses the exact same 0.2 = 20% off semantics.
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class _BotRow:
        name: str
        kind: str
        count: int | None
        target_level: int | None
        price: int | None
        resource: str
        busy: bool | None
        locked: bool | None

    @dataclass(frozen=True)
    class _BotSnap:
        rows: tuple[_BotRow, ...]
        complete: bool
        resources: dict[str, int | None]
        storage_caps: dict[str, int | None]
        free_builders: int | None
        total_builders: int | None
        town_hall_level: int
        event_discount: float | None

    chooser = CocplanChooser(BotChooserConfig(menu_walls=False), game_data=gd)
    bot_snap = _BotSnap(
        rows=(
            _BotRow("Cannon", "building", 1, 15, 960_000, "gold", False, False),
            _BotRow("Cannon", "building", 1, 15, 240_000, "gold", False, False),
        ),
        complete=True,
        resources={"gold": 5_000_000, "elixir": 5_000_000, "dark_elixir": 100_000},
        storage_caps={"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 240_000},
        free_builders=2,
        total_builders=5,
        town_hall_level=12,
        event_discount=0.2,
    )
    dec = chooser.choose(bot_snap)
    assert dec.index == 0
    assert dict(dec.rejected)[1] == "price mismatch"


def test_minor_advisor_farm_eta_skips_hero_blocked_by_one_hero_rule():
    # example_th12.json has archer_queen upgrading -> no hero may appear in Farm-ETA,
    # even when resources are empty and heroes would otherwise rank at the top of unselected.
    base = load_account_profile("example_th12.json")
    poor = replace(
        base,
        storages={
            "gold": StorageState(0, 14_000_000),
            "elixir": StorageState(0, 14_000_000),
            "dark_elixir": StorageState(0, 240_000),
        },
        builders=BuildersState(free=0, total=5),
    )
    advice = advise(poor, mode="farm")
    nxt = advice.resource_plan.next_expensive_upgrade
    assert nxt is not None
    assert nxt.entity_id not in load_game_data().heroes


def test_minor_bidirectional_th_limit_check_and_cache_and_names_and_notice(tmp_path: Path):
    # Bidirectional TH limit check: max_level too low when next level only requires <= TH.
    gd = load_game_data()
    th1_lim = gd.town_hall_limits[1]
    bad_buildings = dict(th1_lim.buildings)
    bad_buildings["gold_storage"] = BuildingLimit(max_count=1, max_level=1)
    # At TH1, Gold Storage L1 requires TH1 and L2 requires TH2 -> let's pick TH2 where L2 req TH2!
    th2_lim = gd.town_hall_limits[2]
    bad_th2_bldgs = dict(th2_lim.buildings)
    bad_th2_bldgs["cannon"] = BuildingLimit(max_count=2, max_level=1)  # Cannon L2 requires TH1!
    bad_limits = {
        1: th1_lim,
        2: TownHallLimits(
            2, bad_th2_bldgs, th2_lim.source, th2_lim.fetched_at, th2_lim.traps, th2_lim.heroes
        ),
    }
    with pytest.raises(DataValidationError, match="max_level 1 is too low"):
        validate_town_hall_limits(bad_limits, buildings=gd.buildings)

    # load_game_data() is cached.
    assert load_game_data() is gd

    # names_en.json uses strict _json_utils.read_json (rejects duplicate keys).
    bad_names = tmp_path / "dup_names.json"
    bad_names.write_text('{"entities": [], "entities": []}', encoding="utf-8")
    with pytest.raises(DataValidationError, match="duplicate JSON key"):
        load_names_en(bad_names)

    # All coclayout JSON data files stay under 500 lines.
    layout_jsons = list((REPO_ROOT / "src" / "coclayout" / "data").glob("*.json"))
    assert len(layout_jsons) >= 22
    for p in layout_jsons:
        assert len(p.read_text(encoding="utf-8").splitlines()) < 500, f"{p.name} >= 500 lines"

    # NOTICE file exists and cites Fandom CC BY-SA.
    notice = (REPO_ROOT / "NOTICE").read_text(encoding="utf-8")
    assert "Fandom" in notice and "CC BY-SA" in notice
