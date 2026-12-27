"""Regression tests for review round 5 fixes on feature/cocplan-review-fixes."""

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from cocdata import TownHallWeaponLevel, load_game_data
from coclayout import Layout, Placement
from cocplan.account import (
    BuildersState,
    InProgressUpgrade,
    StorageState,
)
from cocplan.attack_models import AttackStep, EnemyBase, LootAvailable
from cocplan.attack_sim import simulate_attack
from cocplan.build_queue import build_queue
from cocplan.cli import main
from cocplan.menu_scan import scan_menu
from cocplan.models import ActiveUpgrade, BuildingInstance, VillageState
from cocplan.plan_check import check_plan_file
from cocplan.planner import plan_upgrades
from cocplan.validation import validate_state

REPO_ROOT = Path(__file__).resolve().parents[2]


def _th12_storages() -> dict[str, StorageState]:
    return {
        "gold": StorageState(14_000_000, 14_000_000),
        "elixir": StorageState(14_000_000, 14_000_000),
        "dark_elixir": StorageState(240_000, 240_000),
    }


def _synthetic_giga_tesla_gd():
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
    new_buildings = dict(gd.buildings)
    new_buildings["town_hall"] = replace(th, weapons=new_weapons)
    return replace(gd, buildings=new_buildings)


def test_wichtig1_running_wizard_tower_marks_level10_not_level8():
    rows = [
        {"name": "Wizard Tower", "target_level": 9, "count": 2, "in_progress": False},
        {
            "name": "Wizard Tower",
            "target_level": None,
            "count": 1,
            "time": "1d 10h",
            "in_progress": True,
        },
    ]
    scan = scan_menu(rows, town_hall=12, storages=_th12_storages(), builders=(4, 5))
    profile = scan.profile
    assert profile.buildings["wizard_tower"] == (11, 11, 10, 8, 8)
    assert len(profile.in_progress) == 1
    assert profile.in_progress[0].target_level == 11
    assert profile.in_progress[0].target_level_estimated is True
    assert "buildings.wizard_tower" in profile.estimated

    q = build_queue(
        profile,
        builders=5,
        loot_per_hour={"gold": 2_000_000, "elixir": 2_000_000, "dark_elixir": 20_000},
        start=datetime(2026, 12, 26, 12, 0),
    )
    wt_steps = [
        (it.index, it.from_level, it.to_level) for it in q.items if it.name == "wizard_tower"
    ]
    # Running L10->11 (idx 3) must NOT be planned again; both L8 towers (idx 1, 2) do 8->9->10->11.
    assert sorted((f, t) for _, f, t in wt_steps) == [
        (8, 9),
        (8, 9),
        (9, 10),
        (9, 10),
        (10, 11),
        (10, 11),
    ]
    assert all(idx in (1, 2) for idx, _, _ in wt_steps)


def test_wichtig1_running_wizard_tower_plus_new_row_keeps_0_to_1():
    rows = [
        {"name": "Wizard Tower", "target_level": "New", "count": 1, "in_progress": False},
        {
            "name": "Wizard Tower",
            "target_level": None,
            "count": 1,
            "time": "1d 10h",
            "in_progress": True,
        },
    ]
    scan = scan_menu(rows, town_hall=12, storages=_th12_storages(), builders=(4, 5))
    profile = scan.profile
    assert profile.buildings["wizard_tower"] == (11, 11, 11, 10)

    q = build_queue(
        profile,
        builders=5,
        loot_per_hour={"gold": 2_000_000, "elixir": 2_000_000, "dark_elixir": 20_000},
        start=datetime(2026, 12, 26, 12, 0),
    )
    wt_steps = [(it.from_level, it.to_level) for it in q.items if it.name == "wizard_tower"]
    # New tower goes 0->1..10->11 once; running L10->11 is NOT planned a second time.
    assert wt_steps == [(lvl, lvl + 1) for lvl in range(0, 11)]


def test_wichtig1_inferred_at_th_max_only_occupies_builder_and_unknown_never_picks_level0():
    # Case 1: In-progress target exceeds TH max (recognized level already TH max 11) ->
    # occupy builder only, do NOT mark a level-8 tower.
    scan = scan_menu(
        [{"name": "Wizard Tower", "target_level": 9, "count": 1, "in_progress": False}],
        town_hall=12,
        storages=_th12_storages(),
        builders=(4, 5),
    )
    prof_max_busy = replace(
        scan.profile,
        in_progress=(InProgressUpgrade("wizard_tower", "building", 36_000, target_level=12),),
    )
    start = datetime(2026, 12, 26, 12, 0)
    q1 = build_queue(
        prof_max_busy,
        builders=5,
        loot_per_hour={"gold": 2_000_000, "elixir": 2_000_000, "dark_elixir": 20_000},
        start=start,
    )
    assert q1.busy_until["1"] == start + timedelta(seconds=36_000)
    wt1 = [(it.from_level, it.to_level) for it in q1.items if it.name == "wizard_tower"]
    assert wt1 == [(8, 9), (9, 10), (10, 11)]

    # Case 2: No target_level known -> never pick unbuilt (L0) when a built tower exists,
    # and warn when multiple built levels make the choice ambiguous.
    prof_ambig = replace(
        scan.profile,
        buildings={**scan.profile.buildings, "wizard_tower": (11, 10, 8, 8)},
        in_progress=(InProgressUpgrade("wizard_tower", "building", 36_000, target_level=None),),
    )
    q2 = build_queue(
        prof_ambig,
        builders=5,
        loot_per_hour={"gold": 2_000_000, "elixir": 2_000_000, "dark_elixir": 20_000},
        start=start,
    )
    wt2 = [(it.from_level, it.to_level) for it in q2.items if it.name == "wizard_tower"]
    # Unbuilt 0->1 MUST NOT be skipped!
    assert (0, 1) in wt2
    assert any("eindeutig" in w.lower() for w in q2.warnings)


def test_wichtig2_grouped_healing_spell_scales_with_group_size():
    gd = load_game_data()
    layout = Layout(
        town_hall_level=12,
        mode="farm",
        placements=(Placement(entity_id="bomb_tower", instance=1, x=20, y=20, level=6),),
        walls=(),
    )
    enemy = EnemyBase(layout=layout, loot=LootAvailable())

    grouped_steps = (
        AttackStep(0.0, "archer", "troop", 40, (14, 21), "40 grouped archers"),
        AttackStep(0.0, "healing_spell", "spell", 1, (14, 21), "heal on archers"),
    )
    ungrouped_steps = tuple(
        AttackStep(0.0, "archer", "troop", 1, (14, 21), f"archer_{i}") for i in range(40)
    ) + (AttackStep(0.0, "healing_spell", "spell", 1, (14, 21), "heal on archers"),)

    res_grouped = simulate_attack(
        grouped_steps, enemy, attacker_levels={"archer": 1}, game_data=gd, max_time=60.0, dt=0.25
    )
    res_ungrouped = simulate_attack(
        ungrouped_steps, enemy, attacker_levels={"archer": 1}, game_data=gd, max_time=60.0, dt=0.25
    )
    assert res_ungrouped.destruction_percent == 100.0
    assert res_grouped.destruction_percent == 100.0
    assert res_grouped.stars == res_ungrouped.stars
    assert abs(res_grouped.duration_seconds - res_ungrouped.duration_seconds) <= 1.0


def test_klein_a_excess_in_progress_still_marked_and_default_builders_from_profile(
    tmp_path: Path, capsys
):
    scan = scan_menu(
        [{"name": "Cannon", "target_level": 16, "count": 3, "in_progress": False}],
        town_hall=12,
        storages=_th12_storages(),
        builders=(2, 6),
    )
    # 3 running upgrades, but only 2 builders passed -> 3rd cannon MUST still be marked busy.
    prof = replace(
        scan.profile,
        builders=BuildersState(free=3, total=6),
        in_progress=(
            InProgressUpgrade("cannon", "building", 10_000, target_level=16),
            InProgressUpgrade("cannon", "building", 20_000, target_level=16),
            InProgressUpgrade("cannon", "building", 30_000, target_level=16),
        ),
    )
    q = build_queue(
        prof,
        builders=2,
        loot_per_hour={"gold": 2_000_000, "elixir": 2_000_000, "dark_elixir": 20_000},
        start=datetime(2026, 12, 26, 12, 0),
    )
    cannon_15_16 = [it for it in q.items if it.name == "cannon" and it.from_level == 15]
    assert cannon_15_16 == []
    assert any("Mehr laufende Aufträge als Bauarbeiter" in w for w in q.warnings)

    # Default builders comes from profile.builders.total (6), not hardcoded 5.
    q_default = build_queue(
        prof,
        loot_per_hour={"gold": 2_000_000, "elixir": 2_000_000, "dark_elixir": 20_000},
        start=datetime(2026, 12, 26, 12, 0),
    )
    assert q_default.builders == 6

    prof_path = tmp_path / "prof6.json"
    prof_path.write_text(
        __import__("json").dumps(prof.to_dict()),
        encoding="utf-8",
    )
    rc = main(
        [
            "queue",
            str(prof_path),
            "--loot-per-hour",
            "gold=2000000,elixir=2000000,dark=20000",
            "--start",
            "2026-12-26 12:00",
            "--json",
        ]
    )
    assert rc == 0
    payload = __import__("json").loads(capsys.readouterr().out)
    assert payload["builders"] == 6


def test_klein_b_running_town_hall_without_time_or_target_occupies_builder():
    gd = load_game_data()
    th13_time = gd.buildings["town_hall"].get_level(13).build_time_seconds
    scan = scan_menu([], town_hall=12, storages=_th12_storages(), builders=(4, 5))
    prof = replace(
        scan.profile,
        in_progress=(
            InProgressUpgrade("town_hall", "building", remaining_s=None, target_level=None),
        ),
    )
    start = datetime(2026, 12, 26, 12, 0)
    q = build_queue(
        prof,
        builders=5,
        loot_per_hour={"gold": 2_000_000, "elixir": 2_000_000, "dark_elixir": 20_000},
        start=start,
    )
    assert q.busy_until["1"] == start + timedelta(seconds=th13_time)
    assert any("town_hall" in w for w in q.warnings)


def test_klein_c_duplicate_plan_names_report_error_and_check_all_plans(tmp_path: Path):
    toml_txt = """
name = "dup"
edges = ["sw"]

[[step]]
unit = "pekka"
action = "deploy"
points = [1]

[[plan]]
name = "dup"
when = ["dragon"]

  [[plan.step]]
  unit = "dragon"
  action = "deploy"
  points = [1]

[[plan]]
name = "same"
when = ["balloon"]

  [[plan.step]]
  unit = "balloon"
  action = "deploy"
  points = [1]

[[plan]]
name = "same"
when = ["wizard"]

  [[plan.step]]
  unit = "wizard"
  action = "deploy"
  points = [1]
"""
    p = tmp_path / "dup.toml"
    p.write_text(toml_txt, encoding="utf-8")
    report = check_plan_file(p, th=12)
    assert report.ok is False
    # All 4 plans must be checked (none silently overwritten).
    assert len(report.plans) == 4
    dup_errors = [i for pl in report.plans for i in pl.issues if i.code == "duplicate_plan_name"]
    assert len(dup_errors) >= 2


def test_klein_d_bot_limits_each_points_spells_left_and_missing_plan_name(tmp_path: Path):
    toml_txt = """
edges = ["sw"]

[[step]]
unit = "dragon"
action = "deploy"
points = [0, 41]
each = 21

[[step]]
unit = "balloon"
action = "deploy"
points = [1]
each = 0

[[step]]
action = "spells_left"
points = [1]
each = 2

[[plan]]
when = ["pekka"]

  [[plan.step]]
  unit = "pekka"
  action = "deploy"
  points = [1]
"""
    p = tmp_path / "limits.toml"
    p.write_text(toml_txt, encoding="utf-8")
    report = check_plan_file(p, th=12)
    assert report.ok is False
    codes = {i.code for pl in report.plans for i in pl.issues if i.severity == "error"}
    assert "invalid_points" in codes
    assert "invalid_each" in codes
    assert "spells_left_has_each" in codes
    assert "missing_plan_name" in codes


def test_klein_e_validate_state_accepts_town_hall_weapon_and_validates_limits():
    gd_multi = _synthetic_giga_tesla_gd()
    th12_lims = gd_multi.town_hall_limits[12].buildings
    maxed = [
        BuildingInstance(bid, lim.max_level, f"{bid}_{i}")
        for bid, lim in th12_lims.items()
        if bid not in ("town_hall", "wall") and lim.max_count > 0
        for i in range(lim.max_count)
    ]
    maxed.append(BuildingInstance("giga_tesla", 2, "gt_1"))
    state = VillageState(
        town_hall_level=12,
        buildings=tuple(maxed),
        gold=10_000_000,
        elixir=10_000_000,
        gold_capacity=14_000_000,
        elixir_capacity=14_000_000,
        free_builders=2,
        dark_elixir=100_000,
        dark_elixir_capacity=240_000,
    )
    busy, new_builds = validate_state(state, gd_multi)
    assert busy == set()
    assert new_builds == {}

    choices = plan_upgrades(state, gd_multi)
    assert any(c.building_type == "giga_tesla" and c.target_level == 3 for c in choices)

    # Active upgrade on giga_tesla also validates cleanly.
    state_active = replace(
        state,
        active_upgrades=(ActiveUpgrade("giga_tesla", target_level=3, remaining_seconds=3600),),
    )
    busy2, _ = validate_state(state_active, gd_multi)
    assert busy2 == {len(maxed) - 1}

    # Invalid weapon level (> 5) or wrong TH weapon is rejected.
    bad_lvl = replace(state, buildings=(BuildingInstance("giga_tesla", 6, "gt_1"),))
    with pytest.raises(ValueError, match="giga_tesla"):
        validate_state(bad_lvl, gd_multi)

    wrong_th = replace(
        state, town_hall_level=11, buildings=(BuildingInstance("giga_tesla", 2, "gt_1"),)
    )
    with pytest.raises(ValueError, match="giga_tesla"):
        validate_state(wrong_th, gd_multi)


def test_klein_f_notice_lists_army_meta_sources_outside_cc_by_sa():
    notice = (REPO_ROOT / "NOTICE").read_text(encoding="utf-8")
    for domain in (
        "trophycoach.com",
        "clashguideswithdusk.net",
        "blueprintcoc.com",
        "clash.ninja",
    ):
        assert domain in notice
    # Must explicitly separate community sources from CC BY-SA.
    cc_idx = notice.index("CC BY-SA")
    trophy_idx = notice.index("trophycoach.com")
    assert trophy_idx > cc_idx
    section_after_cc = notice[cc_idx:]
    assert "not" in section_after_cc.lower() or "nicht" in section_after_cc.lower()
