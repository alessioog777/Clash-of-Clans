"""Tests for cocplan.daily_report* and CLI `python -m cocplan report`."""

import json
from pathlib import Path

import pytest

from cocplan.cli import main
from cocplan.daily_report import (
    KNOWN_EVENTS,
    analyze_log_lines,
    discover_log_files,
    format_daily_report_de,
    parse_kv_fields,
    parse_log_line,
    report_by_day_from_logs,
    report_from_file,
    report_from_logs,
)

# Synthetic rotated log #1 (older day: 2026-12-17, built strictly from real event formats)
ROTATED_DAY1_LOG = (
    "\n".join(
        [
            "2026-12-17 19:00:00,000 INFO cocbot.supervisor: event=resources "
            "gold=10000000 elixir=10000000 dark_elixir=200000 gems=2524",
            "2026-12-17 19:05:00,000 INFO cocbot.supervisor: event=collect_pass taps=2",
            "2026-12-17 19:10:00,000 INFO cocbot.scout: event=scout_enemy "
            "number=1 accepted=False gold=601677 elixir=601425 dark_elixir=4633",
            "2026-12-17 19:10:20,000 INFO cocbot.scout: event=scout_enemy "
            "number=2 accepted=True gold=1305102 elixir=877910 dark_elixir=4339",
            "2026-12-17 19:10:25,000 INFO cocbot.attack: event=attack_start",
            "2026-12-17 19:13:00,000 INFO cocbot.attack: event=attack_result "
            "stars=3 percent=100 gold=1305102 elixir=877910 dark_elixir=4339",
            "2026-12-17 19:13:02,000 INFO cocbot.attack: event=attack_end "
            "status=done committed=True deployed=20 wasted=0 home=True reason=-",
            "2026-12-17 19:13:03,000 INFO cocbot.farm: event=farm_attack_end "
            "status=done home=True reason=-",
            "2026-12-17 19:14:00,000 INFO cocbot.supervisor: event=resources "
            "gold=11305102 elixir=10877910 dark_elixir=204339 gems=2524",
            "2026-12-17 19:15:00,000 INFO cocbot.upgrade: event=upgrade_paid "
            "price=250000 gold=11055102",
            "2026-12-17 19:15:05,000 INFO cocbot.upgrade: event=upgrade_end "
            "status=done resource=gold price=250000 spent=250000 wall=w3 taps=8 reason=-",
            "2026-12-17 19:15:10,000 INFO cocbot.upgrade: event=upgrade_end "
            "status=skipped resource=gold price=- spent=0 wall=w1 taps=8 "
            'reason="wall w1 needs a higher town hall"',
            "2026-12-17 19:40:00,000 WARNING cocbot.upgrade: event=upgrade_stuck "
            'why="the screen is disconnected, not the village"',
            "2026-12-17 19:59:31,610 WARNING cocbot.supervisor: event=escalation "
            "symptom=stuck_screen duration_s=121.8 action=restart_game "
            "game_restarts=1/3 emulator_restarts=0/2",
            "2026-12-17 19:59:42,901 INFO cocbot.supervisor: event=recovered "
            "action=restart_game took_s=11.3",
            "2026-12-17 20:00:00,000 INFO cocbot.supervisor: event=counters_reset",
        ]
    )
    + "\n"
)

# Synthetic active log (newer day: 2026-12-18)
ACTIVE_DAY2_LOG = (
    "\n".join(
        [
            "2026-12-18 08:00:00,000 INFO cocbot.supervisor: event=screen "
            "screen=disconnected score=1.0",
            "2026-12-18 08:00:07,795 INFO cocbot.farm: event=farm_wait why=settling",
            "2026-12-18 08:05:00,000 INFO cocbot.supervisor: event=resources "
            "gold=14000000 elixir=14000000 dark_elixir=233900 gems=2524",
            "2026-12-18 08:06:00,000 INFO cocbot.upgrade: event=menu_paid "
            "resource=gold price=500000 builders=3 gold=13500000",
            "2026-12-18 08:06:05,000 INFO cocbot.upgrade: event=menu_end "
            "status=done item=cannon price=500000 spent=500000 taps=9 reason=-",
            "2026-12-18 08:10:00,000 INFO cocbot.attack: event=attack_result "
            "stars=2 percent=78 gold=694898 elixir=622090 dark_elixir=5661",
            "2026-12-18 08:10:02,000 INFO cocbot.farm: event=farm_attack_end "
            "status=no_target home=True reason=-",
            "2026-12-18 08:10:03,000 WARNING cocbot.farm: event=farm_stopped "
            "- attack status no_target: -; no more attacks in this run",
            "2026-12-18 08:12:00,000 WARNING cocbot.supervisor: event=system_dialog age_s=0.0",
            "2026-12-18 08:30:00,000 ERROR cocbot.supervisor: event=brand_new_mystery_event "
            'code=99 detail="unknown"',
            "INFO cocbot.farm: event=farm_wait why=no_timestamp_line",
        ]
    )
    + "\n"
)


def _write_rotated_logs(tmp_path: Path) -> Path:
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "cocbot.log.1").write_text(ROTATED_DAY1_LOG, encoding="utf-8")
    active = log_dir / "cocbot.log"
    active.write_text(ACTIVE_DAY2_LOG, encoding="utf-8")
    return active


def test_parse_kv_and_known_event_catalog():
    fields = parse_kv_fields(
        'event=upgrade_stuck why="the screen is disconnected, not the village"'
    )
    assert fields["event"] == "upgrade_stuck"
    assert fields["why"] == "the screen is disconnected, not the village"

    no_ts = parse_log_line("INFO cocbot.farm: event=farm_wait why=settling")
    assert no_ts.timestamp is None
    assert no_ts.event == "farm_wait"
    assert "attack_result" in KNOWN_EVENTS
    assert "menu_end" in KNOWN_EVENTS
    assert "escalation" in KNOWN_EVENTS
    assert "collect_pass" in KNOWN_EVENTS


def test_rotated_two_day_logs_day_boundary_loot_per_hour_escalation_purchase_and_gap(
    tmp_path: Path,
):
    active = _write_rotated_logs(tmp_path)

    # Rotation discovery returns oldest first (.1 then active)
    discovered = discover_log_files(active)
    assert [p.name for p in discovered] == ["cocbot.log.1", "cocbot.log"]

    # Day 1 exact boundary (19:00:00 -> 20:00:00 = exactly 1.0 hour!)
    day1 = report_from_logs(active, day="2026-12-17")
    assert day1.runtime_seconds == pytest.approx(3600.0)
    assert day1.attacks.done == 1 and day1.attacks.aborted == 0
    assert day1.attack_results.count == 1
    assert day1.attack_results.stars_distribution == {0: 0, 1: 0, 2: 0, 3: 1}
    assert day1.attack_results.avg_percent == pytest.approx(100.0)
    assert day1.attack_results.total_loot == {
        "gold": 1_305_102,
        "elixir": 877_910,
        "dark_elixir": 4_339,
    }
    # Exactly 1.0 hour runtime -> loot_per_hour == total_loot!
    assert day1.attack_results.loot_per_hour["gold"] == pytest.approx(1_305_102.0)
    assert day1.attack_results.loot_per_hour["elixir"] == pytest.approx(877_910.0)
    assert day1.attack_results.loot_per_hour["dark_elixir"] == pytest.approx(4_339.0)
    assert day1.effective_loot_per_hour()["gold"] == pytest.approx(1_305_102.0)

    # Storage delta cross-check matches attack_result and wall purchase is NOT a drop
    assert day1.looted_resources == {"gold": 1_305_102, "elixir": 877_910, "dark_elixir": 4_339}
    assert day1.unexplained_drops == {"gold": 0, "elixir": 0, "dark_elixir": 0}

    # Scouting, collect_pass, wall purchase (deduplicated upgrade_paid + upgrade_end)
    assert day1.scouting.seen == 2
    assert day1.scouting.accepted == 1
    assert day1.scouting.rejected == 1
    assert day1.collect_passes == 1 and day1.collect_taps == 2
    assert day1.upgrades.wall_done == 1
    assert day1.upgrades.wall_skipped == 1
    assert day1.upgrades.wall_spent["gold"] == 250_000

    # Escalation with recovery + upgrade_stuck + >15min gaps (19:15->19:40 and 19:40->19:59)
    assert len(day1.escalations) == 1
    assert day1.escalations[0].symptom == "stuck_screen"
    assert day1.escalations[0].action == "restart_game"
    assert day1.escalations[0].duration_s == pytest.approx(121.8)
    assert len(day1.recoveries) == 1
    assert day1.recoveries[0].took_s == pytest.approx(11.3)
    assert day1.upgrade_stuck_reasons == ("the screen is disconnected, not the village",)
    assert len(day1.idle_gaps) == 2  # 24m50s and 19m31s > 15m
    assert day1.unknown_events == {}

    # Day 2 exact boundary (08:00:00 -> 08:30:00 = 0.5 hour!)
    day2 = report_from_logs(active, day="2026-12-18")
    assert day2.runtime_seconds == pytest.approx(1800.0)
    assert day2.disconnect_reloads == 1
    assert day2.upgrades.menu_done == 1
    assert day2.upgrades.menu_spent["gold"] == 500_000
    assert day2.upgrades.purchases[0].item == "cannon"
    assert day2.attack_results.loot_per_hour["gold"] == pytest.approx(694_898 * 2.0)
    assert day2.unknown_events == {"brand_new_mystery_event": 1}
    assert len(day2.idle_gaps) == 1  # 08:12:00 -> 08:30:00 (18 min)

    # --all groups cleanly into both days plus missing-timestamp bucket
    by_day = report_by_day_from_logs(active)
    assert "2026-12-17" in by_day and "2026-12-18" in by_day
    assert by_day["ohne_datum"].lines_without_timestamp == 1


def test_cli_report_umlauts_date_since_until_all_and_json(tmp_path: Path, capsys):
    active = _write_rotated_logs(tmp_path)

    rc = main(["report", str(active), "--date", "2026-12-17"])
    assert rc == 0
    text = capsys.readouterr().out
    # German Umlaute rendered cleanly in UTF-8
    assert "Käufe & Upgrades" in text
    assert "Wartegründe" in text
    assert "Hänger & Pausen" in text
    assert "Beute pro Stunde (gesamt):" in text
    assert "Beute pro Stunde (aktiv):" in text
    assert "escalation: stuck_screen -> restart_game" in text
    assert "recovered: restart_game in 11.3s" in text

    rc_all = main(["report", str(active), "--all", "--json"])
    assert rc_all == 0
    payload_all = json.loads(capsys.readouterr().out)
    assert "2026-12-17" in payload_all and "2026-12-18" in payload_all
    assert payload_all["2026-12-18"]["upgrades"]["purchases"][0]["item"] == "cannon"

    rc_win = main(
        [
            "report",
            str(active),
            "--since",
            "2026-12-18 08:00:00",
            "--until",
            "2026-12-18 08:15:00",
            "--json",
        ]
    )
    assert rc_win == 0
    payload_win = json.loads(capsys.readouterr().out)
    assert payload_win["unknown_events"] == {}
    assert payload_win["upgrades"]["menu_done"] == 1

    # Full file text output also works directly via format_daily_report_de
    rep = report_from_file(active)
    assert "Bot-Tagesbericht" in format_daily_report_de(rep)

    with pytest.raises(ValueError, match="hang_threshold_seconds"):
        analyze_log_lines([], hang_threshold_seconds=0)


def test_unknown_stars_disconnect_incidents_active_hours_and_window_session():
    lines = [
        # 1. stars=? and percent=? + stars=3 percent=100 + stars=? percent=58 (real 19.12. shapes)
        "2026-12-19 08:00:00,000 INFO cocbot.attack: event=attack_result "
        "stars=? percent=? gold=1000000 elixir=1000000 dark_elixir=5000",
        "2026-12-19 08:10:00,000 INFO cocbot.attack: event=attack_result "
        "stars=3 percent=100 gold=500000 elixir=500000 dark_elixir=3000",
        "2026-12-19 08:20:00,000 INFO cocbot.attack: event=attack_result "
        "stars=? percent=58 gold=500000 elixir=500000 dark_elixir=2000",
        # 2. Multiple consecutive disconnected ticks -> 1 incident (08:21:00 -> 08:23:00 = 120s)
        "2026-12-19 08:21:00,000 INFO cocbot.supervisor: event=screen "
        "screen=disconnected score=1.0",
        "2026-12-19 08:21:30,000 INFO cocbot.supervisor: event=screen "
        "screen=disconnected score=1.0",
        "2026-12-19 08:22:00,000 INFO cocbot.supervisor: event=screen "
        "screen=disconnected score=1.0",
        "2026-12-19 08:23:00,000 INFO cocbot.supervisor: event=screen screen=village score=0.98",
        # 3. Window & session lock events (including one missing field to verify robustness)
        '2026-12-19 08:24:00,000 WARNING cocbot.supervisor: event=session_locked detail="win+L"',
        "2026-12-19 08:29:12,400 INFO cocbot.supervisor: event=session_unlocked locked_s=312.4",
        "2026-12-19 08:30:00,000 INFO cocbot.window: event=window_minimized",
        "2026-12-19 08:32:00,000 INFO cocbot.window: event=window_unminimized minimized_s=120.0",
        "2026-12-19 08:32:01,000 INFO cocbot.window: event=window_restored restores=1",
        "2026-12-19 08:33:00,000 INFO cocbot.farm: event=farm_backoff aborts=1 wait_s=600",
        "2026-12-19 08:33:05,000 INFO cocbot.farm: event=farm_backoff",  # missing fields -> 0
        "2026-12-19 08:33:10,000 INFO cocbot.supervisor: event=routine_interrupted",
        # 4. 1h idle gap (08:33:10 -> 09:33:10) + active ticks until 10:00:00 (2h total, 1h active)
        "2026-12-19 09:33:10,000 INFO cocbot.supervisor: event=menu_confirmed",
        "2026-12-19 09:45:00,000 INFO cocbot.supervisor: event=upgrade_view_kept",
        "2026-12-19 09:55:00,000 INFO cocbot.supervisor: event=attack_zoom_view",
        "2026-12-19 10:00:00,000 INFO cocbot.supervisor: event=upgrade_wall_level",
    ]
    rep = analyze_log_lines(lines)

    # All events are known (0 unknown!)
    assert rep.unknown_events == {}

    # a) Stars & percent handling
    ar = rep.attack_results
    assert ar.count == 3
    assert ar.stars_distribution == {0: 0, 1: 0, 2: 0, 3: 1}
    assert ar.unknown_stars == 2
    assert ar.percent_count == 2
    assert ar.avg_percent == pytest.approx(79.0)  # mean(100, 58) = 79.0, skipping percent=?

    # b) 3 disconnected ticks -> 1 incident of 120s
    assert rep.disconnect_reloads == 1
    assert len(rep.disconnect_incidents) == 1
    assert rep.disconnect_incidents[0].tick_count == 3
    assert rep.disconnect_incidents[0].duration_seconds == pytest.approx(120.0)

    # c) Total span = 2.0h, 1h idle gap -> active = 1.0h -> active loot/h = 2x total loot/h!
    assert rep.runtime_seconds == pytest.approx(7200.0)
    assert rep.active_seconds == pytest.approx(3600.0)
    assert ar.loot_per_hour["gold"] == pytest.approx(1_000_000.0)
    assert ar.active_loot_per_hour["gold"] == pytest.approx(2_000_000.0)
    assert rep.effective_loot_per_hour(active=True)["gold"] == pytest.approx(2_000_000.0)

    # d) Window & session summary
    ws = rep.window_session
    assert ws.session_locks == 1
    assert ws.locked_seconds == pytest.approx(312.4)
    assert ws.window_minimized_count == 1
    assert ws.minimized_seconds == pytest.approx(120.0)
    assert ws.window_restored_count == 1
    assert ws.farm_backoff_count == 2
    assert ws.farm_backoff_wait_seconds == pytest.approx(600.0)
    assert ws.routine_interrupted_count == 1

    # Rendered text contains all new sections & fields
    text = format_daily_report_de(rep)
    assert "?★=2" in text
    assert "Ø 79.0% (aus 2/3)" in text
    assert "Inaktivitäts-Vorfälle (disconnected): 1 (gesamt 2m 00s)" in text
    assert "--- Fenster & Sperre ---" in text
    assert "window_restored: 1×" in text
    assert "farm_backoff: 2×" in text
    assert "Beute pro Stunde (gesamt):" in text
    assert "Beute pro Stunde (aktiv):" in text


def test_all_disconnect_incidents_rendered_and_all_new_pr_events_known():
    lines: list[str] = []
    for idx in range(12):
        minute = idx * 2
        lines.append(
            f"2026-12-19 08:{minute:02d}:00,000 INFO cocbot.supervisor: "
            "event=screen screen=disconnected score=1.0"
        )
        lines.append(
            f"2026-12-19 08:{minute:02d}:30,000 INFO cocbot.supervisor: "
            "event=screen screen=village score=0.99"
        )
    rep = analyze_log_lines(lines)
    assert len(rep.disconnect_incidents) == 12
    text = format_daily_report_de(rep)
    assert "Inaktivitäts-Vorfälle (disconnected): 12 (gesamt 6m 00s)" in text
    assert "[08:22:00] disconnected: Dauer 30s (1 Ticks)" in text

    for ev in (
        "session_locked",
        "session_unlocked",
        "routine_interrupted",
        "window_restored",
        "window_stays_minimized",
        "window_minimized",
        "window_unminimized",
        "farm_backoff",
        "attack_zoom_view",
        "unknown_dump",
        "menu_back_retry",
        "upgrade_idle_backoff",
        "items_result",
        "items_stopped",
        "items_rule",
        "items_tap",
        "items_log",
        "items_dump",
        "items_would_use",
        "army_heroes",
        "army_wait",
        "army_end",
        "attack_plan_chosen",
        "attack_step_skipped",
        "game_restart",
    ):
        assert ev in KNOWN_EVENTS


def test_wall_menu_paid_magic_items_and_game_restarts():
    lines = [
        # Wall paid via upgrade_paid (gold) and menu_paid (elixir + paired menu_end wall)
        "2026-12-21 08:00:00,000 INFO cocbot.upgrade: event=upgrade_paid "
        "resource=gold price=250000 wall=w1 gold=13750000",
        "2026-12-21 08:01:00,000 INFO cocbot.upgrade: event=menu_paid "
        "resource=elixir price=250000 item=wall elixir=13750000",
        "2026-12-21 08:02:00,000 INFO cocbot.upgrade: event=menu_paid "
        "resource=gold price=500000 builders=4 gold=13250000",
        "2026-12-21 08:02:04,000 INFO cocbot.upgrade: event=menu_end "
        "status=done item=wall price=500000 spent=500000 taps=7 reason=-",
        # Magic items (real format from 21.12.)
        "2026-12-21 08:10:00,000 WARNING cocbot.items: event=items_result "
        "what=power_potion status=unknown - after Use the backpack did not return",
        "2026-12-21 08:15:00,000 INFO cocbot.items: event=items_result "
        "what=power_potion status=used",
        "2026-12-21 08:20:00,000 INFO cocbot.items: event=items_result "
        "what=resource_potion status=nothing",
        # New known events (must produce zero unknown_events)
        "2026-12-21 08:25:00,000 INFO cocbot.menu: event=menu_back_retry attempt=1",
        "2026-12-21 08:26:00,000 INFO cocbot.upgrade: event=upgrade_idle_backoff wait_s=300",
        "2026-12-21 08:27:00,000 INFO cocbot.army: event=army_heroes ready=3",
        "2026-12-21 08:28:00,000 INFO cocbot.attack: event=attack_plan_chosen plan=dragons",
        # Game restarts
        "2026-12-21 08:30:12,000 WARNING cocbot.supervisor: event=game_restart "
        "why=dialog_stuck screen=disconnected restarts=1/3",
        "2026-12-21 09:05:44,000 WARNING cocbot.supervisor: event=game_restart "
        "why=frozen screen=unknown restarts=2/3",
    ]
    rep = analyze_log_lines(lines)
    assert rep.unknown_events == {}

    # a) 3 wall upgrades: 250k + 500k Gold = 750k Gold, 250k Elixir; 0 non-wall menu purchases
    assert rep.upgrades.wall_done == 3
    assert rep.upgrades.menu_done == 0
    assert rep.upgrades.wall_spent["gold"] == 750_000
    assert rep.upgrades.wall_spent["elixir"] == 250_000

    # b) Magic item counts per item
    by_item = {m.item: m for m in rep.magic_items}
    assert by_item["power_potion"].used == 1
    assert by_item["power_potion"].unknown == 1
    assert by_item["power_potion"].nothing == 0
    assert by_item["resource_potion"].nothing == 1

    # d) Game restarts
    assert len(rep.game_restarts) == 2
    assert rep.game_restarts[0].why == "dialog_stuck"
    assert rep.game_restarts[0].screen == "disconnected"
    assert rep.game_restarts[0].restarts == "1/3"

    txt = format_daily_report_de(rep)
    assert "--- Spiel-Neustarts (2) ---" in txt
    assert "[08:30:12] dialog_stuck (screen=disconnected, 1/3)" in txt
    assert "--- Magische Gegenstände ---" in txt
    assert "power_potion: 1 benutzt | 1 unklar | 0 nichts zu tun" in txt
    assert "Mauern: 3 erledigt, 0 übersprungen | Kosten: 750 000 Gold, 250 000 Elixier" in txt
