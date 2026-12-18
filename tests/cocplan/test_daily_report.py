"""Tests for cocplan.daily_report and CLI `python -m cocplan report <logfile>`."""

import json
from pathlib import Path

import pytest

from cocplan.cli import main
from cocplan.daily_report import (
    analyze_log_lines,
    format_daily_report_de,
    parse_kv_fields,
    parse_log_line,
    report_from_file,
)

SYNTHETIC_LOG = (
    "\n".join(
        [
            "2026-12-18 08:00:00,100 INFO cocbot.supervisor: event=resources "
            "gold=10000000 elixir=10000000 dark_elixir=233900 gems=2524",
            "2026-12-18 08:02:10,200 INFO cocbot.attack: event=attack_end "
            "status=done committed=True deployed=20 wasted=0 home=True reason=-",
            "2026-12-18 08:02:11,000 INFO cocbot.farm: event=farm_attack_end "
            "status=done home=True reason=-",
            "2026-12-18 08:02:30,000 INFO cocbot.supervisor: event=resources "
            "gold=10600000 elixir=10500000 dark_elixir=238900 gems=2524",
            "2026-12-18 08:03:00,000 INFO cocbot.upgrade: event=upgrade_end "
            "status=done resource=gold price=250000 spent=250000 wall=w3 taps=8 reason=-",
            "2026-12-18 08:03:05,000 INFO cocbot.upgrade: event=upgrade_end "
            "status=skipped resource=gold price=- spent=0 wall=w1 taps=8 "
            'reason="wall w1 needs a higher town hall"',
            "2026-12-18 08:03:20,000 INFO cocbot.supervisor: event=resources "
            "gold=10350000 elixir=10500000 dark_elixir=238900 gems=2524",
            "2026-12-18 08:04:00,000 INFO cocbot.upgrade: event=menu_paid "
            "builders=4 dark_elixir=198000",
            "2026-12-18 08:04:15,000 INFO cocbot.supervisor: event=resources "
            "gold=10350000 elixir=10500000 dark_elixir=198000 gems=2524",
            "2026-12-18 08:05:00,000 INFO cocbot.farm: event=farm_wait why=resources_unknown",
            "2026-12-18 08:06:00,000 INFO cocbot.farm: event=farm_wait why=resources_unknown",
            "2026-12-18 08:07:00,000 INFO cocbot.farm: event=farm_wait why=builders_busy",
            "2026-12-18 08:08:00,000 INFO cocbot.upgrade: event=hud_zoom_out "
            "reason=unreadable:dark_elixir x=600 y=330 notches=-10",
            "2026-12-18 08:09:00,000 WARNING cocbot.upgrade: event=upgrade_stopped "
            "- upgrade status aborted: dialog vanished; no more upgrades in this run",
            "2026-12-18 08:30:00,000 INFO cocbot.attack: event=attack_end "
            "status=aborted committed=False deployed=0 wasted=0 home=False reason=timeout",
            "2026-12-18 08:30:05,000 ERROR cocbot.supervisor: event=custom_mystery_event "
            'code=42 detail="unexpected popup"',
            "INFO cocbot.farm: event=farm_wait why=no_timestamp_line",
        ]
    )
    + "\n"
)


def test_parse_kv_and_timestamp_robustness():
    fields = parse_kv_fields(
        'event=upgrade_end status=skipped reason="wall w1 needs a higher town hall" wall=w1'
    )
    assert fields["event"] == "upgrade_end"
    assert fields["reason"] == "wall w1 needs a higher town hall"
    assert fields["wall"] == "w1"

    no_ts = parse_log_line("INFO cocbot.farm: event=farm_wait why=resources_unknown")
    assert no_ts.timestamp is None
    assert no_ts.level == "INFO"
    assert no_ts.event == "farm_wait"
    assert no_ts.fields["why"] == "resources_unknown"


def test_synthetic_bot_log_full_daily_report(tmp_path: Path):
    log_file = tmp_path / "bot.log"
    log_file.write_text(SYNTHETIC_LOG, encoding="utf-8")

    rep = report_from_file(log_file)

    assert rep.total_lines == 17
    assert rep.lines_without_timestamp == 1
    assert rep.runtime_seconds == pytest.approx(30 * 60 + 4.9, abs=0.2)

    # Attacks: 1 done (attack_end + farm_attack_end deduplicated!) + 1 aborted without home
    assert rep.attacks.total == 2
    assert rep.attacks.done == 1
    assert rep.attacks.aborted == 1
    assert rep.attacks.without_home == 1

    # Storage deltas:
    # - 08:02:30 gained +600k gold, +500k elixir, +5k DE
    # - 08:03:00 wall purchase spent 250k gold -> 08:03:20 drop to 10.35M is SPEND, NOT loss!
    # - 08:04:00 menu_paid dropped DE from 238,900 to 198,000 -> 40,900 DE menu spend, NOT loss!
    assert rep.looted_resources == {"gold": 600_000, "elixir": 500_000, "dark_elixir": 5_000}
    assert rep.unexplained_drops == {"gold": 0, "elixir": 0, "dark_elixir": 0}

    # Upgrades
    assert rep.upgrades.wall_done == 1
    assert rep.upgrades.wall_skipped == 1
    assert rep.upgrades.wall_spent == {"gold": 250_000, "elixir": 0, "dark_elixir": 0}
    assert rep.upgrades.menu_done == 1
    assert rep.upgrades.menu_spent == {"gold": 0, "elixir": 0, "dark_elixir": 40_900}
    assert rep.upgrades.total_spent == {"gold": 250_000, "elixir": 0, "dark_elixir": 40_900}

    # Wait reasons (including line without timestamp!)
    assert rep.wait_reasons == {
        "resources_unknown": 2,
        "builders_busy": 1,
        "no_timestamp_line": 1,
    }

    # Warnings & errors
    assert len(rep.warnings) == 1
    assert "upgrade_stopped" in rep.warnings[0]
    assert len(rep.errors) == 1
    assert "custom_mystery_event" in rep.errors[0]

    # Hang gap > 15 min: 08:09:00 -> 08:30:00 (21 minutes)
    assert len(rep.idle_gaps) == 1
    assert rep.idle_gaps[0].duration_seconds == pytest.approx(21 * 60.0)

    # Unknown events are counted, never silently ignored
    assert rep.unknown_events == {"custom_mystery_event": 1}

    # German report formatting
    text = format_daily_report_de(rep)
    assert "Bot-Tagesbericht" in text
    assert "600 000 Gold" in text
    assert "250 000 Gold" in text
    assert "40 900 DE" in text
    assert "resources_unknown: 2×" in text
    assert "Hinweis auf Hänger (1)" in text
    assert "custom_mystery_event: 1×" in text


def test_cli_report_text_and_json(tmp_path: Path, capsys):
    log_file = tmp_path / "run.log"
    log_file.write_text(SYNTHETIC_LOG, encoding="utf-8")

    rc_text = main(["report", str(log_file)])
    assert rc_text == 0
    out_text = capsys.readouterr().out
    assert "Bot-Tagesbericht" in out_text
    assert "Laufzeit:" in out_text

    rc_json = main(["report", str(log_file), "--json"])
    assert rc_json == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["attacks"]["done"] == 1
    assert payload["attacks"]["aborted"] == 1
    assert payload["attacks"]["without_home"] == 1
    assert payload["upgrades"]["wall_done"] == 1
    assert payload["upgrades"]["menu_done"] == 1
    assert payload["unknown_events"] == {"custom_mystery_event": 1}
    assert len(payload["idle_gaps"]) == 1

    with pytest.raises(ValueError, match="hang_threshold_seconds"):
        analyze_log_lines([], hang_threshold_seconds=0)
