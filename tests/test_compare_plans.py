"""scripts/compare_plans.py: the plans of a trial by the lines the bot writes."""

import importlib.util
from pathlib import Path

from cocbot.attack_report import Report, format_report
from cocbot.battle_result import BattleResult
from cocbot.enemy_hall import Hall
from cocbot.geometry import Point

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare_plans.py"
spec = importlib.util.spec_from_file_location("compare_plans", SCRIPT)
compare_plans = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare_plans)


def line(plan, stars, percent, *, side="nw", picture="th19", eligible=True, **early):
    """As the bot logs it."""
    hall = Hall(Point(500, 300), 0.8, picture) if picture else None
    report = Report(plan=plan, eligible=eligible, side=side, hall=hall, **early)
    text = format_report(report, BattleResult(stars=stars, percent=percent))
    return f"2026-12-26 10:00:00,000 INFO cocbot.attack: {text}\n"


LINES = [
    line("electro", 1, 60, side="sw"),
    line("electro", 2, 80),
    line("electro_warden", 3, 100),
    line("electro_warden", 2, 80, side="ne"),
    line("electro_warden", 2, None),
    # None of these counts: no part of the trial, another town hall, none known.
    line("electro", 0, 10, eligible=False),
    line("electro", 0, 10, eligible=None),
    line("electro", 3, 100, picture="th17"),
    line("electro_warden", 3, 100, picture=""),
    "2026-12-26 10:00:00,000 INFO cocbot.attack: event=attack_result stars=0 percent=1\n",
]


def test_only_battles_of_the_trial_and_of_one_town_hall_are_compared():
    out = compare_plans.report(compare_plans.battles(LINES), "19")
    assert out[0] == "9 battles, 7 of them in the trial, 5 of these against town hall 19"
    electro, _, _, middle = out[1:5]
    assert "electro " in electro and "n=2 " in electro and "percent= 70.0" in electro
    assert "3-star=  0%" in electro and "0-1-star= 50%" in electro
    # The battle whose percent was not read counts for the stars only.
    assert "n=3 " in middle and "percent= 90.0" in middle and "(n=2)" in middle
    assert "3-star= 33%" in middle and "0-1-star=  0%" in middle
    text = "\n".join(out)
    assert "from sw" in text and "from ne" in text
    assert "electro_warden against electro: +20.0 points of percent (" in text
    assert "17 electro" in text and "- electro_warden" in text


def test_the_logs_are_read_by_a_pattern(tmp_path, capsys):
    (tmp_path / "cocbot.log").write_text("".join(LINES[:3]), encoding="utf-8")
    (tmp_path / "cocbot.log.1").write_text("".join(LINES[3:]), encoding="utf-8")
    assert compare_plans.main([str(tmp_path / "cocbot.log*")]) == 0
    assert capsys.readouterr().out.startswith("9 battles, 7 of them in the trial")
    assert compare_plans.main([str(tmp_path / "cocbot.log*"), "--level", "17"]) == 0
    assert "1 of these against town hall 17" in capsys.readouterr().out
    assert compare_plans.main([str(tmp_path / "missing.log")]) == 1
    assert "cannot read" in capsys.readouterr().err


def test_an_empty_log_is_no_error():
    assert compare_plans.report([], "19") == [
        "0 battles, 0 of them in the trial, 0 of these against town hall 19"
    ]


def test_only_battles_with_a_hero_in_distress(tmp_path, capsys):
    old = line("electro", 3, 100).split(" warden_early=")[0] + "\n"
    lines = [
        old,
        line("electro", 3, 100),
        line("electro", 1, 60, would_fire="24.3:dragon_duke:42"),
        line("electro_warden", 2, 80, early="25.1:grand_warden:48"),
        line("electro_warden", 0, 40),
    ]
    log = tmp_path / "cocbot.log"
    log.write_text("".join(lines), encoding="utf-8")
    assert compare_plans.main([str(log)]) == 0
    assert "5 battles, 5 of them in the trial" in capsys.readouterr().out
    assert compare_plans.main([str(log), "--distress"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("5 battles, only those with a hero in distress count:\n2 battles, 2 of")
    assert "percent= 60.0" in out and "percent= 80.0" in out
