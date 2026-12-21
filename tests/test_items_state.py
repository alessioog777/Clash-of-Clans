"""The potion log: when the bot last used each potion, kept across runs."""

import pytest

from cocbot.items_state import POTIONS, PotionLog


class Wall:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def test_a_used_potion_is_known_to_the_next_run(tmp_path):
    wall, path = Wall(), tmp_path / "logs" / "items_used.json"
    PotionLog(path, wall=wall).record("power_potion")
    wall.now += 600.0
    # Another process: its monotonic clock starts elsewhere.
    assert PotionLog(path, wall=wall).used_at(now=5.0) == {"power_potion": -595.0}


def test_no_log_file_means_no_potion_used(tmp_path):
    assert PotionLog(tmp_path / "items_used.json", wall=Wall()).used_at(now=1.0) == {}


def test_an_unreadable_log_counts_every_potion_as_just_used(tmp_path):
    path = tmp_path / "items_used.json"
    path.write_text("{not json", encoding="utf-8")
    assert PotionLog(path, wall=Wall()).used_at(now=7.0) == dict.fromkeys(POTIONS, 7.0)
    path.write_text('{"power_potion": "soon"}', encoding="utf-8")
    assert PotionLog(path, wall=Wall()).used_at(now=7.0) == dict.fromkeys(POTIONS, 7.0)


def test_a_time_in_the_future_counts_as_now(tmp_path):
    wall, path = Wall(), tmp_path / "items_used.json"
    path.write_text('{"hero_potion": 9e12, "sell": 1}', encoding="utf-8")
    assert PotionLog(path, wall=wall).used_at(now=3.0) == {"hero_potion": 3.0}


def test_a_log_that_cannot_be_written_raises_and_keeps_nothing(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("", encoding="utf-8")
    log = PotionLog(blocker / "items_used.json", wall=Wall())
    with pytest.raises(OSError):
        log.record("power_potion")
    assert log.used_at(now=1.0) == {}
