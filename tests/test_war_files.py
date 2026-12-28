"""The list and the pick between the war jobs and the panel. All names are made up."""

import json
import os
from dataclasses import replace

import pytest

from cocbot import war_files
from cocbot.control_files import new_id
from cocbot.war_files import (
    LIST_FILE,
    MAX_BASES,
    MAX_NAME,
    PICK_FILE,
    PICK_VALID_S,
    ListPhase,
    TargetCode,
    TargetResult,
    WarBase,
    WarList,
    clean_name,
    drop_pick,
    read_list,
    read_pick,
    take_pick,
    war_identity,
    write_list,
    write_pick,
    write_result,
)

NOW = 1_800_000_000.0
WAR = war_identity(b"own", b"enemy")


def enemies(count=3, **changes) -> WarList:
    values = {
        "list_id": new_id(), "war_id": WAR, "at": NOW, "phase": ListPhase.UNKNOWN,
        "spectator": None, "armed": False, "complete": True,
        "bases": tuple(WarBase(n, None if n == 2 else 1, f"Name {n}") for n in range(1, count + 1)),
    }  # fmt: skip
    return WarList(**{**values, **changes})


def test_a_list_comes_back_as_it_was_written(tmp_path):
    result = TargetResult(new_id(), TargetCode.OTHER_NAME, NOW, 2)
    war_list = enemies(bases=(WarBase(1), WarBase(2, 3, "Ünïcödé")), result=result)
    write_list(tmp_path, war_list)
    assert read_list(tmp_path) == war_list


def test_the_largest_list_fits(tmp_path):
    name = "\U0001f525" * MAX_NAME  # twelve bytes each in the file
    war_list = enemies(bases=tuple(WarBase(n, 3, name) for n in range(1, MAX_BASES + 1)))
    write_list(tmp_path, war_list)
    assert read_list(tmp_path) == war_list


@pytest.mark.parametrize(
    "change",
    [
        {"version": 2},
        {"version": True},
        {"extra": 1},
        {"list_id": "../../x"},
        {"war_id": "ab"},
        {"at": float("nan")},
        {"at": True},
        {"at": "now"},
        {"phase": "battle day"},
        {"phase": []},
        {"spectator": 0},
        {"armed": 1},
        {"armed": True},  # the phase is unknown
        {"complete": None},
        {"bases": {}},
        {"bases": ["number"]},
        {"bases": [7]},
        {"bases": [{"number": 1, "stars": 0}]},
        {"bases": [{"number": True, "stars": 0, "name": None}]},
        {"bases": [{"number": 0, "stars": 0, "name": None}]},
        {"bases": [{"number": 1, "stars": 4, "name": None}]},
        {"bases": [{"number": 1, "stars": "1", "name": None}]},
        {"bases": [{"number": 1, "stars": 0, "name": "a\x1b[2J"}]},
        {"bases": [{"number": 1, "stars": 0, "name": ""}]},
        {"bases": [{"number": 2, "stars": 0, "name": None}]},  # complete, but 1 is missing
        {"bases": [{"number": 1, "stars": 0, "name": None}] * 2},
        {"bases": []},
        {"result": {}},
        {"result": {"pick_id": "a" * 32, "code": "won", "at": NOW, "number": 1}},
        {"result": {"pick_id": "a" * 32, "code": "attacked", "at": NOW, "number": 1, "stars": 4}},
        {"result": {"pick_id": "a" * 32, "code": "found", "at": NOW, "number": 1, "x": 1}},
        {"result": {"pick_id": "a" * 32, "code": "found", "at": NOW, "number": 51}},
    ],
)
def test_a_list_that_is_not_exactly_right_counts_as_missing(tmp_path, change):
    write_list(tmp_path, enemies())
    path = tmp_path / LIST_FILE
    data = json.loads(path.read_text())
    path.write_text(json.dumps({**data, **change}))
    assert read_list(tmp_path) is None


@pytest.mark.parametrize("raw", [b"", b"[]", b"{", b"\xff", b"{}", b" " * 70_000 + b"{}"])
def test_damaged_files_count_as_missing(tmp_path, raw):
    (tmp_path / LIST_FILE).write_bytes(raw)
    (tmp_path / PICK_FILE).write_bytes(raw)
    assert read_list(tmp_path) is None
    assert read_pick(tmp_path) is None


def test_armed_needs_battle_day_line_up_and_all_enemies():
    proof = {"phase": ListPhase.BATTLE, "spectator": False, "complete": True}
    assert enemies(armed=True, **proof).armed
    for weak in ({"phase": ListPhase.UNKNOWN}, {"spectator": None}, {"spectator": True},
                 {"complete": False}):  # fmt: skip
        with pytest.raises(ValueError):
            enemies(armed=True, **{**proof, **weak})


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("  Eins\tZwei\n", "Eins Zwei"),
        ("a\x1b[31mb\x07", "a[31mb"),
        ("ab\u202ecd", "abcd"),
        ("\x1b\x00", None),
        ("", None),
        ("x" * 100, "x" * MAX_NAME),
    ],
)
def test_names_become_one_harmless_line(text, name):
    assert clean_name(text) == name
    assert name is None or WarBase(1, 0, name).name == name


def test_every_number_is_there_once_and_in_order():
    for numbers in ((2, 2), (3, 2)):
        with pytest.raises(ValueError):
            enemies(complete=False, bases=tuple(WarBase(n) for n in numbers))


def test_the_identity_tells_the_two_clans_apart():
    assert len({war_identity(b"a", b"b"), war_identity(b"b", b"a"), war_identity(b"ab", b"")}) == 3


# -- the pick ------------------------------------------------------------------------------


@pytest.fixture
def chosen(tmp_path):
    war_list = enemies()
    return tmp_path, war_list, write_pick(tmp_path, war_list, 3, NOW)


def test_a_pick_is_good_for_one_use(chosen):
    directory, war_list, pick = chosen
    assert read_pick(directory) == pick
    assert take_pick(directory, pick.id, war_list, NOW + PICK_VALID_S) == pick
    assert not (directory / PICK_FILE).exists()
    assert take_pick(directory, pick.id, war_list, NOW + 1) is TargetCode.USED


def test_a_used_pick_does_not_work_again_when_its_file_comes_back(chosen):
    directory, war_list, pick = chosen
    raw = (directory / PICK_FILE).read_bytes()
    take_pick(directory, pick.id, war_list, NOW)
    (directory / PICK_FILE).write_bytes(raw)
    assert take_pick(directory, pick.id, war_list, NOW) is TargetCode.USED


@pytest.mark.parametrize("now", [NOW + PICK_VALID_S + 0.1, NOW - 0.1])
def test_an_old_pick_and_one_from_the_future_are_refused_and_used_up(chosen, now):
    directory, war_list, pick = chosen
    assert take_pick(directory, pick.id, war_list, now) is TargetCode.EXPIRED
    assert take_pick(directory, pick.id, war_list, NOW) is TargetCode.USED


@pytest.mark.parametrize(
    "change",
    [
        {"list_id": "a" * 32},
        {"war_id": war_identity(b"own", b"another")},
        {"bases": (WarBase(1), WarBase(2))},
    ],
)
def test_a_pick_belongs_to_one_list_of_one_war(chosen, change):
    directory, war_list, pick = chosen
    assert take_pick(directory, pick.id, replace(war_list, **change), NOW) is TargetCode.OTHER_LIST


def test_no_list_no_target(chosen):
    directory, _, pick = chosen
    assert take_pick(directory, pick.id, None, NOW) is TargetCode.OTHER_LIST


@pytest.mark.parametrize("wrong", ["b" * 32, "../x", ""])
def test_a_job_for_another_pick_leaves_this_one_alone(chosen, wrong):
    directory, war_list, pick = chosen
    assert take_pick(directory, wrong, war_list, NOW) is TargetCode.NO_PICK
    assert take_pick(directory, pick.id, war_list, NOW) == pick


def test_a_pick_that_cannot_be_claimed_is_not_used(chosen, monkeypatch):
    directory, war_list, pick = chosen

    def refuse(*_):
        raise PermissionError

    monkeypatch.setattr(os, "rename", refuse)
    assert take_pick(directory, pick.id, war_list, NOW) is TargetCode.NOT_CLAIMED


def test_a_pick_replaced_during_the_claim_is_not_used(chosen, monkeypatch):
    directory, war_list, pick = chosen
    real = os.rename

    def swap(source, target):
        write_pick(directory, war_list, 1, NOW)
        real(source, target)

    monkeypatch.setattr(os, "rename", swap)
    assert take_pick(directory, pick.id, war_list, NOW) is TargetCode.NO_PICK


def test_only_a_base_of_the_list_can_be_picked(tmp_path):
    with pytest.raises(ValueError):
        write_pick(tmp_path, enemies(), 4, NOW)
    assert not (tmp_path / PICK_FILE).exists()


def test_old_markers_go_away_and_new_ones_stay(chosen):
    directory, war_list, pick = chosen
    take_pick(directory, pick.id, war_list, NOW)
    marker = directory / f"war_pick.{pick.id}.used"
    os.utime(marker, (NOW, NOW))
    write_pick(directory, war_list, 1, NOW + war_files._MARKER_S)
    assert marker.exists()
    write_pick(directory, war_list, 1, NOW + war_files._MARKER_S + 1)
    assert not marker.exists()


def test_a_result_reaches_only_its_own_list(chosen):
    directory, war_list, pick = chosen
    result = TargetResult(pick.id, TargetCode.FOUND, NOW, 3)
    assert not write_result(directory, war_list.list_id, result)  # no list at all
    write_list(directory, war_list)
    assert not write_result(directory, "c" * 32, result)
    assert read_list(directory) == war_list
    assert write_result(directory, war_list.list_id, result)
    assert read_list(directory) == replace(war_list, result=result)


def test_a_pick_can_be_taken_back(tmp_path):
    war = enemies()
    pick = write_pick(tmp_path, war, 1, NOW)
    drop_pick(tmp_path, new_id())
    assert read_pick(tmp_path) == pick, "the pick of somebody else stays"
    drop_pick(tmp_path, pick.id)
    drop_pick(tmp_path, pick.id)
    assert take_pick(tmp_path, pick.id, war, NOW) is TargetCode.NO_PICK


def test_the_stars_of_an_attack_are_kept_and_a_result_of_before_is_still_read(tmp_path):
    war = enemies()
    write_list(tmp_path, war)
    result = TargetResult("a" * 32, TargetCode.ATTACKED, NOW, 1, 2, 71)
    assert write_result(tmp_path, war.list_id, result)
    assert read_list(tmp_path).result == result
    path = tmp_path / LIST_FILE
    data = json.loads(path.read_text())
    data["result"] = {"pick_id": "a" * 32, "code": "found", "at": NOW, "number": 1}
    path.write_text(json.dumps(data))
    assert read_list(tmp_path).result == TargetResult("a" * 32, TargetCode.FOUND, NOW, 1)
