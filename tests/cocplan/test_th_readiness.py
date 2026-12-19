"""Tests for cocplan.th_readiness and CLI `python -m cocplan th-ready`."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from cocdata import load_game_data
from cocplan.account import (
    AccountProfile,
    BuildersState,
    HeroState,
    StorageState,
    load_account_profile,
)
from cocplan.cli import main
from cocplan.menu_scan import profile_from_menu
from cocplan.th_readiness import format_readiness_de, lpt_schedule_makespan, th_readiness

MENU_TH12_PATH = Path(__file__).resolve().parent / "data" / "menu_th12_en.json"


def _maxed_th12_profile(*, walls: dict[int, int] | None = None, include_deco: bool = False):
    gd = load_game_data()
    th12 = gd.town_hall_limits[12]
    deco = {"helper_hut", "guardian_shrine", "bobs_hut"}
    buildings: dict[str, tuple[int, ...]] = {}
    for bid, lim in th12.buildings.items():
        if bid in ("town_hall", "wall") or lim.max_count == 0:
            continue
        if bid in deco and not include_deco:
            continue
        buildings[bid] = (lim.max_level,) * lim.max_count
    traps = {
        tid: (lim.max_level,) * lim.max_count
        for tid, lim in th12.traps.items()
        if lim.max_count > 0
    }
    heroes = {
        hid: HeroState(lim.max_level, "ready")
        for hid, lim in th12.heroes.items()
        if lim.max_count > 0
    }
    max_lab = th12.buildings["laboratory"].max_level
    troops = {
        "dragon": max(
            lv.level for lv in gd.troops["dragon"].levels if lv.laboratory_required <= max_lab
        ),
        "balloon": max(
            lv.level for lv in gd.troops["balloon"].levels if lv.laboratory_required <= max_lab
        ),
    }
    wall_lim = th12.buildings["wall"]
    wall_map = {wall_lim.max_level: wall_lim.max_count} if walls is None else walls
    return AccountProfile(
        town_hall_level=12,
        buildings=buildings,
        traps=traps,
        walls=wall_map,
        heroes=heroes,
        troops=troops,
        spells={},
        siege_machines={},
        storages={
            "gold": StorageState(14_000_000, 14_000_000),
            "elixir": StorageState(14_000_000, 14_000_000),
            "dark_elixir": StorageState(240_000, 240_000),
        },
        builders=BuildersState(free=5, total=5),
    )


def test_th12_example_and_real_menu_scan_readiness():
    # 1. Real TH12 menu scan via menu_scan.profile_from_menu
    fixture = json.loads(MENU_TH12_PATH.read_text(encoding="utf-8"))
    scanned = profile_from_menu(
        fixture["rows"],
        town_hall=fixture["town_hall"],
        storages=fixture["storages"],
        builders=fixture["builders"],
    )
    r_scan = th_readiness(
        scanned,
        loot_per_hour={"gold": 1_000_000, "elixir": 1_000_000, "dark_elixir": 10_000},
    )
    assert r_scan.current_th == 12
    assert r_scan.next_th == 13
    assert r_scan.ready is False
    assert r_scan.only_walls_remaining is False
    assert r_scan.verdict == "Rathaus 13: noch nicht"
    assert len(r_scan.top_blockers) == 3

    # Squad Barracks must appear separately as required placement for TH13
    assert [p.entity_id for p in r_scan.required_placements] == ["squad_barracks"]
    assert r_scan.wall_cost > 0
    assert r_scan.costs["gold"] > 0 and r_scan.costs["elixir"] > 0
    assert r_scan.costs["dark_elixir"] > 0
    assert r_scan.total_builder_time_seconds > r_scan.builder_wall_clock_seconds > 0
    assert r_scan.farm_hours is not None and r_scan.farm_hours["walls"] is not None

    # All 7 categories present; Labor marked n/a on standalone menu scan (not invented)
    cats = {c.category: c for c in r_scan.categories}
    assert set(cats) == {
        "Verteidigung",
        "Fallen",
        "Ressourcen",
        "Armee",
        "Helden",
        "Labor",
        "Mauern",
    }
    assert cats["Labor"].percent is None
    assert cats["Ressourcen"].percent == 100.0
    assert cats["Mauern"].percent is not None and 70.0 < cats["Mauern"].percent < 90.0

    # 2. example_th12.json (includes Labor data!)
    ex = load_account_profile("example_th12.json")
    r_ex = th_readiness(ex)
    assert r_ex.ready is False
    assert r_ex.lab_scanned is True
    assert r_ex.total_lab_time_seconds > 0
    ex_cats = {c.category: c for c in r_ex.categories}
    assert ex_cats["Labor"].percent is not None


def test_all_max_except_deco_is_ready():
    maxed = _maxed_th12_profile(include_deco=False)
    r = th_readiness(maxed)

    assert r.ready is True
    assert r.only_walls_remaining is False
    assert r.verdict == "Rathaus 13: bereit"
    assert r.missing_items == ()
    assert r.required_placements == ()
    assert r.costs == {"gold": 0, "elixir": 0, "dark_elixir": 0}
    assert r.wall_cost == 0
    assert r.total_builder_time_seconds == 0
    assert r.total_lab_time_seconds == 0
    assert r.estimated_days == 0.0
    assert all(c.percent == 100.0 for c in r.categories)


def test_only_walls_missing_is_not_ready_with_only_walls_hint():
    almost = _maxed_th12_profile(walls={12: 50, 13: 250})
    r = th_readiness(almost)

    assert r.ready is False
    assert r.only_walls_remaining is True
    assert "Rathaus 13: noch nicht" in r.verdict
    assert "nur Mauern" in r.verdict
    assert r.costs == {"gold": 0, "elixir": 0, "dark_elixir": 0}
    assert r.wall_cost > 0
    assert r.total_builder_time_seconds == 0
    assert len(r.missing_items) == 1
    assert r.missing_items[0].entity_id == "wall"


def test_th_readiness_is_deterministic_and_cli_works_with_log_and_json(tmp_path: Path, capsys):
    # Determinism check
    ex = load_account_profile("example_th12.json")
    a = th_readiness(ex)
    b = th_readiness(ex)
    assert a == b
    assert a.to_json() == b.to_json()
    assert format_readiness_de(a) == format_readiness_de(b)
    assert lpt_schedule_makespan([100, 100, 50, 50], workers=2) == 150

    # Synthetic log supplies loot_per_hour via --log
    log = tmp_path / "cocbot.log"
    log.write_text(
        "\n".join(
            [
                "2026-12-18 08:00:00,000 INFO cocbot.attack: event=attack_start",
                "2026-12-18 09:00:00,000 INFO cocbot.attack: event=attack_result "
                "stars=3 percent=100 gold=1200000 elixir=900000 dark_elixir=9000",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    rc_text = main(["th-ready", str(MENU_TH12_PATH), "--log", str(log)])
    assert rc_text == 0
    out = capsys.readouterr().out
    assert "Rathaus 13: noch nicht" in out
    assert "Squad Barracks" in out
    assert "muss vorher platziert werden" in out
    assert "Farm-Stunden:" in out

    rc_json = main(
        ["th-ready", "example_th12.json", "--loot-per-hour", "800000,800000,8000", "--json"]
    )
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["current_th"] == 12
    assert payload["ready"] is False
    assert payload["loot_per_hour"]["gold"] == 800_000.0

    with pytest.raises(ValueError, match="builders"):
        th_readiness(replace(ex), builders=0)
