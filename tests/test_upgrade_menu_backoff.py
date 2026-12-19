"""A menu call aborted for free (nothing confirmed, back home) waits 10, then 30 minutes;
the third in a row stops the menu; a call that goes on starts the count again. Any other
abort still stops the menu at once."""

import logging
from types import SimpleNamespace

import pytest
from test_upgrade_menu_run import DONE, MenuCalls, menu_cfg
from test_upgrade_run import cfg

from cocbot.state import GameState, Resources
from cocbot.upgrade_menu_run import FREE_ABORT_WAITS_S, MenuScheduler
from cocbot.upgrade_result import MenuResult, UpgradeStatus

FREE = MenuResult(
    UpgradeStatus.ABORTED,
    reason="the page was not read twice alike",
    taps=("menu_open", "menu_page", "menu_x"),
    free_abort=True,
)
BUDGET = MenuResult(UpgradeStatus.ABORTED, reason="no menu_page left", taps=("menu_open",))
SKIPPED = MenuResult(UpgradeStatus.SKIPPED, reason="no free builder")


@pytest.fixture
def scheduler(window_config):
    def make(*results):
        calls = MenuCalls(*results)
        return MenuScheduler(menu_cfg(cfg(window_config)), calls, min_interval_s=60)

    return make


def ctx(now):
    return SimpleNamespace(now=now, device=None, state=GameState(resources=Resources()))


def run(menu, now):
    """The step at ``now`` if the menu may run then; why not otherwise."""
    why = menu.not_now(ctx(now))
    if why is None:
        menu.step(ctx(now))
    return why


def test_free_aborts_wait_ten_then_thirty_minutes_and_the_third_stops(scheduler, caplog):
    caplog.set_level(logging.INFO)
    menu = scheduler(FREE)
    assert run(menu, 0.0) is None
    assert (menu.free_aborts, menu.resume_at, menu.stopped) == (1, FREE_ABORT_WAITS_S[0], None)
    assert run(menu, 599.0) == "menu_backoff"
    assert run(menu, 600.0) is None
    assert (menu.free_aborts, menu.resume_at) == (2, 600.0 + FREE_ABORT_WAITS_S[1])
    assert run(menu, 2399.0) == "menu_backoff"
    assert run(menu, 2400.0) is None
    assert menu.free_aborts == 3 and menu.stopped is not None
    assert "3 calls in a row" in menu.stopped and run(menu, 9999.0) == "menu_stopped"
    assert caplog.text.count("event=menu_backoff") == 2


@pytest.mark.parametrize("between", [DONE, SKIPPED])
def test_a_call_that_goes_on_starts_the_count_again(scheduler, between):
    menu = scheduler(FREE, FREE, between, FREE, FREE)
    for now in (0.0, 600.0, 2400.0, 2500.0, 3100.0):
        assert run(menu, now) is None
    assert (menu.free_aborts, menu.stopped) == (2, None)


def test_an_abort_that_is_not_free_still_stops_the_menu(scheduler):
    menu = scheduler(BUDGET)
    run(menu, 0.0)
    assert menu.stopped is not None and menu.free_aborts == 0


def test_an_abort_after_a_confirm_is_never_free(scheduler):
    confirmed = MenuResult(
        UpgradeStatus.ABORTED, taps=("menu_open", "menu_confirm"), free_abort=False
    )
    menu = scheduler(confirmed)
    run(menu, 0.0)
    assert menu.stopped is not None
