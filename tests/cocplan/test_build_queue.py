"""Tests for cocplan.build_queue and CLI `python -m cocplan queue`."""

import json
from datetime import datetime, timedelta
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
from cocplan.build_queue import (
    QUEUE_SCHEMA_V1,
    QUEUE_SCHEMA_VERSION,
    build_queue,
    format_queue_de,
    load_queue_json,
)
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
    # menu_th12_en.json has 50% event prices -> Squad Barracks L0->1 uses scanned 850_000,
    # while L1->2 (not in menu) uses normal cocdata price 3_000_000, and warning is emitted!
    first = q.items[0]
    assert first.order == 1
    assert first.name == "squad_barracks"
    assert first.kind == "building"
    assert first.index == 1
    assert first.from_level == 0 and first.to_level == 1
    assert first.price == 850_000 and first.resource == "elixir"
    assert first.duration_s == 172_800
    assert first.reason == "required for town hall 13"
    assert "Rabatt erkannt: 50 %" in q.warnings
    sb_l2 = next(it for it in q.items if it.name == "squad_barracks" and it.to_level == 2)
    assert sb_l2.price == 3_000_000
    at_l15 = next(it for it in q.items if it.name == "archer_tower" and it.to_level == 15)
    at_l16 = next(it for it in q.items if it.name == "archer_tower" and it.to_level == 16)
    assert at_l15.price == 650_000
    assert at_l16.price == 1_600_000
    gw_l34 = next(it for it in q.items if it.name == "grand_warden" and it.to_level == 34)
    assert gw_l34.price == 3_700_000

    # Rule 6: No walls appear in items; overflow goes into wall_budget
    assert all(it.name != "wall" for it in q.items)
    assert q.wall_budget["gold"] > 0 and q.wall_budget["elixir"] > 0

    # Rule 2: Never two heroes upgrading at the same time (including initial Archer Queen 2d 22h!)
    aq_end = start_dt + timedelta(days=2, hours=22)
    assert profile.heroes["archer_queen"].remaining_s == 2 * 86_400 + 22 * 3_600
    assert q.busy_until["1"] == aq_end
    assert q.busy_until["2"] is None
    hero_items = [it for it in q.items if it.kind == "hero"]
    assert len(hero_items) > 1
    hero_items.sort(key=lambda it: (it.start, it.end))
    assert hero_items[0].start >= aq_end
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
        "busy_until",
        "warnings",
        "items",
    }
    assert payload["schema"] == QUEUE_SCHEMA_VERSION == "cocplan.queue/2"
    assert payload["town_hall"] == 12
    assert payload["target_town_hall"] == 13
    assert payload["builders"] == 5
    assert payload["start"] == "2026-12-19T16:00"
    assert set(payload["wall_budget"].keys()) == {"gold", "elixir"}
    assert payload["busy_until"]["1"] == "2026-12-22T14:00"
    assert payload["busy_until"]["2"] is None
    assert payload["warnings"] == ["Rabatt erkannt: 50 %"]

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
    assert payload["schema"] == "cocplan.queue/2"
    # B1 is busy with Archer Queen (2d 22h). Squad Barracks L0->1 costs scanned 850k Elixir:
    # at 500k starting stock and 1.5M/h active Elixir, 350k takes 840s (14 min) -> starts at 16:14!
    assert payload["busy_until"]["1"] == "2026-12-22T14:00"
    assert "Rabatt erkannt: 50 %" in payload["warnings"]
    elixir_items = [it for it in payload["items"] if it["resource"] == "elixir"]
    assert elixir_items[0]["name"] == "squad_barracks"
    assert elixir_items[0]["from_level"] == 0 and elixir_items[0]["to_level"] == 1
    assert elixir_items[0]["price"] == 850_000
    assert elixir_items[0]["wait_s"] == 840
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


def test_unknown_remaining_time_warns_and_busy_cli_flag_overrides(capsys):
    # example_th12.json has archer_queen upgrading without remaining_s -> treated as busy + warning
    profile = load_account_profile("example_th12.json")
    start_dt = datetime(2026, 12, 19, 16, 0)
    q_warn = build_queue(
        profile,
        builders=5,
        loot_per_hour={"gold": 1_000_000, "elixir": 1_000_000, "dark_elixir": 10_000},
        start=start_dt,
    )
    assert any("archer_queen" in w for w in q_warn.warnings)
    assert q_warn.busy_until["1"] is not None and q_warn.busy_until["1"] > start_dt
    assert not any(
        it.name == "archer_queen" and it.from_level == 49 and it.to_level == 50
        for it in q_warn.items
    )
    assert "Hinweise:" in format_queue_de(q_warn)
    assert json.loads(q_warn.to_json())["warnings"] == list(q_warn.warnings)

    # CLI --busy can be passed multiple times to specify manual remaining durations
    rc = main(
        [
            "queue",
            "example_th12.json",
            "--loot-per-hour",
            "gold=1000000,elixir=1000000,dark=10000",
            "--start",
            "2026-12-19 16:00",
            "--busy",
            "archer_queen=2d22h",
            "--busy",
            "cannon=12h",
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["busy_until"]["1"] == "2026-12-22T14:00"
    assert payload["busy_until"]["2"] == "2026-12-20T04:00"
    assert payload["busy_until"]["3"] is None
    assert not any("archer_queen" in w for w in payload["warnings"])
    assert any("cannon" in w and "eindeutig" in w for w in payload["warnings"])
    # No hero starts before archer_queen finishes at 2026-12-22T14:00
    hero_starts = [it["start"] for it in payload["items"] if it["kind"] == "hero"]
    assert all(ts >= "2026-12-22T14:00" for ts in hero_starts)


def test_storage_upgrade_raises_capacity_and_unblocks_expensive_upgrade():
    maxed = _maxed_th12_profile()
    # Lower 1 Gold Storage to L10 (cap 850k -> L11 adds +900k = 1.75M) and 1 Cannon to L16
    # (L16->L17 costs 1.8M Gold). Start with cap=1.2M Gold so Cannon cannot fit before storage!
    buildings = dict(maxed.buildings)
    buildings["gold_storage"] = (13, 13, 13, 10)
    buildings["cannon"] = (17, 17, 17, 17, 17, 17, 16)
    profile = AccountProfile(
        town_hall_level=maxed.town_hall_level,
        buildings=buildings,
        traps=maxed.traps,
        walls=maxed.walls,
        heroes=maxed.heroes,
        troops={},
        spells={},
        siege_machines={},
        storages={
            "gold": StorageState(1_000_000, 1_200_000),
            "elixir": StorageState(5_000_000, 14_000_000),
            "dark_elixir": StorageState(100_000, 240_000),
        },
        builders=BuildersState(free=5, total=5),
    )

    start_dt = datetime(2026, 12, 19, 16, 0)
    q = build_queue(
        profile,
        builders=5,
        loot_per_hour={"gold": 1_000_000, "elixir": 1_000_000, "dark_elixir": 10_000},
        start=start_dt,
    )

    assert q.stalled is False
    assert q.ready_at is not None
    storage_l11 = next(
        it
        for it in q.items
        if it.name == "gold_storage" and it.from_level == 10 and it.to_level == 11
    )
    cannon_l17 = next(it for it in q.items if it.name == "cannon" and it.to_level == 17)
    # Cannon L17 (1.8M Gold) cannot start until Gold Storage L11 finishes and raises cap to 2.1M!
    assert cannon_l17.start >= storage_l11.end


def test_load_queue_json_supports_both_v1_and_v2():
    profile = _load_menu_th12_profile()
    start_dt = datetime(2026, 12, 19, 16, 0)
    q = build_queue(
        profile,
        builders=5,
        loot_per_hour={"gold": 1_000_000, "elixir": 1_000_000, "dark_elixir": 10_000},
        start=start_dt,
    )

    # Load v2
    raw_v2 = json.loads(q.to_json())
    assert raw_v2["schema"] == QUEUE_SCHEMA_VERSION == "cocplan.queue/2"
    loaded_v2 = load_queue_json(q.to_json())
    assert loaded_v2.town_hall == 12
    assert loaded_v2.busy_until["1"] == datetime(2026, 12, 22, 14, 0)
    assert loaded_v2.warnings == ("Rabatt erkannt: 50 %",)
    assert len(loaded_v2.items) == len(q.items)

    # Load v1 (no busy_until, no warnings)
    raw_v1 = {k: v for k, v in raw_v2.items() if k not in ("busy_until", "warnings")}
    raw_v1["schema"] = QUEUE_SCHEMA_V1
    loaded_v1 = load_queue_json(json.dumps(raw_v1))
    assert loaded_v1.town_hall == 12
    assert loaded_v1.warnings == ()
    assert all(v is None for v in loaded_v1.busy_until.values())
    assert len(loaded_v1.items) == len(q.items)

    with pytest.raises(ValueError, match="schema"):
        load_queue_json({**raw_v2, "schema": "cocplan.queue/99"})


def test_cli_queue_without_loot_exits_2_and_stock_only_plans_affordable(capsys):
    # Neither --log nor --loot-per-hour nor --stock -> clear error and exit code 2
    rc = main(["queue", str(MENU_TH12_PATH)])
    assert rc == 2
    captured = capsys.readouterr()
    assert (
        "Beute pro Stunde fehlt: --log logs/cocbot.log oder --loot-per-hour GOLD,ELIXIER,DE angeben"
    ) in captured.err

    # With --stock alone (no loot/h): plans only what stock pays and states remainder needs loot/h
    rc_stock = main(
        [
            "queue",
            str(MENU_TH12_PATH),
            "--start",
            "2026-12-19 16:00",
            "--stock",
            "gold=1500000,elixir=900000,dark=0",
        ]
    )
    assert rc_stock == 0
    out_stock = capsys.readouterr().out
    assert "Squad Barracks #1 L0->1" in out_stock
    assert "850 000 Elixier" in out_stock
    assert "Rest braucht Beute pro Stunde" in out_stock
    assert "Rabatt erkannt: 50 %" in out_stock
