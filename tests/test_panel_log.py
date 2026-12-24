"""Reading the bot's log for the panel, and what the panel makes of it."""

import os
from datetime import datetime

import pytest

from cocbot.panel_log import LogTail, parse_line
from cocbot.panel_status import Status, Totals

DAY = "2026-12-23"


def line(clock: str, event: str, logger: str = "attack", level: str = "INFO") -> str:
    return f"{DAY} {clock},123 {level} cocbot.{logger}: event={event}"


def test_a_line_is_split_into_fields_and_text():
    event = parse_line(
        line("16:42:51", 'x a=3 b="k = \\"v\\"" c=- - why it is so', level="WARNING")
    )
    assert event.at == datetime(2026, 12, 23, 16, 42, 51)
    assert (event.level, event.name) == ("WARNING", "x")
    assert event.fields == {"a": "3", "b": 'k = "v"', "c": "-"}
    assert (event.number("a"), event.number("b"), event.number("no")) == (3, None, None)


@pytest.mark.parametrize(
    "text",
    ["", "Traceback (most recent call last):", f"{DAY} 16:42:51,1 INFO cocbot.x: hello",
     "2026-99-23 16:42:51,1 INFO cocbot.x: event=a", f"{DAY} 16:4"],
)  # fmt: skip
def test_other_lines_are_no_events(text):
    assert parse_line(text) is None


# -- the file ------------------------------------------------------------------------------


def test_only_whole_new_lines_are_read(tmp_path):
    path = tmp_path / "cocbot.log"
    tail = LogTail(path)
    assert tail.read() == []
    path.write_bytes(b"one\ntw")
    assert tail.read() == ["one"]
    assert tail.read() == []
    with path.open("ab") as handle:
        handle.write("o ü\nthree\n".encode())
    assert tail.read() == ["two ü", "three"]


def test_a_rotation_loses_and_repeats_nothing(tmp_path):
    path = tmp_path / "cocbot.log"
    path.write_bytes(b"1\n2\n")
    tail = LogTail(path)
    tail.read()
    with path.open("ab") as handle:
        handle.write(b"3\n")
    # Two rotations between two looks: the log must not be held open, or this fails.
    os.replace(path, tmp_path / "cocbot.log.2")
    (tmp_path / "cocbot.log.1").write_bytes(b"4\n")
    (tmp_path / "cocbot.log.3").write_bytes(b"0\n")
    path.write_bytes(b"5\n")
    assert tail.read() == ["3", "4", "5"]
    assert tail.read() == []


def test_a_truncated_log_starts_again_without_the_backups(tmp_path):
    path = tmp_path / "cocbot.log"
    path.write_bytes(b"1\n2\n")
    tail = LogTail(path)
    tail.read()
    (tmp_path / "cocbot.log.1").write_bytes(b"old\n")
    path.write_bytes(b"3\n")
    assert tail.read() == ["3"]


def test_the_first_look_reads_the_backups_that_are_new_enough(tmp_path):
    for name, age in (("cocbot.log.2", 100), ("cocbot.log.1", 500), ("cocbot.log", 900)):
        (tmp_path / name).write_text(f"{age}\n")
        os.utime(tmp_path / name, (age, age))
    assert LogTail(tmp_path / "cocbot.log", newer_than=300).read() == ["500", "900"]


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "cp1252"])
def test_other_encodings_are_read(tmp_path, encoding):
    path = tmp_path / "cocbot.log"
    data = "Bäume\nzwei\n".encode(encoding)
    path.write_bytes(data[:9])
    tail = LogTail(path)
    lines = tail.read()
    with path.open("ab") as handle:
        handle.write(data[9:])
    assert lines + tail.read() == ["Bäume", "zwei"]


# -- the status ----------------------------------------------------------------------------


def status(*lines: str) -> Status:
    result = Status()
    result.feed(lines)
    return result


@pytest.mark.parametrize(
    ("event", "text"),
    [
        ("scout_start max_next=20", "sucht einen Gegner"),
        ("scout_enemy number=3 accepted=False", "sucht einen Gegner (3 Dörfer angeschaut)"),
        ("attack_commit edge=sw", "greift an"),
        ("menu_row_confirmed walls=3 price=1 resource=gold", "kauft Mauern"),
        ("collect_tap kind=gold", "sammelt Rohstoffe ein"),
        ("obstacles_call number=1", "räumt Bäume, Steine und Büsche weg"),
        ("menu_wait why=menu_interval", "wartet auf die nächste Aufgabe"),
        ("screen screen=loading score=1.0", "wartet, bis das Spiel geladen ist"),
    ],
)
def test_what_the_bot_is_doing(event, text):
    assert status(line("10:00:00", event)).activity == text


def test_the_farms_reason_to_wait_outlives_the_small_waits():
    seen = status(
        line("10:00:00", "farm_wait why=storages_full"),
        line("10:00:05", "research_wait why=interval"),
        line("10:00:09", "farm_wait why=settling"),
    )
    assert seen.activity == "wartet: die Lager sind voll"
    assert seen.activity_since == datetime(2026, 12, 23, 10, 0, 0)
    seen.feed([line("10:01:00", "farm_attack number=1"), line("10:04:00", "menu_wait why=x")])
    assert seen.activity == "wartet auf die nächste Aufgabe"


def test_attacks_count_once_and_only_when_troops_were_deployed():
    seen = status(
        line("09:00:00", "attack_start"),
        line("09:03:00", "attack_result stars=2 percent=82 gold=2542457 elixir=10 dark_elixir=5"),
        line("09:03:09", "attack_end status=done committed=True"),
        line("10:00:00", "attack_start"),
        line("10:00:40", "attack_end status=aborted committed=False"),
        line("11:00:00", "attack_start"),
        line("11:03:00", "attack_result stars=3 percent=100 gold=100 elixir=20 dark_elixir=?"),
        line("11:03:09", "attack_end status=done committed=True"),
        line("12:00:00", "attack_start"),
        line("12:03:09", "attack_end status=done committed=True"),
    )
    assert seen.totals(datetime(2026, 12, 23)) == Totals(
        3, 5, {"gold": 2542557, "elixir": 30, "dark_elixir": 5}
    )
    assert seen.totals(datetime(2026, 12, 23, 10)).attacks == 2


def test_storages_and_builders():
    seen = status(
        line("10:00:00", "resources gold=14000000 elixir=None dark_elixir=5 gems=2870"),
        line("10:01:00", "upgrade_decision target=wall builders=1/5"),
    )
    assert seen.resources == {"gold": 14000000, "dark_elixir": 5, "gems": 2870}
    assert (seen.builders, seen.builders_at.minute) == ("1 von 5", 1)
    seen.feed([line("10:02:00", "menu_paid resource=gold price=1 builders=0 gold=3")])
    assert seen.builders == "0"


def test_the_last_important_events():
    bought = "menu_confirmed item=wall price=750000 resource=elixir"
    seen = status(
        line("10:00:00", "attack_result stars=3 percent=100 gold=6001710 elixir=512 dark_elixir=0"),
        line("10:01:00", bought),
        line("10:02:00", bought),
        line("10:02:10", "menu_tap kind=x"),
        line("10:03:00", "farm_stopped - attack status aborted: x; no more attacks in this run"),
        line("10:04:00", "control action=pause status=received id=a"),
        line("10:05:00", "control action=pause status=done id=a"),
    )
    assert [(n.at.minute, n.text, n.count) for n in seen.news] == [
        (0, "Angriff: 3 Sterne, 100 %, +6,0 Mio Gold, +512 Elixier", 1),
        (2, "Gekauft: Mauer für 750.000 Elixier", 2),
        (3, "Angriffe: aus bis zum nächsten Start des Bots", 1),
        (5, "Pause", 1),
    ]


def test_the_night_village_in_plain_words():
    status = Status()
    doing = []
    for event in (
        "night_call number=1",
        "night_collected kind=gold",
        'night_upgrade what="star_laboratory 2 for 1000000 gold"',
        "night_fight number=2 limit=3",
        "night_attack number=2 limit=3 stars=6",
        "night_trip status=done",
        "night_trip status=boat_not_found",
        "night_trip status=dry_run",
        "night_stopped - stuck",
    ):
        status.feed([line("16:42:51", event, "night")])
        doing.append(status.activity)
    assert doing[1] == "Nachtwelt: sammelt ein"
    assert doing[3] == "Nachtwelt: Angriff 2 von 3"
    assert [item.text for item in status.news] == [
        "Nachtwelt: Ausbau gestartet: Star Laboratory",
        "Nachtwelt: Angriff 2 von 3, 6 Sterne",
        "Nachtwelt: Schiff nicht gefunden",
        "Nachtwelt: Probelauf, nichts angetippt ([night] dry_run)",
        "Nachtwelt: aus bis zum nächsten Start des Bots",
    ]
    assert status.attacks == []
