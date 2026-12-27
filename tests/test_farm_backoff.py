"""Farming after an attack that was given up before anything was deployed (it waits 10, 30,
then 60 minutes) and after one that was broken off: it goes on once the village is back."""

import logging

import pytest
from test_farm import Attacks, Harness, ScreenSequence, aborted, farm_cfg, messages

from cocbot.attack import AttackResult, AttackStatus
from cocbot.attack_report import Report
from cocbot.errors import ScreenshotError, SessionLocked
from cocbot.farm import Farm
from cocbot.farm_results import AWAY_WAITS_S, BATTLE_S, FREE_ABORT_WAITS_S, MAX_FREE_ABORTS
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
    assert FREE_ABORT_WAITS_S == (600.0, 1800.0, 3600.0) and MAX_FREE_ABORTS == 3
    assert AWAY_WAITS_S == (60.0, 600.0, 1800.0, 3600.0)


def test_a_free_abort_waits_ten_then_thirty_then_sixty_minutes(farm_logs):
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
    for number, now in enumerate((6100.0, 9700.0), start=4):  # an hour each, for good
        h.tick(now - 1.0)
        assert h.attacked == number - 1
        h.tick(now)
        assert h.attacked == number and h.farm.stopped is None
    backoffs = messages(farm_logs, "farm_backoff")
    assert [m.split(" - ")[0] for m in backoffs] == [
        "event=farm_backoff aborts=1 wait_s=600.0",
        "event=farm_backoff aborts=2 wait_s=1800.0",
        *(f"event=farm_backoff aborts={n} wait_s=3600.0" for n in (3, 4, 5)),
    ]
    assert not messages(farm_logs, "farm_stopped")


def test_once_ends_with_the_third_free_abort():
    h = Harness(attacks=Attacks(free()))
    h.farm = Farm(farm_cfg(), 3.0, h.village, h.attacks, h.classifier, once=True)
    for now in (100.0, 120.0, 140.0, 9000.0):
        h.tick(now)
    assert h.attacked == 3 and h.farm.stopped is not None and h.farm.ended == "no_battle"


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


# -- broken off --------------------------------------------------------------------------------

BATTLES = [
    AttackResult(AttackStatus.ABORTED, "the plan stopped", home=True, committed=True),
    AttackResult(AttackStatus.ABORTED, "no way home", home=False, committed=True),
    AttackResult(
        AttackStatus.ABORTED, "the plan stopped", home=True, report=Report(deployed={"x": 1})
    ),
]


def quick(*results) -> Harness:
    return Harness(farm_cfg(min_interval_s=0, max_attacks_per_hour=60), Attacks(*results))


def test_farming_waits_for_the_village_and_goes_on_a_minute_later(farm_logs):
    h = quick(aborted("button 'attack' cannot be tapped (screen: unknown)"), done())
    h.tick(100.0)
    assert h.farm.stopped is None
    (line,) = messages(farm_logs, "farm_broken_off")
    assert line == (
        "event=farm_broken_off count=1 wait_s=60.0 - attack status aborted: button 'attack' "
        "cannot be tapped (screen: unknown); farming goes on once the village is shown again"
    )
    assert h.farm.free_s(101.0, h.state.resources) == 60.0
    for now in (102.0, 2000.0):
        h.tick(now, Screen.UNKNOWN)  # however long another screen is shown
    h.tick(2002.0)
    assert messages(farm_logs, "farm_village_back") == ["event=farm_village_back wait_s=60.0"]
    h.tick(2061.0)
    assert h.attacked == 1
    h.tick(2062.0)
    assert h.attacked == 2 and h.farm.broken_off == 0


def test_every_one_in_a_row_waits_longer_and_none_is_the_last():
    h = quick(aborted())
    now = 100.0
    for number, wait in enumerate((*AWAY_WAITS_S, AWAY_WAITS_S[-1]), start=1):
        h.tick(now)
        assert (h.attacked, h.farm.broken_off, h.farm.stopped) == (number, number, None)
        h.tick(now + 2.0)
        h.tick(now + 1.0 + wait)
        assert h.attacked == number
        now += 2.0 + wait


@pytest.mark.parametrize("result", BATTLES)
def test_after_a_battle_the_wait_outlasts_any_battle(result):
    h = quick(result, done())
    h.tick(100.0)
    for now in range(102, 400, 20):
        h.tick(float(now), Screen.BATTLE_ACTIVE)
    h.tick(400.0)
    h.tick(399.0 + BATTLE_S)
    assert h.attacked == 1 and h.farm.stopped is None
    h.tick(400.0 + BATTLE_S)
    assert h.attacked == 2


def test_a_longer_wait_from_before_is_kept():
    h = quick(free(), done())
    h.farm._classifier = ScreenSequence(Screen.UNKNOWN)
    h.tick(100.0)
    h.tick(102.0)
    assert h.farm.broken_off == 1 and h.farm.resume_at == 700.0


def test_an_error_that_does_not_end_the_run_does_not_end_farming():
    h = quick(done(), ScreenshotError("no picture"), done())
    h.tick(100.0)
    with pytest.raises(ScreenshotError):
        h.tick(110.0)
    assert h.farm.stopped is None and not h.farm.outlook().last_done
    h.tick(112.0)
    h.tick(112.0 + BATTLE_S)
    assert h.attacked == 3 and h.farm.outlook().last_done


def test_a_locked_session_is_not_broken_off():
    h = quick(SessionLocked("locked"), done())
    with pytest.raises(SessionLocked):
        h.tick(100.0)
    h.tick(102.0)
    assert h.attacked == 2 and h.farm.broken_off == 0 and h.farm.outlook().last_done


@pytest.mark.parametrize(("result", "end"), [(aborted(), "no_battle"), (BATTLES[1], "done")])
def test_once_is_over_when_its_attack_is_broken_off(result, end):
    h = quick(result, done())
    h.farm = Farm(farm_cfg(), 3.0, h.village, h.attacks, h.classifier, once=True)
    h.tick(100.0)
    h.tick(5000.0)
    assert h.attacked == 1 and h.farm.ended == end
    assert h.farm.stopped == f"attack status aborted: {result.reason}"
