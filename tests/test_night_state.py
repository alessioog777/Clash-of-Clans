import json
import time

import pytest

from cocbot.night_state import BOOST_EVERY_S, FILE_NAME, NightLog, night_log


class Wall:
    now = time.mktime((2026, 12, 23, 20, 0, 0, 0, 0, -1))

    def __call__(self):
        return self.now


def test_battles_count_per_local_day_and_survive_a_restart(tmp_path):
    wall = Wall()
    path = tmp_path / "logs" / FILE_NAME
    memory = NightLog(path, wall=wall)
    memory.battle()
    memory.battle()
    assert NightLog(path, wall=wall).battles_today() == 2
    wall.now += 5 * 3600  # after midnight
    memory = NightLog(path, wall=wall)
    assert memory.battles_today() == 0
    memory.battle()
    assert memory.battles_today() == 1


def test_the_boost_is_due_once_in_22_hours(tmp_path):
    wall = Wall()
    memory = NightLog(tmp_path / FILE_NAME, wall=wall)
    assert memory.boost_due()
    memory.boosted()
    wall.now += BOOST_EVERY_S - 1
    assert not NightLog(tmp_path / FILE_NAME, wall=wall).boost_due()
    wall.now += 1
    assert memory.boost_due()


def test_the_turn_of_the_other_army_survives_a_restart(tmp_path):
    turns = [NightLog(tmp_path / FILE_NAME).troops_turn(3) for _ in range(6)]
    assert turns == [False, False, True] * 2
    # A file of an older version has no such count.
    raw = json.loads((tmp_path / FILE_NAME).read_text(encoding="utf-8"))
    del raw["troop_battles"]
    (tmp_path / FILE_NAME).write_text(json.dumps(raw), encoding="utf-8")
    memory = NightLog(tmp_path / FILE_NAME)
    assert memory.battles_today() == 0 and not memory.troops_turn(2) and memory.troops_turn(2)


def test_the_wait_of_the_hero_is_counted_across_runs(tmp_path):
    path = tmp_path / "night.json"
    turns = [NightLog(path).hold_turn(3) for _ in range(6)]
    assert turns == [False, False, True] * 2


def test_the_wait_of_the_witches_has_a_count_of_its_own(tmp_path):
    memory = NightLog(tmp_path / FILE_NAME)
    assert not memory.witches_turn(2) and not memory.troops_turn(2)
    memory = NightLog(tmp_path / FILE_NAME)
    assert memory.witches_turn(2) and memory.troops_turn(2)


@pytest.mark.parametrize("text", ["{", "[]", json.dumps({"battles": 1})])
def test_an_unreadable_file_allows_nothing_today(tmp_path, text):
    (tmp_path / FILE_NAME).write_text(text, encoding="utf-8")
    memory = night_log(tmp_path)
    assert memory.battles_today() > 20 and not memory.boost_due()


def test_what_cannot_be_written_is_not_noted(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    memory = NightLog(blocker / FILE_NAME)
    with pytest.raises(OSError):
        memory.bought("cannon")
    with pytest.raises(OSError):
        memory.battle()
    assert memory.purchases == () and memory.battles_today() == 0


def test_purchases_are_kept_in_order(tmp_path):
    memory = night_log(tmp_path)
    for i in range(60):
        memory.bought(f"wall {i}")
    memory.trip()
    again = night_log(tmp_path)
    assert len(again.purchases) == 50 and again.purchases[-1] == "wall 59"
    assert again.last_trip > 0
