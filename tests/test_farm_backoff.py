"""Farming after an attack that was given up before anything was deployed: it waits 10,
then 30 minutes, and the third such attack in a row stops farming for the run."""

import logging

import pytest
from test_farm import Attacks, Harness, aborted, farm_cfg, messages

from cocbot.attack import AttackResult, AttackStatus
from cocbot.attack_report import Report
from cocbot.farm import FREE_ABORT_WAITS_S, MAX_FREE_ABORTS
from cocbot.state import Screen


@pytest.fixture
def farm_logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


ZOOM = "the enemy village is not known to be zoomed out: nothing is deployed"


def free(reason: str = ZOOM) -> AttackResult:
    return AttackResult(AttackStatus.ABORTED, reason, home=True, committed=False)


def done() -> AttackResult:
    return AttackResult(AttackStatus.DONE, home=True, committed=True)


def test_the_waits():
    assert FREE_ABORT_WAITS_S == (600.0, 1800.0) and MAX_FREE_ABORTS == 3


def test_a_free_abort_waits_ten_then_thirty_minutes_and_the_third_stops(farm_logs):
    h = Harness(farm_cfg(min_interval_s=0, max_attacks_per_hour=60), Attacks(free()))
    h.tick(100.0)
    assert h.attacked == 1 and h.farm.stopped is None
    h.tick(699.0)
    assert h.attacked == 1
    h.tick(700.0)
    assert h.attacked == 2 and h.farm.stopped is None
    h.tick(2499.0)
    assert h.attacked == 2
    h.tick(2500.0)
    assert h.attacked == 3
    assert h.farm.stopped == (
        f"3 attacks in a row were given up before anything was deployed (last: {ZOOM})"
    )
    h.tick(9000.0)
    assert h.attacked == 3
    backoffs = messages(farm_logs, "farm_backoff")
    assert [m.split(" - ")[0] for m in backoffs] == [
        "event=farm_backoff aborts=1 wait_s=600.0",
        "event=farm_backoff aborts=2 wait_s=1800.0",
    ]
    (stopped,) = messages(farm_logs, "farm_stopped")
    assert "no more attacks in this run" in stopped
    # The village chores go on.
    assert len(h.village_calls) == 6


@pytest.mark.parametrize("committed", [False, True])
def test_a_lost_connection_never_ends_farming(farm_logs, committed):
    lost = AttackResult(
        AttackStatus.ABORTED,
        "unexpected screen: connection_lost",
        home=False,
        committed=committed,
        left_on=Screen.CONNECTION_LOST,
    )
    h = Harness(farm_cfg(min_interval_s=0, max_attacks_per_hour=60), Attacks(*[lost] * 4, done()))
    for number, now in enumerate((100.0, 220.0, 340.0, 460.0, 580.0), start=1):
        h.tick(now - 1.0) if number > 1 else None
        assert h.attacked == number - 1
        h.tick(now)
        assert h.attacked == number and h.farm.stopped is None
    assert h.farm.free_aborts == 0
    assert len(messages(farm_logs, "farm_connection_lost")) == 4


def test_a_connection_that_came_back_on_the_way_home_never_ends_farming(farm_logs):
    back = AttackResult(
        AttackStatus.ABORTED,
        "nothing was deployed: no step of the plan put a unit down",
        home=True,
        committed=True,
        reconnected=True,
    )
    h = Harness(farm_cfg(min_interval_s=0, max_attacks_per_hour=60), Attacks(back, back, done()))
    for number, now in enumerate((100.0, 220.0, 340.0), start=1):
        h.tick(now)
        assert h.attacked == number and h.farm.stopped is None
    assert h.farm.free_aborts == 0
    assert len(messages(farm_logs, "farm_connection_lost")) == 2


def test_a_done_attack_starts_the_count_again():
    cfg = farm_cfg(min_interval_s=0, max_attacks_per_hour=60)
    h = Harness(cfg, Attacks(free(), free(), done(), free(), free(), done()))
    for now in (100.0, 700.0, 2500.0, 2510.0, 3110.0, 4910.0):
        h.tick(now)
    assert h.attacked == 6 and h.farm.stopped is None and h.farm.free_aborts == 0


def test_the_wait_is_kept_with_the_interval():
    h = Harness(farm_cfg(min_interval_s=900.0), Attacks(free(), done()))
    h.tick(100.0)
    h.tick(1000.0)  # the interval is over and so is the wait
    assert h.attacked == 2


@pytest.mark.parametrize(
    "result",
    [
        # Not home: the supervisor has to deal with the screen.
        aborted(),
        # Something was deployed: the battle was lost, not merely skipped.
        AttackResult(AttackStatus.ABORTED, "the plan stopped", home=True, committed=True),
        AttackResult(
            AttackStatus.ABORTED, "the plan stopped", home=True, report=Report(deployed={"x": 1})
        ),
    ],
)
def test_any_other_abort_still_stops_farming(result):
    h = Harness(farm_cfg(min_interval_s=0), Attacks(result, done()))
    h.tick(100.0)
    h.tick(5000.0)
    assert h.attacked == 1
    assert h.farm.stopped == f"attack status aborted: {result.reason}"
