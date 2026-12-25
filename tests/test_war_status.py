"""The last thing seen of the clan war, as the panel shows it."""

import json

import pytest

from cocbot.war_look import WarLook, WarPhase, WarScreen
from cocbot.war_status import (
    NOT_IN_WAR,
    STATUS_FILE,
    Part,
    WarNow,
    WarState,
    read_now,
    save_now,
    span,
    status_text,
    war_now,
)

AT = 1_800_000_000.0
HOUR = 3600


def look(phase=WarPhase.BATTLE, spectator=True, left_s=10 * HOUR, screen=WarScreen.MAP_OWN):
    return WarLook(screen, phase, spectator, (), left_s)


def test_what_the_maps_say():
    assert war_now(look(), None, AT) == WarNow(AT, WarState.BATTLE, Part.WATCHING, 10 * HOUR)
    assert war_now(None, look(spectator=None), AT).part is Part.UNKNOWN
    assert war_now(look(), look(left_s=9 * HOUR), AT).left_s == 9 * HOUR
    assert war_now(look(), look(left_s=None), AT).left_s == 10 * HOUR
    assert war_now(look(WarPhase.ENDED), None, AT) == WarNow(AT, WarState.NO_WAR)


def test_maps_that_say_nothing_or_contradict_each_other():
    assert war_now(None, WarLook(WarScreen.DETAILS), AT) is None
    assert war_now(look(WarPhase.UNKNOWN, None), None, AT).state is WarState.UNKNOWN
    both = war_now(look(WarPhase.ENDED), look(WarPhase.PREPARATION), AT)
    assert both.state is WarState.UNKNOWN
    # One map that could not be read does not matter.
    assert war_now(look(WarPhase.UNKNOWN), look(), AT).state is WarState.BATTLE


def test_the_file(tmp_path):
    assert read_now(tmp_path) is None
    save_now(tmp_path, look(), None, AT)
    assert read_now(tmp_path) == WarNow(AT, WarState.BATTLE, Part.WATCHING, 10 * HOUR)
    save_now(tmp_path, None, None, AT + 5)  # nothing was seen: the last one stays
    assert read_now(tmp_path).at == AT


@pytest.mark.parametrize(
    "change",
    [
        {"version": 2}, {"state": "maybe"}, {"part": None}, {"at": "now"}, {"at": -1},
        {"left_s": -5}, {"left_s": 1e9}, {"left_s": True}, {"attacks_left": 9}, {"more": 1},
    ],
)  # fmt: skip
def test_a_damaged_file_counts_as_none(tmp_path, change):
    save_now(tmp_path, look(), None, AT)
    path = tmp_path / STATUS_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**data, **change}), encoding="utf-8")
    assert read_now(tmp_path) is None
    path.write_text("[" * 10, encoding="utf-8")
    assert read_now(tmp_path) is None


def test_watching_holds_until_the_war_ends_and_no_longer():
    battle = WarNow(AT, WarState.BATTLE, Part.WATCHING, 10 * HOUR)
    assert battle.watching(AT + 9 * HOUR) and not battle.watching(AT + 10 * HOUR)
    assert not battle.watching(AT - 1)  # the clock was changed
    # The line-up of the Preparation Day is that of the Battle Day after it.
    before = WarNow(AT, WarState.PREPARATION, Part.WATCHING, 10 * HOUR)
    assert before.watching(AT + 33 * HOUR) and not before.watching(AT + 34 * HOUR)
    for unsure in (
        WarNow(AT, WarState.BATTLE, Part.UNKNOWN, 10 * HOUR),
        WarNow(AT, WarState.BATTLE, Part.WATCHING),
        WarNow(AT, WarState.UNKNOWN, Part.WATCHING, 10 * HOUR),
        WarNow(AT, WarState.NO_WAR),
    ):
        assert not unsure.watching(AT + 1)


def test_the_part_ends_with_its_war():
    battle = WarNow(AT, WarState.BATTLE, Part.WATCHING, 10 * HOUR)
    assert battle.settled(AT + 9 * HOUR) == battle
    assert battle.settled(AT + 10 * HOUR).part is battle.settled(AT - 1).part is Part.UNKNOWN
    # A time that was not read is at most a day.
    unread = WarNow(AT, WarState.BATTLE, Part.WATCHING)
    assert unread.settled(AT + 23 * HOUR) == unread
    assert unread.settled(AT + 24 * HOUR).part is Part.UNKNOWN


@pytest.mark.parametrize(
    ("war", "later", "text"),
    [
        (None, 0, "Clan war: not looked at yet."),
        (WarNow(AT, WarState.BATTLE, Part.WATCHING, 10 * HOUR), 1800,
         f"Battle day, 9 h 30 min left. {NOT_IN_WAR[:-1]}. Read 30 min ago."),
        (WarNow(AT, WarState.PREPARATION, Part.UNKNOWN), 5,
         "Preparation day, time left not read. Not certain if you are in this war. "
         "Read 5 s ago."),
        (WarNow(AT, WarState.BATTLE, Part.IN_WAR, HOUR, 1), 0,
         "Battle day, 1 h 0 min left. You are in this war. Attacks left: 1. Read 0 s ago."),
        (WarNow(AT, WarState.NO_WAR), 60, "No war is running. Read 1 min ago."),
        (WarNow(AT, WarState.PREPARATION, Part.WATCHING, 60), 90,
         "The battle day should have begun by now. You are not in this war. Read 1 min ago."),
    ],
)  # fmt: skip
def test_the_status_in_words(war, later, text):
    assert status_text(war, AT + later) == text


def test_span():
    assert [span(s) for s in (-1, 59, 240, 7500, 90000, 273600)] == [
        "0 s", "59 s", "4 min", "2 h 5 min", "1 day 1 h", "3 days 4 h",
    ]  # fmt: skip
