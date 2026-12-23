"""What the obstacle routine remembers, over restarts too."""

import json

import pytest
from obstacles_game import log_at

from cocbot.obstacles_state import DAY_S, ObstacleLog


class Wall:
    now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def wall():
    return Wall()


def test_removals_count_for_24_hours_over_a_restart(tmp_path, wall):
    log = log_at(tmp_path, wall)
    log.record_removal()
    wall.now += DAY_S / 2
    log.record_removal()
    again = log_at(tmp_path, wall)
    assert again.removed_today() == 2
    wall.now += DAY_S / 2
    assert again.removed_today() == 1
    wall.now += DAY_S / 2
    assert again.removed_today() == 0


def test_a_removal_that_cannot_be_written_is_an_error(tmp_path, wall, monkeypatch):
    log = log_at(tmp_path, wall)

    def refuse(*_):
        raise OSError("disk full")

    monkeypatch.setattr("cocbot.obstacles_state.os.replace", refuse)
    with pytest.raises(OSError):
        log.record_removal()
    assert log.removed_today() == 0
    log.reject("bush", (1, 1), "not_obstacle")  # only a warning
    assert log.rejected("bush", (1, 1), dry_run=False) == "not_obstacle"


@pytest.mark.parametrize("text", ["", "[]", '{"removed": "x"}', '{"removed": [], "rejected": [1]}'])
def test_an_unreadable_file_counts_as_the_daily_limit_for_a_day(tmp_path, wall, text):
    (tmp_path / "obstacles.json").write_text(text, encoding="utf-8")
    assert log_at(tmp_path, wall).removed_today() >= 100
    wall.now += DAY_S - 1
    assert log_at(tmp_path, wall).removed_today() >= 100
    wall.now += 1
    assert log_at(tmp_path, wall).removed_today() == 0


def test_a_time_in_the_future_counts_as_now(tmp_path, wall):
    path = tmp_path / "obstacles.json"
    path.write_text(json.dumps({"removed": [wall.now + 9e9], "rejected": []}), encoding="utf-8")
    log = log_at(tmp_path, wall)
    assert log.removed_today() == 1
    wall.now += DAY_S
    assert log.removed_today() == 0


def test_a_rejected_point_is_known_nearby_for_its_time(tmp_path, wall):
    log_at(tmp_path, wall).reject("bush", (100, 200), "not_obstacle")
    log = log_at(tmp_path, wall)
    assert log.rejected("bush", (108, 192), dry_run=False) == "not_obstacle"
    assert log.rejected("tree", (100, 200), dry_run=False) == "not_obstacle"
    assert log.rejected("bush", (109, 200), dry_run=False) == ""
    wall.now += 7 * DAY_S
    assert log.rejected("bush", (100, 200), dry_run=False) == ""


def test_an_unknown_title_covers_its_kind_until_a_title_is_known(wall):
    log = ObstacleLog(None, wall=wall)
    log.reject("tree", (100, 200), "unknown_title")
    assert log.rejected("tree", (900, 600), dry_run=False) == "unknown_title"
    assert log.rejected("log", (900, 600), dry_run=False) == ""
    assert log.rejected("tree", (100, 200), ["tree"], dry_run=False) == ""
    # A kind that has titles: only the point.
    log.reject("bush", (300, 300), "unknown_title", ["bush"])
    assert log.rejected("bush", (300, 300), ["bush"], dry_run=False) == "unknown_title"
    assert log.rejected("bush", (400, 300), ["bush"], dry_run=False) == ""


def test_a_dry_run_leaves_nothing_for_a_live_one(wall):
    log = ObstacleLog(None, wall=wall)
    log.reject("bush", (100, 200), "dry_run")
    assert log.rejected("bush", (100, 200), dry_run=True) == "dry_run"
    assert log.rejected("bush", (100, 200), dry_run=False) == ""


@pytest.mark.parametrize("reason", ["over_price", "no_storage", "not_ready"])
def test_passing_reasons_are_not_remembered(wall, reason):
    log = ObstacleLog(None, wall=wall)
    log.reject("bush", (100, 200), reason)
    assert log.rejected("bush", (100, 200), dry_run=False) == ""
