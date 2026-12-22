"""The game restart for a tapped dialog that stays (``dialog_restart``), with fakes."""

from dataclasses import replace

import pytest
from fakes import FakeGame
from supervisor_rig import Rig, events

from cocbot.config import parse_config
from cocbot.dialog_restart import HOUR_S, DialogRestart
from cocbot.errors import ConfigError, GameError, WatchdogGaveUp
from cocbot.geometry import Point
from cocbot.handlers import TapLimiter, make_dialog_tap_handler
from cocbot.state import GameState, Screen
from cocbot.supervisor import HandlerRegistry
from cocbot.vision import Classification
from cocbot.watchdog import Action

RELOAD = Point(419, 427)


class ScriptedClassifier:
    """Classifies the n-th frame as screen n of the script; the last screen repeats."""

    has_definitions = True

    def __init__(self, screens) -> None:
        self._screens = list(screens)
        self._next = 0

    def classify(self, frame) -> Classification:
        screen = self._screens[min(self._next, len(self._screens) - 1)]
        self._next += 1
        tap = RELOAD if screen in (Screen.DISCONNECTED, Screen.POPUP) else None
        return Classification(screen, 1.0, (), tap=tap)


def registry(config) -> HandlerRegistry:
    result = HandlerRegistry()
    limiter = TapLimiter(config.supervisor.tap_cooldown_s)
    for screen in (Screen.DISCONNECTED, Screen.POPUP):
        result.register(screen, make_dialog_tap_handler(screen, limiter))
    return result


def build(config, clock, screens, **kwargs) -> Rig:
    rig = Rig(
        config,
        clock,
        classifier=ScriptedClassifier(screens),
        registry=registry(config),
        **kwargs,
    )
    rig.supervisor.startup()
    return rig


def taps(rig: Rig) -> list[Point]:
    return [action[1] for action in rig.device.actions if action[0] == "tap"]


def messages(caplog, name: str) -> list[str]:
    return [record.getMessage() for record in events(caplog, name)]


def test_a_dialog_that_stays_after_three_taps_restarts_the_window(
    window_config, clock, supervisor_logs
):
    r = build(window_config, clock, [Screen.DISCONNECTED])
    assert r.ticks(23) == [Action.NONE] * 23  # t = 0 .. 44: taps at 0, 20 and 40
    assert len(taps(r)) == 3
    assert r.session.calls == ["start", "connect"]
    r.ticks(1)  # t = 46: still the dialog, 46 s after the first tap
    # Like `cocbot stop` + `cocbot start`: the window is closed and started again.
    assert r.session.calls == ["start", "connect", "stop", "start", "connect"]
    assert r.game.count("launch") == 1
    assert r.game.count("restart") == 0
    assert len(taps(r)) == 3  # no fourth tap on the tick of the restart
    assert messages(supervisor_logs, "game_restart") == [
        "event=game_restart why=dialog_stuck screen=disconnected taps=3 age_s=46.0 "
        "restarts=1/3 dry_run=False"
    ]
    assert events(supervisor_logs, "escalation") == []
    state = r.supervisor.state
    assert state.total_game_restarts == 1
    assert state.last_recovery_at == 46.0
    assert (state.dialog_taps, state.dialog_first_tap_at) == (0, None)


def test_the_restart_waits_for_the_time_as_well_as_the_taps(window_config, clock, supervisor_logs):
    slow = replace(window_config, watchdog=replace(window_config.watchdog, dialog_restart_s=70))
    r = build(slow, clock, [Screen.DISCONNECTED])
    r.ticks(35)  # t = 0 .. 68: four taps, the first 68 s ago
    assert len(taps(r)) == 4
    assert events(supervisor_logs, "game_restart") == []
    r.ticks(1)  # t = 70
    assert "taps=4 age_s=70.0" in messages(supervisor_logs, "game_restart")[0]


def test_a_dialog_that_goes_away_starts_its_taps_afresh(window_config, clock, supervisor_logs):
    script = [Screen.DISCONNECTED] * 11 + [Screen.LOADING] * 2 + [Screen.DISCONNECTED] * 22
    r = build(window_config, clock, script)
    r.ticks(35)  # taps at 0 and 20, the dialog passes, comes back at 26: taps at 40, 60
    assert len(taps(r)) == 4
    assert r.supervisor.state.dialog_taps == 2
    assert events(supervisor_logs, "game_restart") == []


def test_a_popup_that_stays_restarts_too(window_config, clock, supervisor_logs):
    r = build(window_config, clock, [Screen.POPUP])
    r.ticks(24)
    assert "screen=popup taps=3" in messages(supervisor_logs, "game_restart")[0]


def test_the_emulator_backend_restarts_only_the_game(config, clock, supervisor_logs):
    r = build(config, clock, [Screen.DISCONNECTED])
    r.ticks(24)
    assert r.game.count("restart") == 1
    assert r.session.calls == ["start", "connect"]
    assert r.supervisor.state.total_game_restarts == 1


def test_switched_off_the_watchdog_alone_takes_the_dialog(window_config, clock, supervisor_logs):
    off = replace(window_config, watchdog=replace(window_config.watchdog, dialog_restart_taps=0))
    r = build(off, clock, [Screen.DISCONNECTED])
    assert r.ticks(61) == [Action.NONE] * 60 + [Action.RESTART_GAME]  # t = 120
    assert events(supervisor_logs, "game_restart") == []


def test_more_restarts_than_the_hourly_cap_stop_the_run(window_config, clock, supervisor_logs):
    r = build(window_config, clock, [Screen.DISCONNECTED])
    with pytest.raises(WatchdogGaveUp, match="already restarted 3 time\\(s\\) in the last hour"):
        r.ticks(200)
    assert len(events(supervisor_logs, "game_restart")) == 3
    assert r.session.calls.count("stop") == 3
    (give_up,) = messages(supervisor_logs, "give_up")
    assert give_up.startswith("event=give_up symptom=dialog_stuck error=")
    assert "look at the game window by hand" in give_up


def test_a_failed_restart_is_logged_and_the_run_goes_on(window_config, clock, supervisor_logs):
    r = build(window_config, clock, [Screen.DISCONNECTED])
    r.session.stop_error = GameError("the game window is still open")
    r.ticks(24)
    (failed,) = messages(supervisor_logs, "game_restart_failed")
    assert "still open" in failed
    assert r.supervisor.state.total_game_restarts == 0
    r.session.stop_error = None
    r.ticks(30)  # taps afresh at 60, 80 and 100: the next restart at 106
    assert r.session.calls.count("stop") == 2
    assert r.supervisor.state.total_game_restarts == 1


def test_a_dry_run_only_logs_the_restart(window_config, clock, supervisor_logs):
    r = build(window_config, clock, [Screen.DISCONNECTED], game=FakeGame(), dry_run=True)
    r.ticks(130)  # 260 s: more dialog restarts than the cap, none carried out
    logged = messages(supervisor_logs, "game_restart")
    assert len(logged) > 3
    assert all(line.endswith("restarts=0/3 dry_run=True") for line in logged)
    assert r.session.calls == ["start", "connect"]
    # The watchdog still sees the dialog that stays, as without the dialog restart.
    assert len(events(supervisor_logs, "escalation")) == 2


def test_the_hourly_cap_slides(window_config):
    restart = DialogRestart(window_config.watchdog)
    state = GameState()

    def due_restart(now: float) -> bool:
        state.update_screen(Screen.DISCONNECTED, 1.0, now)
        for _ in range(3):
            state.note_dialog_tap(now - 50)
        assert restart.due(state, now)
        return restart.begin(state, now)

    assert [due_restart(t) for t in (100.0, 200.0, 300.0)] == [True] * 3
    with pytest.raises(WatchdogGaveUp):
        due_restart(100.0 + HOUR_S - 1)
    assert due_restart(100.0 + HOUR_S) is True


def test_taps_belong_to_the_screen_they_were_sent_to():
    state = GameState()
    state.update_screen(Screen.DISCONNECTED, 1.0, 0.0)
    state.note_dialog_tap(1.0)
    state.note_dialog_tap(21.0)
    assert (state.dialog_taps, state.dialog_first_tap_at) == (2, 1.0)
    state.update_screen(Screen.DISCONNECTED, 1.0, 30.0)
    assert state.dialog_taps == 2
    state.update_screen(Screen.VILLAGE, 1.0, 32.0)
    assert (state.dialog_taps, state.dialog_first_tap_at) == (0, None)
    state.note_dialog_tap(33.0)
    state.screen_since = None  # e.g. after a lock: the screen is looked at afresh
    state.update_screen(Screen.VILLAGE, 1.0, 34.0)
    assert state.dialog_taps == 0


def test_defaults(window_config):
    cfg = window_config.watchdog
    assert (cfg.dialog_restart_taps, cfg.dialog_restart_s) == (3, 45.0)
    assert cfg.max_dialog_restarts_per_hour == 3


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("dialog_restart_taps", -1),
        ("dialog_restart_taps", 21),
        ("dialog_restart_taps", 2.0),
        ("dialog_restart_s", -1),
        ("dialog_restart_s", 3601),
        ("dialog_restart_s", "45"),
        ("max_dialog_restarts_per_hour", 0),
        ("max_dialog_restarts_per_hour", 21),
        ("max_dialog_restarts_per_hour", True),
    ],
)
def test_invalid_values_are_rejected(default_data, tmp_path, key, value):
    default_data["watchdog"][key] = value
    with pytest.raises(ConfigError, match=f"watchdog.{key}"):
        parse_config(default_data, tmp_path)
