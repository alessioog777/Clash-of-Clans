"""Tests for cocplan.build_queue and CLI `python -m cocplan queue`."""

import json
from datetime import datetime
from pathlib import Path

from cocdata import load_game_data
from cocplan.account import AccountProfile, BuildersState, HeroState, StorageState
from cocplan.build_queue import QUEUE_SCHEMA_VERSION, build_queue, format_queue_de
from cocplan.cli import main
from cocplan.menu_scan import profile_from_menu

MENU_TH12_PATH = Path(__file__).resolve().parent / "data" / "menu_th12_en.json"


def _load_menu_th12_profile() -> AccountProfile:
    fixture = json.loads(MENU_TH12_PATH.read_text(encoding="utf-8"))
    return profile_from_menu(
        fixture["rows"],
        town_hall=fixture["town_hall"],
        storages=fixture["storages"],
        builders=fixture["builders"],
    )


def _maxed_th12_profile() -> AccountProfile:
    gd = load_game_data()
    th12 = gd.town_hall_limits[12]
    deco = {"helper_hut", "guardian_shrine", "bobs_hut"}
    buildings = {
        bid: (lim.max_level,) * lim.max_count
        for bid, lim in th12.buildings.items()
        if bid not in ("town_hall", "wall") and bid not in deco and lim.max_count > 0
    }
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
    wall_lim = th12.buildings["wall"]
    return AccountProfile(
        town_hall_level=12,
        buildings=buildings,
        traps=traps,
        walls={wall_lim.max_level: wall_lim.max_count},
        heroes=heroes,
        troops={},
        spells={},
        siege_machines={},
        storages={
            "gold": StorageState(14_000_000, 14_000_000),
            "elixir": StorageState(14_000_000, 14_000_000),
            "dark_elixir": StorageState(240_000, 240_000),
        },
        builders=BuildersState(free=5, total=5),
    )


def test_menu_th12_squad_barracks_first_single_hero_and_stock_invariants():
    profile = _load_menu_th12_profile()
    start_dt = datetime(2026, 12, 19, 16, 0)
    lph = {"gold": 800_000.0, "elixir": 800_000.0, "dark_elixir": 8_000.0}
    start_stock = {"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 240_000}
    caps = {"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 240_000}

    q = build_queue(
        profile,
        builders=5,
        loot_per_hour=lph,
        start=start_dt,
        stock=start_stock,
        cap=caps,
    )

    assert q.stalled is False
    assert q.ready_at is not None and q.ready_at > start_dt
    assert len(q.items) > 0

    # Rule 1: Squad Barracks placement (0->1) is strictly the very first item!
    first = q.items[0]
    assert first.order == 1
    assert first.name == "squad_barracks"
    assert first.kind == "building"
    assert first.index == 1
    assert first.from_level == 0 and first.to_level == 1
    assert first.price == 1_700_000 and first.resource == "elixir"
    assert first.duration_s == 172_800
    assert first.reason == "required for town hall 13"

    # Rule 6: No walls appear in items; overflow goes into wall_budget
    assert all(it.name != "wall" for it in q.items)
    assert q.wall_budget["gold"] > 0 and q.wall_budget["elixir"] > 0

    # Rule 2: Never two heroes upgrading at the same time (zero overlapping intervals!)
    hero_items = [it for it in q.items if it.kind == "hero"]
    assert len(hero_items) > 1
    hero_items.sort(key=lambda it: (it.start, it.end))
    for prev, curr in zip(hero_items, hero_items[1:], strict=False):
        assert prev.end <= curr.start, f"Overlapping heroes: {prev} vs {curr}"

    # Rule 4: Replay resource simulation step-by-step: stock NEVER < 0 and NEVER > cap!
    sim_stock = {k: float(v) for k, v in start_stock.items()}
    prev_t = start_dt
    for it in q.items:
        dt_h = (it.start - prev_t).total_seconds() / 3_600.0
        assert dt_h >= -1e-9
        for r in ("gold", "elixir", "dark_elixir"):
            sim_stock[r] = min(float(caps[r]), sim_stock[r] + lph[r] * dt_h)
            assert 0.0 <= sim_stock[r] <= float(caps[r]) + 1e-6
        if it.resource in sim_stock:
            sim_stock[it.resource] -= it.price
            assert sim_stock[it.resource] >= -1e-3, f"Negative stock on {it}: {sim_stock}"
        prev_t = it.start


def test_zero_loot_and_empty_stock_stalls_cleanly_without_infinite_loop():
    profile = _load_menu_th12_profile()
    start_dt = datetime(2026, 12, 19, 16, 0)
    q = build_queue(
        profile,
        builders=5,
        loot_per_hour={"gold": 0, "elixir": 0, "dark_elixir": 0},
        start=start_dt,
        stock={"gold": 0, "elixir": 0, "dark_elixir": 0},
    )

    assert q.items == ()
    assert q.stalled is True
    assert q.ready_at is None
    assert q.unscheduled_count > 0
    assert q.stalled_reason is not None
    txt = format_queue_de(q)
    assert "ABGEBROCHEN" in txt
    assert "Keine Beute" in txt


def test_already_maxed_profile_returns_empty_list_and_ready():
    maxed = _maxed_th12_profile()
    start_dt = datetime(2026, 12, 19, 16, 0)
    q = build_queue(maxed, builders=5, start=start_dt)

    assert q.items == ()
    assert q.stalled is False
    assert q.ready_at == start_dt
    assert q.wall_budget == {"gold": 0, "elixir": 0}
    txt = format_queue_de(q)
    assert "Rathaus 13: bereit" in txt


def test_build_queue_is_deterministic_and_matches_exact_json_schema():
    profile = _load_menu_th12_profile()
    start_dt = datetime(2026, 12, 19, 16, 0)
    lph = {"gold": 1_000_000, "elixir": 1_000_000, "dark_elixir": 12_000}

    q1 = build_queue(profile, builders=5, loot_per_hour=lph, start=start_dt)
    q2 = build_queue(profile, builders=5, loot_per_hour=lph, start=start_dt)
    assert q1 == q2
    assert q1.to_json() == q2.to_json()
    assert format_queue_de(q1) == format_queue_de(q2)

    payload = json.loads(q1.to_json())
    assert set(payload.keys()) == {
        "schema",
        "town_hall",
        "target_town_hall",
        "builders",
        "start",
        "ready_at",
        "wall_budget",
        "items",
    }
    assert payload["schema"] == QUEUE_SCHEMA_VERSION == "cocplan.queue/1"
    assert payload["town_hall"] == 12
    assert payload["target_town_hall"] == 13
    assert payload["builders"] == 5
    assert payload["start"] == "2026-12-19T16:00"
    assert set(payload["wall_budget"].keys()) == {"gold", "elixir"}

    item0 = payload["items"][0]
    assert set(item0.keys()) == {
        "order",
        "builder",
        "name",
        "kind",
        "index",
        "from_level",
        "to_level",
        "resource",
        "price",
        "duration_s",
        "start",
        "end",
        "wait_s",
        "reason",
    }
    assert item0["name"] == "squad_barracks"
    assert item0["kind"] == "building"
    assert item0["order"] == 1 and item0["index"] == 1


def test_cli_queue_with_log_and_json_and_text(tmp_path: Path, capsys):
    # Synthetic log with 2h total span, 1h idle gap -> 1h active -> active loot/h = 2M / 1.5M / 15k
    log = tmp_path / "cocbot.log"
    log.write_text(
        "\n".join(
            [
                "2026-12-19 08:00:00,000 INFO cocbot.attack: event=attack_result "
                "stars=3 percent=100 gold=1000000 elixir=750000 dark_elixir=7500",
                "2026-12-19 08:10:00,000 INFO cocbot.supervisor: event=collect_pass taps=1",
                "2026-12-19 08:20:00,000 INFO cocbot.attack: event=attack_result "
                "stars=3 percent=100 gold=1000000 elixir=750000 dark_elixir=7500",
                "2026-12-19 08:30:00,000 INFO cocbot.supervisor: event=collect_pass taps=2",
                "2026-12-19 09:30:00,000 INFO cocbot.supervisor: event=collect_pass taps=2",
                "2026-12-19 09:45:00,000 INFO cocbot.supervisor: event=collect_pass taps=2",
                "2026-12-19 10:00:00,000 INFO cocbot.supervisor: event=collect_pass taps=2",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    rc_json = main(
        [
            "queue",
            str(MENU_TH12_PATH),
            "--log",
            str(log),
            "--start",
            "2026-12-19 16:00",
            "--stock",
            "gold=500000,elixir=500000,dark=10000",
            "--cap",
            "gold=14000000,elixir=14000000,dark=240000",
            "--json",
        ]
    )
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == "cocplan.queue/1"
    # With 500k starting Elixir and Squad Barracks costing 1.7M at 1.5M/h (active),
    # Squad Barracks is the very first Elixir upgrade and waits 2880s (48 min).
    elixir_items = [it for it in payload["items"] if it["resource"] == "elixir"]
    assert elixir_items[0]["name"] == "squad_barracks"
    assert elixir_items[0]["from_level"] == 0 and elixir_items[0]["to_level"] == 1
    assert elixir_items[0]["wait_s"] == 2880
    assert payload["ready_at"] is not None

    rc_txt = main(
        [
            "queue",
            str(MENU_TH12_PATH),
            "--loot-per-hour",
            "gold=800000,elixir=800000,dark=8000",
            "--start",
            "2026-12-19 16:00",
        ]
    )
    assert rc_txt == 0
    out = capsys.readouterr().out
    assert "Bauplan bis Rathaus 13" in out
    assert "für Mauern frei:" in out
    assert "Rathaus 13 bereit am" in out


def test_fallback_priority_order_and_cap_blocked_stall():
    from cocplan.build_queue import _priority_key, _SimInstance

    gd = load_game_data()
    empty_pr37: dict[str, tuple[int, int, str]] = {}
    sample = [
        _SimInstance("gold_mine", "building", 1, 10, 15, False),
        _SimInstance("bomb", "trap", 1, 5, 8, False),
        _SimInstance("barracks", "building", 1, 10, 14, False),
        _SimInstance("cannon", "building", 1, 14, 17, False),
        _SimInstance("wizard_tower", "building", 1, 10, 11, False),
    ]
    ordered = [
        inst.name for inst in sorted(sample, key=lambda i: _priority_key(i, 13, empty_pr37, gd)[0])
    ]
    assert ordered == ["wizard_tower", "cannon", "barracks", "bomb", "gold_mine"]

    # Cap smaller than every remaining upgrade stalls cleanly with cap reason.
    profile = _load_menu_th12_profile()
    q_cap = build_queue(
        profile,
        builders=5,
        loot_per_hour={"gold": 1_000_000, "elixir": 1_000_000, "dark_elixir": 10_000},
        start=datetime(2026, 12, 19, 16, 0),
        stock={"gold": 100, "elixir": 100, "dark_elixir": 100},
        cap={"gold": 1_000, "elixir": 1_000, "dark_elixir": 100},
    )
    assert q_cap.stalled is True
    assert q_cap.items == ()
    assert q_cap.stalled_reason is not None and "Lagergrenze" in q_cap.stalled_reason
