"""The game ignores every tap although its picture goes on: the window is woken once, and the
next attack comes soon (25.12.: the run waited ten minutes, and a swipe did not help)."""

import logging
from types import SimpleNamespace

import pytest
import test_farm_attack
from attack_rig import AttackSim
from fakes import FakeRunner, FakeWindow, FakeWindowApi
from test_farm import SETTLE_S, Attacks, Harness, farm_cfg, messages
from test_window_format import HWND, USER, FakeWake

from cocbot import window_game
from cocbot.attack import AttackResult, AttackStatus
from cocbot.errors import WindowError
from cocbot.farm import WAKE_WAIT_S, Farm
from cocbot.game import AdbGame
from cocbot.geometry import Size
from cocbot.scout_tap import no_effect
from cocbot.supervisor import TickContext
from cocbot.window import GameWindow
from cocbot.window_format import WAKE_AFTER_S, WAKE_STEPS, Waker
from cocbot.window_game import WAKE_GAP_S, WindowGame, build_window_session


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot")
    return caplog


class Rig:
    def __init__(self, config, clock, *, visible=True, waker=True) -> None:
        self.api = FakeWindowApi([FakeWindow(visible=visible)])
        self.wake = FakeWake()
        self.window = GameWindow(self.api, config.window, sleep=clock.sleep)
        self.runner = FakeRunner()
        self.game = WindowGame(
            self.window, config.game, config.window.launcher_path, self.runner,
            command_timeout_s=10, poll_interval_s=2, sleep=clock.sleep, clock=clock,
            waker=Waker(self.wake, clock.sleep) if waker else None,
        )  # fmt: skip
        self.clock = clock

    def replace(self, step: str, what) -> None:
        """Another behaviour of Windows: the waker has taken its steps at the start."""
        setattr(self.wake, step, what)
        self.game._waker = Waker(self.wake, self.clock.sleep)


@pytest.fixture
def rig(window_config, clock) -> Rig:
    return Rig(window_config, clock)


# -- the window --------------------------------------------------------------------------------


def test_the_focus_goes_back_and_nothing_is_posted(rig, clock):
    assert rig.game.wake_up()
    assert tuple(rig.wake.calls) == WAKE_STEPS and rig.wake.front == USER
    assert rig.api.posted() == []
    assert WAKE_AFTER_S not in clock.sleeps  # the game has loaded long ago


def test_a_window_that_stays_minimized_afterwards_is_opened(rig):
    rig.replace("show", lambda _hwnd: setattr(rig.api.windows[0], "minimized", True))
    assert rig.game.wake_up()
    assert not rig.api.windows[0].minimized


def test_it_is_not_woken_again_and_again(rig, clock):
    assert rig.game.wake_up()
    clock.sleep(WAKE_GAP_S - 60)
    assert not rig.game.wake_up() and len(rig.wake.calls) == len(WAKE_STEPS)
    clock.sleep(60)
    assert rig.game.wake_up() and len(rig.wake.calls) == 2 * len(WAKE_STEPS)


def test_a_new_start_of_the_game_may_need_it_again(rig, window_config):
    assert rig.game.wake_up()
    rig.runner.script(
        [str(window_config.window.launcher_path), window_game.LAUNCH_URI.format(
            package=window_config.game.package)]
    )  # fmt: skip
    rig.api.appear_after(12)  # the close takes some looks of its own
    rig.game.force_stop()
    rig.game.launch()
    assert len(rig.wake.calls) == len(WAKE_STEPS)  # a start alone takes no focus
    assert rig.game.wake_up()


def test_nothing_happens_while_windows_is_locked(rig):
    rig.api.locked = True
    assert not rig.game.wake_up() and rig.wake.calls == []
    rig.api.locked = False
    assert rig.game.wake_up()  # the lock did not use up the one try


def test_nothing_happens_without_a_window_or_a_waker(window_config, clock):
    gone = Rig(window_config, clock, visible=False)
    assert not gone.game.wake_up() and gone.wake.calls == []
    assert not Rig(window_config, clock, waker=False).game.wake_up()


def test_an_error_of_windows_ends_nothing(rig, logs):
    def refuse(_hwnd):
        raise WindowError("gone")

    rig.replace("minimize", refuse)
    assert not rig.game.wake_up()
    assert len(messages(logs, "window_wake_failed")) == 1


def test_only_the_real_window_gets_a_waker(window_config, monkeypatch):
    made = []
    monkeypatch.setattr(window_game, "Win32Api", FakeWindowApi)
    monkeypatch.setattr(window_game, "Win32Place", lambda: made.append(FakeWake()) or made[-1])
    monkeypatch.setattr(window_game, "atexit", SimpleNamespace(register=lambda *_args: None))
    assert build_window_session(window_config).game._waker is not None
    assert build_window_session(window_config, api=FakeWindowApi()).game._waker is None
    assert not hasattr(AdbGame, "wake_up")


# -- the farm ----------------------------------------------------------------------------------


IGNORED = AttackResult(AttackStatus.ABORTED, no_effect("attack"), home=True)


class Game:
    def __init__(self, *answers: bool) -> None:
        self.answers = list(answers)

    def wake_up(self) -> bool:
        return self.answers.pop(0)


def harness(monkeypatch, game, *results, once=False) -> Harness:
    """The harness of the farm, with a game in its context."""
    h = Harness(farm_cfg(max_attacks_per_hour=1), Attacks(*results))
    if once:
        h.farm = Farm(farm_cfg(), SETTLE_S, h.village, h.attacks, h.classifier, once=True)
    handle = h.farm.handle

    def with_game(ctx: TickContext) -> None:
        handle(
            TickContext(ctx.device, game, ctx.state, ctx.frame, ctx.classification, ctx.now)
        )  # fmt: skip

    monkeypatch.setattr(h.farm, "handle", with_game)
    return h


def test_a_woken_window_brings_the_next_attack_soon(monkeypatch, logs):
    done = AttackResult(AttackStatus.DONE, home=True, committed=True)
    h = harness(monkeypatch, Game(True), IGNORED, done)
    h.tick(100.0)
    assert h.farm.started == [] and h.farm.results == [] and h.farm.free_aborts == 0
    h.tick(99.0 + WAKE_WAIT_S)
    assert h.attacked == 1
    h.tick(100.0 + WAKE_WAIT_S)  # neither the interval nor the limit per hour is in the way
    assert h.attacked == 2 and h.farm.results == [done]
    assert len(messages(logs, "farm_window_woken")) == 1 and not messages(logs, "farm_backoff")


def test_a_woken_window_is_not_the_end_of_a_single_attack(monkeypatch):
    done = AttackResult(AttackStatus.DONE, home=True, committed=True)
    h = harness(monkeypatch, Game(True), IGNORED, done, once=True)
    h.tick(100.0)
    assert h.attacked == 1 and h.farm.ended == ""
    h.tick(100.0 + WAKE_WAIT_S)
    assert h.attacked == 2 and h.farm.ended == "done"


def test_when_waking_does_not_help_the_long_wait_follows(monkeypatch):
    h = harness(monkeypatch, Game(True, False), IGNORED)
    h.tick(100.0)
    h.tick(130.0)
    assert h.attacked == 2 and h.farm.free_aborts == 1
    assert h.farm.resume_at == 730.0


@pytest.mark.parametrize("game", [None, object()])
def test_a_game_that_cannot_be_woken_waits_as_before(monkeypatch, game):
    h = harness(monkeypatch, game, IGNORED)
    h.tick(100.0)
    assert h.farm.free_aborts == 1 and h.farm.resume_at == 700.0


@pytest.mark.parametrize(
    "result",
    [
        AttackResult(AttackStatus.ABORTED, no_effect("find_match"), home=True),
        AttackResult(AttackStatus.ABORTED, "unexpected screen: battle", home=True),
        AttackResult(AttackStatus.ABORTED, no_effect("attack"), home=False),
        AttackResult(AttackStatus.DONE, home=True, committed=True),
    ],
)
def test_any_other_end_never_wakes_the_window(monkeypatch, result):
    h = harness(monkeypatch, Game(), result)  # it has no answer: asking it would fail
    h.tick(100.0)
    assert h.farm.results == [result]


def test_the_real_attack_goes_on_after_the_window_was_woken(config, window_config, clock):
    sim = AttackSim(clock)
    sim.ignore = ["attack"] * 50
    rig = Rig(window_config, clock)
    opened = rig.wake.open_active

    def open_active(hwnd):
        opened(hwnd)
        sim.ignore = []

    rig.replace("open_active", open_active)
    run = test_farm_attack.Run(config, sim, clock)
    handle = run.farm.handle
    run.farm.handle = lambda c: handle(
        TickContext(c.device, rig.game, c.state, c.frame, c.classification, c.now)
    )
    start = clock()
    while not run.farm.results and clock() - start < 300:
        run.tick()
    assert [r.status for r in run.farm.results] == [AttackStatus.DONE]
    assert sim.pressed[:3] == ["attack"] * 3 and rig.wake.calls == list(WAKE_STEPS)
    assert HWND == rig.window.find() and rig.window.size == Size(1200, 750)
