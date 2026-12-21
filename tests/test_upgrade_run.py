"""Upgrading in ``cocbot run --upgrade``: when a call starts, when upgrading stops, and
what happens to a stray upgrade dialog with and without the flag."""

import logging
from dataclasses import replace

import frames
import pytest
import upgrade_rig
from fakes import FakeDevice

from cocbot.cli import build_parser
from cocbot.errors import ScreenshotError
from cocbot.handlers import build_registry
from cocbot.state import GameState, Resources, Screen
from cocbot.supervisor import _TRANSIENT_SCREENS, TickContext, handle_unknown
from cocbot.upgrade import UpgradeResult, UpgradeStatus
from cocbot.upgrade_backoff import (
    IDLE_ZOOM_BACKOFF_S,
    MAX_BACKOFF_S,
    MAX_IDLE_BACKOFFS,
    MAX_IDLE_ZOOMS,
    MAX_NO_BUTTON_CALLS,
    NO_BUTTON_BACKOFF_S,
)
from cocbot.upgrade_run import Upgrader, make_upgrader
from cocbot.vision import Classification

SETTLE_S = 3.0
FULL = 14_000_000


class Screens:
    def __init__(self, *screens: Screen) -> None:
        self.screens = list(screens) or [Screen.VILLAGE]
        self.calls = 0
        self.has_definitions = True

    def classify(self, frame) -> Classification:
        screen = self.screens[min(self.calls, len(self.screens) - 1)]
        self.calls += 1
        return Classification(screen, 1.0, ())


PAID = ("wall", "upgrade_button", "confirm", "deselect")


class Calls:
    def __init__(self, *results) -> None:
        self.results = list(results) or [
            UpgradeResult(UpgradeStatus.DONE, price=1, spent=1, taps=PAID)
        ]
        self.devices: list[object] = []

    def __call__(self, device) -> UpgradeResult:
        item = self.results[min(len(self.devices), len(self.results) - 1)]
        self.devices.append(device)
        if isinstance(item, BaseException):
            raise item
        return item


def cfg(window_config, **upgrade):
    farm = replace(window_config.farm, gold_capacity=FULL)
    village = replace(window_config.village, settle_s=SETTLE_S)
    settings = {"town_hall_level": 12, "min_interval_s": 60.0, **upgrade}
    return replace(
        window_config,
        farm=farm,
        village=village,
        upgrade=replace(window_config.upgrade, **settings),
    )


class Harness:
    def __init__(self, config, calls=None, screens=None, cost_cap=1_500_000, closer=None):
        self.calls = calls or Calls()
        self.state = GameState(resources=Resources(gold=FULL))
        self.device = FakeDevice([frames.village_frame(1)], frames.SIZE)
        self.upgrader = Upgrader(
            config, self.calls, screens or Screens(), cost_cap=cost_cap, close_dialog=closer
        )

    def ctx(self, now, screen=Screen.VILLAGE):
        if self.state.screen_since is None or self.state.screen is not screen:
            self.state.update_screen(screen, 1.0, now - 10.0)
        self.state.update_screen(screen, 1.0, now)
        return TickContext(
            self.device,
            None,
            self.state,
            frames.village_frame(1),
            Classification(screen, 1.0, ()),
            now,
        )

    def tick(self, now, screen=Screen.VILLAGE):
        self.upgrader.handle(self.ctx(now, screen))

    def refill(self, gold=FULL):
        self.state.resources = Resources(gold=gold)


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot.upgrade")
    return caplog


def test_a_full_gold_storage_starts_one_call_and_forgets_the_storages(window_config):
    rig = Harness(cfg(window_config))
    rig.tick(100.0)
    assert len(rig.calls.devices) == 1
    assert rig.state.resources.gold is None
    assert rig.upgrader.stopped is None


def test_the_wait_reasons_are_logged_once_per_change(window_config, logs):
    rig = Harness(cfg(window_config))
    rig.state.resources = Resources(gold=None)
    rig.tick(100.0)
    rig.tick(101.0)
    rig.refill(FULL // 2)
    rig.tick(102.0)
    waits = [r.getMessage() for r in logs.records if "upgrade_wait" in r.getMessage()]
    assert len(waits) == 2
    assert "resources_unknown" in waits[0] and "not_full" in waits[1]
    assert rig.calls.devices == []


@pytest.mark.parametrize(
    ("setup", "reason"),
    [
        (lambda h: setattr(h.state, "screen_since", 99.5), "settling"),
        (lambda h: setattr(h.state, "last_collect_at", 100.0), "collected"),
        (lambda h: setattr(h.upgrader, "stopped", "x"), "stopped"),
        (lambda h: h.refill(None), "resources_unknown"),
        (lambda h: h.refill(FULL // 2), "not_full"),
    ],
)
def test_no_call_while_a_wait_reason_holds(window_config, setup, reason):
    rig = Harness(cfg(window_config))
    ctx = rig.ctx(100.0)
    setup(rig)
    assert rig.upgrader.not_now(ctx) == reason


def test_below_the_cost_cap_and_an_unset_town_hall_wait(window_config):
    rig = Harness(cfg(window_config), cost_cap=FULL + 1)
    assert rig.upgrader.not_now(rig.ctx(100.0)) == "below_cost_cap"
    rig = Harness(cfg(window_config), cost_cap=None)
    assert rig.upgrader.not_now(rig.ctx(100.0)) == "town_hall_unset"


def test_the_interval_and_the_limits_hold(window_config):
    rig = Harness(cfg(window_config, max_upgrades=2, max_upgrades_per_hour=2))
    rig.tick(100.0)
    rig.refill()
    assert rig.upgrader.not_now(rig.ctx(130.0)) == "interval"
    rig.tick(200.0)
    rig.refill()
    assert rig.upgrader.not_now(rig.ctx(400.0)) == "run_limit"
    rig = Harness(cfg(window_config, max_upgrades=5, max_upgrades_per_hour=1))
    rig.tick(100.0)
    rig.refill()
    assert rig.upgrader.not_now(rig.ctx(200.0)) == "hour_limit"
    assert rig.upgrader.not_now(rig.ctx(3800.0)) is None


@pytest.mark.parametrize(
    "status",
    [
        UpgradeStatus.ABORTED,
        UpgradeStatus.STUCK,
        UpgradeStatus.UNVERIFIED,
        UpgradeStatus.NOT_HOME,
    ],
)
def test_upgrading_stops_after_a_call_that_did_not_go_to_plan(window_config, status, logs):
    rig = Harness(cfg(window_config), Calls(UpgradeResult(status, reason="r")))
    rig.tick(100.0)
    assert rig.upgrader.stopped is not None
    assert "upgrade_stopped" in logs.text
    rig.refill()
    rig.tick(1000.0)
    assert len(rig.calls.devices) == 1


def test_a_dry_run_call_ends_upgrading_quietly(window_config, logs):
    rig = Harness(cfg(window_config), Calls(UpgradeResult(UpgradeStatus.DRY_RUN, reason="r")))
    rig.tick(100.0)
    assert rig.upgrader.stopped == "dry run"
    assert "upgrade_dry_run_done" in logs.text
    assert "upgrade_stopped" not in logs.text
    assert not [r for r in logs.records if r.levelno >= logging.WARNING]
    rig.refill()
    rig.tick(1000.0)
    assert len(rig.calls.devices) == 1


def test_skipped_calls_do_not_use_up_the_upgrade_limits(window_config):
    skipped = UpgradeResult(UpgradeStatus.SKIPPED, reason="no free builder")
    paid = UpgradeResult(UpgradeStatus.DONE, price=1, spent=1, taps=PAID)
    calls = Calls(skipped, skipped, skipped, paid)
    rig = Harness(cfg(window_config, max_upgrades=1, max_upgrades_per_hour=1), calls)
    for now in (100.0, 200.0, 300.0, 400.0):
        rig.refill()
        rig.tick(now)
    assert len(calls.devices) == 4
    assert (rig.upgrader.started, rig.upgrader.upgraded) == ([100.0, 200.0, 300.0, 400.0], [400.0])
    rig.refill()
    assert rig.upgrader.not_now(rig.ctx(500.0)) == "run_limit"


def test_an_unverified_confirm_counts_as_an_upgrade(window_config):
    sent = UpgradeResult(UpgradeStatus.UNVERIFIED, taps=PAID[:3])
    rig = Harness(cfg(window_config), Calls(sent))
    rig.tick(100.0)
    assert rig.upgrader.upgraded == [100.0]


ZOOMED = ("zoom", "zoom", "zoom", "zoom")


IDLE = UpgradeResult(UpgradeStatus.SKIPPED, reason="the view is not ok", taps=ZOOMED)


def test_three_skipped_calls_in_a_row_that_only_turned_the_wheel_back_off(window_config, logs):
    early = UpgradeResult(UpgradeStatus.SKIPPED, reason="no free builder")
    tried = UpgradeResult(UpgradeStatus.SKIPPED, reason="w1: bar", taps=(*ZOOMED, "wall"))
    calls = Calls(IDLE, IDLE, early, tried, IDLE, IDLE, IDLE, IDLE)
    rig = Harness(cfg(window_config), calls)
    counts = []
    for now in range(100, 900, 100):
        rig.refill()
        rig.tick(float(now))
        counts.append(rig.upgrader.idle_zooms)
    # A call without a wheel turn leaves the count, a wall tap resets it; the third in a
    # row makes the next call wait IDLE_ZOOM_BACKOFF_S (live 21.12.: it stopped walls).
    assert counts == [1, 2, 2, 0, 1, 2, 0, 0]
    assert len(calls.devices) == 7
    assert (rig.upgrader.stopped, rig.upgrader.idle_backoffs) == (None, 1)
    assert "event=upgrade_idle_backoff waits=1 wait_s=1800" in logs.text
    assert "upgrade_stopped" not in logs.text
    rig.refill()
    assert rig.upgrader.not_now(rig.ctx(700.0 + IDLE_ZOOM_BACKOFF_S - 1)) == "idle_zoom_backoff"
    rig.tick(700.0 + IDLE_ZOOM_BACKOFF_S)
    assert (len(calls.devices), rig.upgrader.idle_zooms) == (8, 1)


def test_the_third_idle_backoff_in_a_row_stops_upgrading(window_config, logs):
    calls = Calls(*([IDLE] * (MAX_IDLE_ZOOMS * MAX_IDLE_BACKOFFS + 1)))
    rig = Harness(cfg(window_config), calls)
    now = 100.0
    for _ in range(MAX_IDLE_ZOOMS * MAX_IDLE_BACKOFFS + 1):
        rig.refill()
        rig.tick(now)
        now += IDLE_ZOOM_BACKOFF_S
    assert len(calls.devices) == MAX_IDLE_ZOOMS * MAX_IDLE_BACKOFFS
    assert logs.text.count("upgrade_idle_backoff") == MAX_IDLE_BACKOFFS - 1
    assert rig.upgrader.stopped == (
        "3 calls in a row turned the wheel and tapped no wall (last: the view is not ok),"
        " 3 times in a row"
    )
    assert logs.text.count("upgrade_stopped") == 1


def test_a_wall_tap_between_idle_backoffs_resets_them(window_config):
    tried = UpgradeResult(UpgradeStatus.SKIPPED, reason="w1: bar", taps=(*ZOOMED, "wall"))
    calls = Calls(IDLE, IDLE, IDLE, tried, IDLE, IDLE, IDLE)
    rig = Harness(cfg(window_config), calls)
    now = 100.0
    for _ in range(7):
        rig.refill()
        rig.tick(now)
        now += IDLE_ZOOM_BACKOFF_S
    assert (rig.upgrader.stopped, rig.upgrader.idle_backoffs, rig.upgrader.idle_wait) == (
        None,
        1,
        True,
    )


NO_BUTTON = UpgradeResult(
    UpgradeStatus.SKIPPED,
    reason="wall w2 showed no elixir button",
    taps=(*ZOOMED, "wall", "deselect", "wall", "deselect"),
    no_button=True,
)


def test_a_wall_without_a_button_goes_on_after_a_growing_wait_and_stops_the_third_time(
    window_config, logs
):
    rig = Harness(cfg(window_config), Calls(NO_BUTTON))
    rig.tick(100.0)
    # Back home with the wall deselected: upgrading goes on, after NO_BUTTON_BACKOFF_S.
    assert (rig.upgrader.stopped, rig.upgrader.no_button_calls) == (None, 1)
    assert "event=upgrade_no_button_backoff calls=1 wait_s=600" in logs.text
    rig.refill()
    assert rig.upgrader.not_now(rig.ctx(100.0 + NO_BUTTON_BACKOFF_S - 1)) == "no_button_backoff"
    rig.tick(100.0 + NO_BUTTON_BACKOFF_S)
    assert (len(rig.calls.devices), rig.upgrader.no_button_calls) == (2, 2)
    second = rig.upgrader.started[-1]
    rig.refill()
    assert rig.upgrader.not_now(rig.ctx(second + 2 * NO_BUTTON_BACKOFF_S - 1)) is not None
    rig.tick(second + 2 * NO_BUTTON_BACKOFF_S)
    assert len(rig.calls.devices) == 3
    assert rig.upgrader.stopped == f"{MAX_NO_BUTTON_CALLS} calls in a row found no upgrade button"


def test_a_call_that_tapped_an_upgrade_button_ends_the_backoff(window_config):
    paid = UpgradeResult(UpgradeStatus.DONE, price=1, spent=1, taps=PAID, no_button=True)
    rig = Harness(cfg(window_config), Calls(NO_BUTTON, paid, NO_BUTTON))
    for now in (100.0, 100.0 + NO_BUTTON_BACKOFF_S, 200.0 + NO_BUTTON_BACKOFF_S):
        rig.refill()
        rig.tick(now)
    assert len(rig.calls.devices) == 3
    assert (rig.upgrader.stopped, rig.upgrader.no_button_calls) == (None, 1)


MAXED = UpgradeResult(
    UpgradeStatus.SKIPPED,
    reason="wall w2 is at level 13, the town hall's last",
    taps=(*ZOOMED, "wall", "deselect", "wall", "deselect"),
    maxed=2,
)


def test_maxed_walls_back_off_after_four_in_a_row_and_never_stop(window_config, logs):
    rig = Harness(cfg(window_config), Calls(MAXED))
    rig.tick(100.0)
    assert (rig.upgrader.maxed_in_row, rig.upgrader.backoff_s()) == (2, 0.0)
    rig.refill()
    rig.tick(200.0)
    assert (rig.upgrader.maxed_in_row, rig.upgrader.backoff_s()) == (4, NO_BUTTON_BACKOFF_S)
    assert "event=upgrade_maxed_backoff walls=4 wait_s=600" in logs.text
    rig.refill()
    assert rig.upgrader.not_now(rig.ctx(200.0 + NO_BUTTON_BACKOFF_S - 1)) == "maxed_backoff"
    for now in (200.0 + NO_BUTTON_BACKOFF_S, 200.0 + 2 * NO_BUTTON_BACKOFF_S):
        rig.refill()
        rig.tick(now)
    assert len(rig.calls.devices) == 4
    assert (rig.upgrader.maxed_in_row, rig.upgrader.backoff_s()) == (8, 2 * NO_BUTTON_BACKOFF_S)
    assert rig.upgrader.stopped is None
    rig.upgrader.maxed_in_row = 400
    assert rig.upgrader.backoff_s() == MAX_BACKOFF_S


def test_a_paid_wall_ends_the_maxed_backoff(window_config):
    rig = Harness(
        cfg(window_config), Calls(MAXED, MAXED, UpgradeResult(UpgradeStatus.DONE, taps=PAID))
    )
    for now in (100.0, 200.0, 200.0 + NO_BUTTON_BACKOFF_S):
        rig.refill()
        rig.tick(now)
    assert len(rig.calls.devices) == 3
    assert (rig.upgrader.maxed_in_row, rig.upgrader.backoff_s()) == (0, 0.0)


def test_a_wall_left_selected_still_stops_upgrading(window_config):
    left = replace(NO_BUTTON, status=UpgradeStatus.NOT_HOME)
    rig = Harness(cfg(window_config), Calls(left))
    rig.tick(100.0)
    assert rig.upgrader.stopped.startswith("upgrade status not_home")


def test_a_skipped_call_goes_on_and_the_village_is_verified(window_config):
    rig = Harness(cfg(window_config), Calls(UpgradeResult(UpgradeStatus.SKIPPED)))
    rig.tick(100.0)
    assert rig.upgrader.stopped is None
    rig = Harness(
        cfg(window_config), Calls(UpgradeResult(UpgradeStatus.DONE)), Screens(Screen.POPUP)
    )
    rig.tick(100.0)
    assert "popup" in rig.upgrader.stopped


def test_an_error_in_a_call_stops_upgrading_and_is_raised(window_config):
    rig = Harness(cfg(window_config), Calls(ScreenshotError("gone")))
    with pytest.raises(ScreenshotError):
        rig.tick(100.0)
    assert "gone" in rig.upgrader.stopped


def test_wrap_does_the_village_chores_first(window_config):
    rig = Harness(cfg(window_config))
    order: list[str] = []
    handler = rig.upgrader.wrap(lambda ctx: order.append("village"))
    rig.upgrader._start = lambda device: (
        order.append("upgrade") or UpgradeResult(UpgradeStatus.SKIPPED)
    )
    handler(rig.ctx(100.0))
    assert order == ["village", "upgrade"]


def test_the_dialog_handler_closes_only_through_the_closer(window_config):
    closed: list[object] = []
    rig = Harness(cfg(window_config), closer=lambda device: closed.append(device) or True)
    rig.upgrader.handle_dialog(rig.ctx(100.0, Screen.UPGRADE_DIALOG))
    assert closed == [rig.device]
    rig.upgrader.handle_dialog(rig.ctx(101.0, Screen.VILLAGE))
    assert len(closed) == 1


# -- the wiring --------------------------------------------------------------------------


def test_the_run_parser_knows_upgrade():
    assert build_parser().parse_args(["run", "--upgrade"]).upgrade is True
    assert build_parser().parse_args(["run"]).upgrade is False


def test_without_the_flag_nothing_acts_on_an_upgrade_dialog(window_config):
    registry = build_registry(window_config, frames.shipped_classifier(), sleep=lambda s: None)
    # The default handler waits: no input.
    assert registry.get(Screen.UPGRADE_DIALOG) is handle_unknown
    assert Screen.UPGRADE_DIALOG in _TRANSIENT_SCREENS


def test_with_the_flag_the_dialog_handler_is_the_upgraders(window_config):
    upgrader = make_upgrader(cfg(window_config), frames.shipped_classifier(), sleep=lambda s: None)
    registry = build_registry(
        window_config, frames.shipped_classifier(), sleep=lambda s: None, upgrade=upgrader
    )
    assert registry.get(Screen.UPGRADE_DIALOG) == upgrader.handle_dialog
    assert registry.get(Screen.VILLAGE) is not None


def test_make_upgrader_checks_the_files_before_the_run(window_config, tmp_path):
    broken = tmp_path / "config" / "upgrade.toml"
    broken.write_text("frame_size = [1200, 750]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing key"):
        make_upgrader(cfg(window_config), frames.shipped_classifier())


def test_the_stray_dialog_is_closed_once_per_run(window_config):
    upgrader = make_upgrader(cfg(window_config), frames.shipped_classifier(), sleep=lambda s: None)
    game = upgrade_rig.Game(state="dialog")
    rig = Harness(cfg(window_config))
    rig.device = game
    upgrader.handle_dialog(rig.ctx(100.0, Screen.UPGRADE_DIALOG))
    game.state = "dialog"
    upgrader.handle_dialog(rig.ctx(200.0, Screen.UPGRADE_DIALOG))
    assert game.taps == [upgrade_rig.DIALOG_X_POINT]
