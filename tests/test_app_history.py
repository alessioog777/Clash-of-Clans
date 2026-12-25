"""The statistics, the activity log, the choices of the user and the page about the version."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from cocbot import __version__
from cocbot.account import Account, load_account
from cocbot.app_about import About
from cocbot.app_history import KEEP_DAYS, MAX_NOTES, AppStatus
from cocbot.app_stats import stats
from cocbot.app_view import CHOICES, ViewChoices

NOW = datetime(2026, 12, 24, 14, 30)


def feed(status: AppStatus, *lines: tuple[datetime, str]) -> AppStatus:
    status.feed([f"{at:%Y-%m-%d %H:%M:%S},000 INFO cocbot.x: event={text}" for at, text in lines])
    return status


def battle(at: datetime, text: str) -> list[tuple[datetime, str]]:
    return [
        (at, "attack_start"),
        (at + timedelta(seconds=60), f"attack_result {text}"),
        (at + timedelta(seconds=70), "attack_end committed=True"),
    ]


def awake(start: datetime, minutes: int) -> list[tuple[datetime, str]]:
    return [(start + timedelta(minutes=m), "tick") for m in range(minutes + 1)]


def full(status: AppStatus) -> AppStatus:
    yesterday = NOW - timedelta(days=1)
    return feed(
        status,
        *awake(yesterday - timedelta(minutes=70), 60),
        *battle(yesterday, "stars=3 percent=100 gold=2000000 elixir=1000000"),
        *awake(NOW - timedelta(minutes=70), 60),
        *battle(NOW - timedelta(minutes=8), "stars=1 percent=51 gold=1000000 elixir=0"),
        (NOW - timedelta(minutes=5), "night_attack number=1 limit=2 stars=5"),
    )


# -- the statistics --------------------------------------------------------------------------


def test_today_and_the_last_seven_days():
    found = stats(full(AppStatus()).history, NOW)
    today, week = found["today"], found["week"]
    assert (today["attacks"], today["average"], today["percent"]) == (1, "1.0", 51)
    assert (week["attacks"], week["average"], week["percent"]) == (2, "2.0", 76)
    assert week["triples"] == 1 and week["night"] == 1
    # Loot of nothing is not a line, and an unread resource has no button for the chart.
    assert [row["key"] for row in today["loot"]] == ["gold"]
    assert [row["key"] for row in found["metrics"]] == ["gold", "elixir"]
    assert today["active"] == "1 h 5 min" and today["per_hour"][0]["value"] == "923,077"
    assert [bar["attacks"] for bar in week["bars"]] == [0, 0, 0, 0, 0, 1, 1]
    assert week["bars"][-1]["name"] == "Today" and week["bars"][-2]["label"] == "Wed"
    assert len(today["bars"]) == 24 and today["bars"][14]["loot"]["gold"] == 1_000_000
    assert found["since"] == "Counted since Dec 23"
    assert [row["night"] for row in found["battles"]] == [True, False, False]
    json.dumps(found)


def test_nothing_is_made_up():
    found = stats(AppStatus().history, NOW)
    for part in (found["today"], found["week"]):
        assert part["attacks"] == 0 and part["average"] is None and part["percent"] is None
        assert part["loot"] == part["per_hour"] == part["bars"] == [] and part["active"] == ""
    assert found["battles"] == found["metrics"] == [] and found["since"] == ""
    # A result that could not be read is an attack, but no stars and no percent.
    status = feed(AppStatus(), *battle(NOW - timedelta(minutes=5), ""))
    today = stats(status.history, NOW)["today"]
    assert (today["attacks"], today["average"], today["percent"]) == (1, None, None)
    assert today["per_hour"] == []  # a few minutes are no hour


def test_the_battles_outlast_the_log_and_are_counted_once(tmp_path):
    path = tmp_path / "history.json"
    first = full(AppStatus(path))
    first.history.save(0.0)
    before = stats(first.history, NOW)
    # The next panel reads the same log again.
    again = full(AppStatus(path))
    assert stats(again.history, NOW) == before
    # The log is gone by then.
    later = feed(AppStatus(path), *battle(NOW, "stars=2 percent=70"))
    assert stats(later.history, NOW)["week"]["attacks"] == 3
    assert later.lines and len(later.history.battles) == 4


def test_a_broken_file_and_old_days_do_no_harm(tmp_path):
    path = tmp_path / "history.json"
    now = datetime.now()
    good = {"version": 1, "first": NOW.isoformat(), "through": NOW.isoformat(), "active": {}}
    fight = [NOW.isoformat(), False, 2, 50, {"gold": 5}]
    broken = (
        good | {"battles": [[f"{NOW.isoformat()}+01:00", *fight[1:]]]},
        good | {"battles": [fight], "first": f"{NOW.isoformat()}+00:00"},
        # The clock of the PC was wrong: nothing would be counted until then.
        good | {"battles": [fight], "through": (now + timedelta(days=2)).isoformat()},
    )
    for text in ("{", "[]", '{"version": 1}', '{"version": 9}', "[" * 100_000,
                 *(json.dumps(each) for each in broken)):  # fmt: skip
        path.write_text(text, encoding="utf-8")
        assert AppStatus(path).history.battles == []
    today = NOW.date().isoformat()
    odd = [NOW.isoformat(), False, 99, 500, {"gold": float("inf"), "elixir": -5}]
    active = {today: float("inf"), "2020-01-01": -5}
    path.write_text(json.dumps(good | {"battles": [odd], "active": active}), encoding="utf-8")
    history = AppStatus(path).history
    assert history.active == {} and history.battles[0].stars is history.battles[0].percent is None
    assert set(history.battles[0].loot.values()) == {0}
    path.unlink()
    status = feed(
        AppStatus(path),
        *battle(NOW - timedelta(days=KEEP_DAYS + 1), "stars=1"),
        *battle(NOW, "stars=2"),
    )
    status.history.save(0.0, now=True)
    assert len(json.loads(path.read_text(encoding="utf-8"))["battles"]) == 1


def test_the_activity_log_counts_repeats_and_keeps_rare_lines():
    status = AppStatus()
    feed(status, (NOW, "menu_confirmed item=cannon price=5 resource=gold"))
    for minute in range(MAX_NOTES + 20):
        at = NOW + timedelta(minutes=minute)
        feed(status, (at, f"attack_result stars=2 percent={minute}"))
    feed(status, (NOW, "farm_backoff aborts=1"), (NOW, "farm_backoff aborts=2"))
    lines = status.lines
    assert lines[0].count == 2 and lines[0].note.group == "problem"
    assert sum(line.note.group == "battle" for line in lines) == MAX_NOTES
    assert lines[-1].note.group == "upgrade"


def test_the_number_of_builders_is_remembered():
    """An upgrade that was paid says only how many are free."""
    status = AppStatus()
    feed(status, (NOW, "menu_paid resource=gold price=1 builders=3 gold=3"))
    assert status.builders == "3"
    feed(status, (NOW, "upgrade_decision target=wall builders=2/6"))
    feed(status, (NOW, "menu_paid resource=gold price=1 builders=1 gold=3"))
    assert status.builders == "1 von 6"
    feed(status, (NOW, "menu_paid resource=gold price=1 builders=7 gold=3"))
    assert status.builders == "7"


# -- the choices of the user -----------------------------------------------------------------


def test_the_choices_stay(tmp_path):
    path = tmp_path / "view.json"
    choices = ViewChoices(path)
    assert choices.values == {name: values[0] for name, values in CHOICES.items()}
    assert choices.values["sound"] is False
    assert choices.choose({"name": "tab", "value": "stats"})
    assert choices.choose({"name": "compact", "value": True})
    again = ViewChoices(path).values
    assert again["tab"] == "stats" and again["compact"] is True


@pytest.mark.parametrize(
    "order",
    [{}, {"name": "x", "value": 1}, {"name": "tab", "value": "x"}, {"name": "tab", "value": []},
     {"name": "compact", "value": 1}, {"name": ["tab"], "value": "stats"}],
)  # fmt: skip
def test_nothing_else_is_a_choice(tmp_path, order):
    path = tmp_path / "view.json"
    assert ViewChoices(path).choose(order) is False and not path.exists()


def test_a_broken_file_of_choices_is_ignored(tmp_path):
    path = tmp_path / "view.json"
    for text in ("{", "[1]", '{"tab": "x", "compact": "yes"}', "[" * 100_000):
        path.write_text(text, encoding="utf-8")
        assert ViewChoices(path).values["tab"] == "overview"


# -- the version -----------------------------------------------------------------------------


def test_about_says_what_is_known(tmp_path, config):
    ours = replace(config, root=tmp_path)
    alone = About(ours, None)()
    assert (alone["version"], alone["state"]) == (__version__, "off")
    (tmp_path / "version.txt").write_text("1.2.3\n", encoding="utf-8")
    (tmp_path / "version.txt").write_bytes(b"\xff\xfe")
    assert About(ours, None)()["version"] == __version__
    (tmp_path / "version.txt").write_text("1.2.3\n", encoding="utf-8")
    updater = SimpleNamespace(found="", checked_at=None, refused="")
    about = About(ours, updater, now=NOW.timestamp)
    assert about()["version"] == "1.2.3" and about()["state"] == "unknown"
    updater.checked_at = NOW.timestamp()
    assert about()["state"] == "newest" and "14:30" in about()["more"]
    updater.refused = "1.2.4"
    assert about()["state"] == "refused" and "1.2.4" in about()["text"]
    updater.found = "1.2.5"
    assert about()["state"] == "found" and "1.2.5" in about()["text"]


def test_a_broken_account_file_is_an_unknown_account(tmp_path):
    for text in ("", "null", "[" * 100_000, '{"town_hall": -1}', '{"town_hall": "19"}'):
        (tmp_path / "account.json").write_text(text, encoding="utf-8")
        assert load_account(tmp_path) == Account()
