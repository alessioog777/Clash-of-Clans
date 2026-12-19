"""A locked Windows session in ``cocbot run``: the loop pauses, the watchdog waits, the
routines keep their state and a step that the lock interrupts ends cleanly."""

import logging

import pytest
from attack_rig import AttackSim
from fakes import make_frame
from supervisor_rig import SIZE, Rig, events
from test_attack import accept, make
from test_farm import Attacks, ScreenSequence, farm_cfg
from test_farm import Harness as FarmHarness
from test_upgrade_run import FULL, Calls, cfg
from test_upgrade_run import Harness as UpgradeHarness

from cocbot.attack import AttackResult, AttackStatus
from cocbot.errors import SessionLocked
from cocbot.farm import Farm
from cocbot.session_lock import LockState
from cocbot.state import Resources, Screen
from cocbot.supervisor import HandlerRegistry
from cocbot.watchdog import Action

LOCKED = LockState(True, "input desktop is 'Winlogon', not 'Default'")


class Lock:
    """The lock probe of the supervisor."""

    def __init__(self, locked: bool = False) -> None:
        self.locked = locked
        self.checks = 0

    def __call__(self) -> LockState:
        self.checks += 1
        return LOCKED if self.locked else LockState(False, "input desktop 'Default'")


def locked_error() -> SessionLocked:
    return SessionLocked("the Windows session is locked (input desktop is 'Winlogon')")


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def messages(logs, name: str) -> list[str]:
    return [r.getMessage() for r in logs.records if r.getMessage().startswith(f"event={name}")]


# -- the loop ------------------------------------------------------------------------------


def test_a_locked_session_sends_nothing_and_captures_nothing(fast, clock, supervisor_logs):
    lock = Lock(locked=True)
    seen = []
    rig = Rig(fast, clock, lock_state=lock, registry=HandlerRegistry(default=seen.append))
    rig.supervisor.startup()
    startup_calls = list(rig.game.calls)
    assert rig.ticks(20) == [Action.NONE] * 20
    assert rig.device.actions == []
    assert seen == []
    assert rig.game.calls == startup_calls
    assert lock.checks == 20
    (record,) = events(supervisor_logs, "session_locked")
    assert record.levelno == logging.WARNING
    assert record.getMessage() == (
        "event=session_locked detail=\"input desktop is 'Winlogon', not 'Default'\""
    )
    assert rig.supervisor.locked_since == 0.0


def test_the_watchdog_does_not_escalate_while_locked(fast, clock, supervisor_logs):
    lock = Lock()
    rig = Rig(fast, clock, frames=[make_frame(SIZE, seed=5)], lock_state=lock)
    rig.supervisor.startup()
    # The same frame: frozen from the second tick on, 10 s are allowed.
    assert rig.ticks(4) == [Action.NONE] * 4
    lock.locked = True
    assert rig.ticks(300) == [Action.NONE] * 300
    assert rig.game.count("restart") == 0
    assert rig.session.calls == ["start", "connect"]
    assert events(supervisor_logs, "escalation") == []
    lock.locked = False
    # The frozen clock starts afresh after the unlock: the 6 s seen before do not count.
    assert rig.ticks(6) == [Action.NONE] * 6
    assert rig.tick().action is Action.RESTART_GAME
    (unlocked,) = events(supervisor_logs, "session_unlocked")
    assert unlocked.levelno == logging.INFO
    assert unlocked.getMessage() == "event=session_unlocked locked_s=600.0"


def test_the_run_loop_polls_the_lock_at_its_own_interval(fast, clock):
    lock = Lock(locked=True)
    rig = Rig(fast, clock, lock_state=lock)
    rig.supervisor.run(max_ticks=3)
    assert fast.supervisor.lock_poll_s == 10
    assert clock.now == 30.0
    lock.locked = False
    start = clock.now
    rig.supervisor.run(max_ticks=5)
    assert clock.now - start == 2 * fast.supervisor.tick_interval_s


def test_after_the_unlock_the_screen_is_looked_at_afresh(fast, clock, supervisor_logs):
    lock = Lock()
    seen = []
    rig = Rig(fast, clock, lock_state=lock, registry=HandlerRegistry(default=seen.append))
    rig.supervisor.startup()
    rig.ticks(3)
    assert len(events(supervisor_logs, "screen")) == 1
    lock.locked = True
    rig.ticks(5)
    lock.locked = False
    screenshots = len(rig.device.actions)
    rig.tick()
    assert len(rig.device.actions) == screenshots + 1
    # The screen is reported again and its age starts at the unlock.
    assert len(events(supervisor_logs, "screen")) == 2
    assert rig.supervisor.state.screen_since == seen[-1].now
    assert len(seen) == 4


def test_a_lock_during_a_handler_ends_its_step_and_pauses(fast, clock, supervisor_logs):
    lock = Lock()
    calls = []

    def handler(ctx):
        calls.append(ctx.now)
        if len(calls) == 2:
            lock.locked = True
            raise locked_error()

    rig = Rig(fast, clock, lock_state=lock, registry=HandlerRegistry(default=handler))
    rig.supervisor.startup()
    assert rig.ticks(2) == [Action.NONE] * 2
    (interrupted,) = events(supervisor_logs, "routine_interrupted")
    assert interrupted.getMessage() == (
        "event=routine_interrupted screen=unknown reason=session_locked"
    )
    assert interrupted.levelno == logging.WARNING
    assert len(events(supervisor_logs, "session_locked")) == 1
    assert events(supervisor_logs, "handler_error") == []
    screenshots = len(rig.device.actions)
    assert rig.ticks(10) == [Action.NONE] * 10
    assert len(rig.device.actions) == screenshots
    assert len(events(supervisor_logs, "session_locked")) == 1
    lock.locked = False
    rig.ticks(2)
    assert len(calls) == 4
    assert len(events(supervisor_logs, "session_unlocked")) == 1


def test_without_a_lock_probe_a_refused_input_pauses_for_one_tick(fast, clock, supervisor_logs):
    calls = []

    def handler(ctx):
        calls.append(ctx.now)
        if len(calls) == 1:
            raise locked_error()

    rig = Rig(fast, clock, registry=HandlerRegistry(default=handler))
    rig.supervisor.startup()
    rig.ticks(3)
    assert len(calls) == 3
    (unlocked,) = events(supervisor_logs, "session_unlocked")
    assert unlocked.getMessage() == "event=session_unlocked locked_s=2.0"


# -- the routines keep their state ---------------------------------------------------------


def test_a_locked_attack_does_not_stop_farming(logs):
    h = FarmHarness(attacks=Attacks(locked_error(), AttackResult(AttackStatus.DONE, home=True)))
    with pytest.raises(SessionLocked):
        h.tick(100.0)
    assert h.farm.stopped is None
    assert h.attacked == 1
    assert messages(logs, "farm_attack_interrupted") == [
        "event=farm_attack_interrupted reason=session_locked"
    ]
    assert messages(logs, "farm_stopped") == []
    # It counts as started: the next one waits for the interval, then goes ahead.
    h.tick(200.0)
    assert h.attacked == 1
    h.tick(1000.0)
    assert h.attacked == 2
    assert h.farm.stopped is None


def test_a_locked_upgrade_does_not_stop_upgrading(window_config, logs):
    h = UpgradeHarness(cfg(window_config), Calls(locked_error()))
    with pytest.raises(SessionLocked):
        h.tick(100.0)
    assert h.upgrader.stopped is None
    assert messages(logs, "upgrade_interrupted") == [
        "event=upgrade_interrupted reason=session_locked"
    ]
    assert h.upgrader.not_now(h.ctx(130.0)) == "interval"
    # The gold read before is stale; once the village has shown it again, it goes on.
    assert h.upgrader.not_now(h.ctx(170.0)) == "resources_unknown"
    h.state.resources = Resources(gold=FULL)
    assert h.upgrader.not_now(h.ctx(171.0)) is None


def test_a_locked_dialog_close_is_not_swallowed(window_config):
    def closer(device):
        raise locked_error()

    h = UpgradeHarness(cfg(window_config), closer=closer)
    with pytest.raises(SessionLocked):
        h.upgrader.handle_dialog(h.ctx(100.0, Screen.UPGRADE_DIALOG))
    assert h.upgrader.stopped is None


def test_farming_resumes_after_the_unlock_in_the_loop(fast, clock, supervisor_logs):
    lock = Lock()
    results = iter([None, AttackResult(AttackStatus.DONE, home=True)])

    def start_attack(device):
        result = next(results)
        if result is None:
            lock.locked = True
            raise locked_error()
        return result

    classifier = ScreenSequence(Screen.VILLAGE)
    farm = Farm(farm_cfg(min_interval_s=10.0), 3.0, lambda ctx: None, start_attack, classifier)
    registry = HandlerRegistry()
    registry.register(Screen.VILLAGE, farm.handle)
    rig = Rig(fast, clock, lock_state=lock, classifier=classifier, registry=registry)
    rig.supervisor.startup()
    rig.ticks(3)
    assert len(farm.started) == 1 and farm.stopped is None
    assert rig.supervisor.locked_since is not None
    rig.ticks(30)
    assert len(farm.started) == 1
    lock.locked = False
    unlocked_at = clock.now
    rig.ticks(4)
    assert len(farm.started) == 2
    # The village had to settle again after the unlock before the attack.
    assert farm.started[1] - unlocked_at >= 3.0
    assert farm.stopped is None
    assert [r.status for r in farm.results] == [AttackStatus.DONE]
    assert rig.game.count("restart") == 0


# -- the attack itself ---------------------------------------------------------------------


class LockingSim(AttackSim):
    """The attack model, with a session that locks at the first input in ``lock_in``."""

    def __init__(self, clock, lock_in: str) -> None:
        super().__init__(clock)
        self.lock_in = lock_in
        self.locked_at: float | None = None
        self.refused = 0

    def _guard(self) -> None:
        self._settle()
        if self.locked_at is None and self.state == self.lock_in:
            self.locked_at = self._clock.now
        if self.locked_at is not None:
            self.refused += 1
            raise locked_error()

    def tap(self, point) -> None:
        self._guard()
        super().tap(point)

    def wheel(self, point, notches: int) -> None:
        self._guard()
        super().wheel(point, notches)


@pytest.fixture
def scout_cfg(config):
    return config.scout


@pytest.mark.parametrize("lock_in", ["village", "army_window", "scout", "fighting", "result"])
def test_a_lock_ends_the_attack_at_once_without_a_way_home(scout_cfg, clock, logs, lock_in):
    sim = LockingSim(clock, lock_in)
    with pytest.raises(SessionLocked):
        make(scout_cfg, sim, clock).run(0, accept)
    # The first refused input ended the attack: nothing was tried after it and no way
    # home waited for a screen that cannot change.
    assert sim.refused == 1
    assert sim.state == lock_in
    assert clock.now - sim.locked_at < 1.0
    assert sim.bad == []
    texts = [r.getMessage() for r in logs.records]
    assert not any("way home after an interruption failed" in text for text in texts)
    assert not any("home_error" in text for text in texts)
    name = "scout_interrupted" if lock_in in ("village", "army_window") else "attack_interrupted"
    assert f"event={name} error=SessionLocked" in texts
