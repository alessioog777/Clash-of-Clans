"""The screen handlers of ``cocbot run`` in a supervisor wired to fakes."""

import logging
from dataclasses import replace

import frames
import pytest
from fakes import FakeDevice, FakeSession
from supervisor_rig import Rig, events

from cocbot.errors import InputError, WatchdogGaveUp
from cocbot.geometry import Point
from cocbot.handlers import (
    DryRunDevice,
    DryRunSession,
    TapLimiter,
    build_registry,
    handle_loading,
    handle_village_without_layout,
)
from cocbot.state import Resources, Screen
from cocbot.supervisor import handle_unknown
from cocbot.watchdog import Action

GOLD_AT = Point(450, 260)


shipped_classifier = frames.classifier_of


@pytest.fixture
def rig(window_config, clock):
    def build(frame_list, config=window_config, **kwargs) -> Rig:
        classifier = shipped_classifier(config)
        registry = build_registry(config, classifier, sleep=clock.sleep)
        result = Rig(
            config,
            clock,
            frames=frame_list,
            classifier=classifier,
            registry=registry,
            size=frames.SIZE,
            **kwargs,
        )
        result.supervisor.startup()
        return result

    return build


def taps(device: FakeDevice) -> list[Point]:
    return [action[1] for action in device.actions if action[0] == "tap"]


def no_dialog_restart(config):
    return replace(config, watchdog=replace(config.watchdog, dialog_restart_taps=0))


def test_tap_limiter():
    limiter = TapLimiter(20)
    assert limiter.allow("a", 100.0) is True
    assert limiter.allow("a", 100.0) is False
    assert limiter.allow("a", 119.9) is False
    assert limiter.allow("b", 101.0) is True  # keys are independent
    assert limiter.allow("a", 120.0) is True
    assert limiter.allow("a", 139.0) is False  # the allowed call restarted the interval
    with pytest.raises(ValueError):
        TapLimiter(0)


def test_the_inactivity_dialog_is_tapped_once_per_cooldown(rig, supervisor_logs):
    r = rig([frames.dialog_frame(seed) for seed in range(4)])
    r.ticks(10)  # t = 0 .. 18
    assert taps(r.device) == [frames.DIALOG_TAP]
    r.ticks(1)  # t = 20
    assert taps(r.device) == [frames.DIALOG_TAP] * 2
    r.ticks(9)  # t = 22 .. 38
    assert len(taps(r.device)) == 2
    records = events(supervisor_logs, "dialog_tap")
    assert [record.levelno for record in records] == [logging.INFO] * 2
    assert records[0].getMessage() == "event=dialog_tap screen=disconnected x=419 y=427"
    assert r.supervisor.state.screen is Screen.DISCONNECTED


def test_an_unknown_system_dialog_is_never_tapped(rig, supervisor_logs):
    r = rig([frames.dialog_frame(seed, title=False) for seed in range(4)])
    assert r.ticks(45) == [Action.NONE] * 45  # t = 0 .. 88
    assert r.supervisor.state.screen is Screen.SYSTEM_DIALOG
    assert taps(r.device) == []
    warnings = events(supervisor_logs, "system_dialog")
    assert [record.levelno for record in warnings] == [logging.WARNING] * 2  # t = 0 and 60
    assert warnings[1].getMessage() == "event=system_dialog age_s=60.0"


def test_the_loading_screen_is_never_tapped(rig, supervisor_logs):
    r = rig([frames.loading_frame(seed) for seed in range(4)])
    r.ticks(10)
    assert r.supervisor.state.screen is Screen.LOADING
    assert taps(r.device) == []
    assert len(events(supervisor_logs, "loading")) == 10


@pytest.mark.parametrize("builder", [frames.loading_frame, frames.dialog_frame])
def test_a_loading_or_disconnected_screen_that_stays_escalates(
    rig, supervisor_logs, builder, window_config
):
    # Without the dialog restart (test_dialog_restart.py) the watchdog takes the dialog.
    r = rig([builder(seed) for seed in range(4)], config=no_dialog_restart(window_config))
    assert r.ticks(61) == [Action.NONE] * 60 + [Action.RESTART_GAME]  # t = 120
    (escalation,) = events(supervisor_logs, "escalation")
    assert "symptom=stuck_screen duration_s=120.0 action=restart_game" in escalation.getMessage()
    assert r.game.count("restart") == 1


def test_a_transient_screen_that_passes_does_not_escalate(rig):
    loading = [frames.loading_frame(seed) for seed in range(50)]
    village = [frames.village_frame(seed) for seed in range(2)]
    r = rig(loading + village + loading)
    assert r.ticks(102) == [Action.NONE] * 102


@pytest.mark.parametrize("title", [None, False])
def test_village_and_unknown_dialog_are_not_stuck_screens(rig, window_config, title):
    if title is None:
        frame_list = [frames.village_frame(seed) for seed in range(4)]
    else:
        frame_list = [frames.dialog_frame(seed, title=False) for seed in range(4)]
    quiet = replace(window_config, village=replace(window_config.village, collect_enabled=False))
    r = rig(frame_list, config=quiet)
    assert r.ticks(65) == [Action.NONE] * 65  # 130 s: beyond stuck_screen_s, before frozen_s


def test_the_village_routine_runs_through_the_supervisor(rig, supervisor_logs):
    with_bubble = frames.village_frame(1, bubbles=[("pos_gold_a", GOLD_AT)])
    r = rig([with_bubble, with_bubble, with_bubble, frames.village_frame(1)])
    r.ticks(2)  # t = 0 and 2: the village has not settled yet
    assert taps(r.device) == []
    assert r.supervisor.state.resources == Resources(**frames.DEFAULT_VALUES)
    r.ticks(1)  # t = 4
    assert taps(r.device) == [frames.bubble_tap_point(GOLD_AT)]
    assert r.supervisor.state.total_collect_taps == 1
    assert len(events(supervisor_logs, "collect_tap")) == 1
    assert len(events(supervisor_logs, "resources")) == 1
    r.ticks(5)
    assert len(taps(r.device)) == 1


def test_the_registry_falls_back_to_waiting_without_a_layout(config, clock):
    # The emulator backend has another frame size: no village layout fits it.
    registry = build_registry(config, shipped_classifier(config), sleep=clock.sleep)
    assert registry.get(Screen.VILLAGE) is handle_village_without_layout
    assert registry.get(Screen.LOADING) is handle_loading
    assert registry.get(Screen.UNKNOWN).__self__._former is handle_unknown
    assert registry.get(Screen.BATTLE) is handle_unknown


def test_a_closer_for_the_unknown_screen_takes_its_place(config, clock):
    # Live 22.12.: equipment's tidy for the unknown screen stopped `cocbot run` with
    # "screen 'unknown' already has a handler".
    def tidy(ctx):
        return None

    def menu(ctx):
        return None

    closers = {Screen.UNKNOWN: tidy, Screen.BUILDER_MENU: menu}
    classifier = shipped_classifier(config)
    registry = build_registry(config, classifier, sleep=clock.sleep, closers=closers)
    assert registry.get(Screen.UNKNOWN).__self__._former is tidy  # asked before StrayWindow
    assert registry.get(Screen.BUILDER_MENU) is menu
    assert closers == {Screen.UNKNOWN: tidy, Screen.BUILDER_MENU: menu}


def test_the_registry_of_the_window_backend(window_config, clock):
    registry = build_registry(window_config, shipped_classifier(window_config), sleep=clock.sleep)
    village = registry.get(Screen.VILLAGE)
    assert village is not handle_village_without_layout
    assert village.__self__.__class__.__name__ == "VillageRoutine"
    for screen in (Screen.DISCONNECTED, Screen.SYSTEM_DIALOG, Screen.POPUP):
        assert registry.get(screen) is not handle_unknown


def test_a_news_popup_is_closed_by_its_x_once_per_cooldown(rig, supervisor_logs):
    r = rig([frames.popup_frame(seed) for seed in range(4)])
    r.ticks(10)  # t = 0 .. 18
    assert r.supervisor.state.screen is Screen.POPUP
    assert taps(r.device) == [frames.popup_tap_point()]
    r.ticks(1)  # t = 20
    assert len(taps(r.device)) == 2
    (first, _) = events(supervisor_logs, "dialog_tap")
    assert first.getMessage() == "event=dialog_tap screen=popup x=1009 y=126"


def test_the_wish_for_a_rating_is_declined(rig, supervisor_logs):
    r = rig([frames.rate_frame()])
    r.ticks(1)
    (tap,) = events(supervisor_logs, "dialog_tap")
    assert "screen=rate_dialog x=76" in tap.getMessage() and len(taps(r.device)) == 1


def test_the_question_for_notifications_is_declined(rig, supervisor_logs):
    r = rig([frames.notifications_frame()])
    r.ticks(1)
    (tap,) = events(supervisor_logs, "dialog_tap")
    assert "screen=notification_popup x=47" in tap.getMessage() and len(taps(r.device)) == 1


def test_the_news_of_an_attack_are_closed_with_okay(rig, supervisor_logs):
    r = rig([frames.welcome_frame()])
    r.ticks(1)
    (tap,) = events(supervisor_logs, "dialog_tap")
    assert "screen=welcome_back x=61" in tap.getMessage() and len(taps(r.device)) == 1


def test_a_lost_connection_is_tried_again(rig, supervisor_logs):
    r = rig([frames.lost_frame()])
    r.ticks(1)
    (tap,) = events(supervisor_logs, "dialog_tap")
    assert "screen=connection_lost x=37" in tap.getMessage() and len(taps(r.device)) == 1


def test_the_popup_tap_follows_the_close_button(rig):
    moved = Point(800, 200)
    r = rig([frames.popup_frame(seed, x_at=moved) for seed in range(2)])
    r.ticks(1)
    assert taps(r.device) == [frames.popup_tap_point(moved)]


def test_a_dimmed_village_without_a_close_button_is_never_tapped(rig):
    r = rig([frames.popup_frame(seed, x_at=None) for seed in range(4)])
    r.ticks(15)
    assert r.supervisor.state.screen is Screen.UNKNOWN
    assert taps(r.device) == []


def test_a_popup_that_stays_escalates_like_a_dialog(rig, window_config):
    popups = [frames.popup_frame(seed) for seed in range(4)]
    r = rig(popups, config=no_dialog_restart(window_config))
    assert r.ticks(61) == [Action.NONE] * 60 + [Action.RESTART_GAME]


def test_dry_run_device_sends_nothing(supervisor_logs):
    inner = FakeDevice([frames.texture(1)], frames.SIZE)
    inner.serial = "abc"
    device = DryRunDevice(inner)
    assert device.size == frames.SIZE
    assert device.serial == "abc"
    assert device.screenshot().shape == (750, 1200, 3)
    device.tap(Point(400, 427))
    device.swipe(Point(1, 2), Point(3, 4), 200)
    device.wheel(Point(600, 330), -6)
    assert inner.actions == [("screenshot",)]
    assert events(supervisor_logs, "dry_wheel")[0].getMessage() == (
        "event=dry_wheel x=600 y=330 notches=-6"
    )
    with pytest.raises(InputError):
        device.wheel(Point(600, 330), 0)
    assert events(supervisor_logs, "dry_tap")[0].getMessage() == "event=dry_tap x=400 y=427"
    assert events(supervisor_logs, "dry_swipe")[0].getMessage() == (
        "event=dry_swipe x1=1 y1=2 x2=3 y2=4 duration_ms=200"
    )
    with pytest.raises(InputError):
        device.tap(Point(1200, 10))
    with pytest.raises(InputError):
        device.swipe(Point(1, 2), Point(3, 4), 1)


def test_dry_run_session_wraps_every_device():
    inner = FakeDevice([frames.texture(1)], frames.SIZE)
    session = DryRunSession(FakeSession([inner]))
    assert session.serial == "emulator-5556"
    session.start()
    device = session.connect()
    session.stop()
    assert isinstance(device, DryRunDevice)
    device.tap(Point(5, 5))
    assert inner.actions == []
    # Starting is real (a dry run needs a game to look at); stopping is only logged.
    assert session.calls == ["start", "connect"]
    assert device.dry_run is True


def test_a_dry_run_supervisor_taps_nothing(window_config, clock, supervisor_logs):
    classifier = shipped_classifier(window_config)
    inner = FakeDevice([frames.dialog_frame(seed) for seed in range(3)], frames.SIZE)
    rig = Rig(
        window_config,
        clock,
        connects=[DryRunDevice(inner)],
        classifier=classifier,
        registry=build_registry(window_config, classifier, sleep=clock.sleep),
        size=frames.SIZE,
    )
    rig.supervisor.startup()
    rig.ticks(12)
    assert taps(inner) == []
    assert len(events(supervisor_logs, "dry_tap")) == 2
    # "dialog_tap" is the record of a tap that was sent.
    assert events(supervisor_logs, "dialog_tap") == []


def dry_rig(config, clock, frame_list) -> tuple[Rig, FakeDevice]:
    classifier = shipped_classifier(config)
    inner = FakeDevice(frame_list, frames.SIZE)
    result = Rig(
        config,
        clock,
        connects=[DryRunDevice(inner)],
        classifier=classifier,
        registry=build_registry(config, classifier, sleep=clock.sleep),
        size=frames.SIZE,
        dry_run=True,
    )
    result.supervisor.startup()
    return result, inner


@pytest.mark.parametrize("builder", [frames.dialog_frame, frames.loading_frame, frames.popup_frame])
def test_a_dry_run_never_carries_out_a_recovery(window_config, clock, supervisor_logs, builder):
    # A dry tap cannot dismiss a dialog, so the stuck-screen rule always expires on it.
    r, inner = dry_rig(window_config, clock, [builder(seed) for seed in range(4)])
    actions = r.ticks(130)  # 260 s: the rule (120 s) expires twice
    assert actions.count(Action.RESTART_GAME) == 2
    assert [call for call in r.game.calls if call in ("restart", "launch", "force_stop")] == []
    assert r.session.calls == ["start", "connect"]
    assert taps(inner) == []
    escalations = events(supervisor_logs, "escalation")
    assert "symptom=stuck_screen duration_s=120.0 action=restart_game" in (
        escalations[0].getMessage()
    )
    dry = events(supervisor_logs, "dry_recovery")
    assert [record.getMessage() for record in dry] == ["event=dry_recovery action=restart_game"] * 2
    assert events(supervisor_logs, "recovered") == []
    assert r.supervisor.state.total_game_restarts == 0
    assert r.supervisor.state.last_recovery_at is None


def test_a_dry_run_walks_the_whole_ladder_without_touching_anything(
    window_config, clock, supervisor_logs
):
    quick = replace(window_config, watchdog=replace(window_config.watchdog, stuck_screen_s=4))
    r, inner = dry_rig(quick, clock, [frames.dialog_frame(seed) for seed in range(4)])
    with pytest.raises(WatchdogGaveUp, match="dry run: none of them was carried out"):
        r.ticks(200)
    limits = quick.watchdog
    dry = [record.getMessage() for record in events(supervisor_logs, "dry_recovery")]
    assert dry.count("event=dry_recovery action=restart_emulator") == limits.max_emulator_restarts
    assert len(dry) == (
        limits.max_game_restarts * (limits.max_emulator_restarts + 1) + limits.max_emulator_restarts
    )
    assert [call for call in r.game.calls if call in ("restart", "launch", "force_stop")] == []
    assert r.session.calls == ["start", "connect"]
    assert taps(inner) == []


def test_a_dry_run_previews_every_collect_pass(window_config, clock, supervisor_logs):
    with_bubble = frames.village_frame(1, bubbles=[("pos_gold_a", GOLD_AT)])
    r, inner = dry_rig(
        window_config,
        clock,
        [with_bubble, frames.village_frame(2, bubbles=[("pos_gold_a", GOLD_AT)])],
    )
    r.ticks(40)  # 80 s: passes at t = 4, 34 and 64
    assert taps(inner) == []
    expected = frames.bubble_tap_point(GOLD_AT)
    dry = [record.getMessage() for record in events(supervisor_logs, "dry_tap")]
    assert dry == [f"event=dry_tap x={expected.x} y={expected.y}"] * 3
    assert len(events(supervisor_logs, "collect_would_tap")) == 3
    # Nothing was tapped: no tap is recorded and a bubble that is still there means nothing.
    assert events(supervisor_logs, "collect_tap") == []
    assert events(supervisor_logs, "collect_no_effect") == []
    assert events(supervisor_logs, "collect_pass") == []
    assert r.supervisor.state.total_collect_taps == 0
    assert r.supervisor.state.last_collect_at is None
    # The frames were only the ones of the ticks: a preview takes no extra screenshot.
    assert inner.actions.count(("screenshot",)) == 40
