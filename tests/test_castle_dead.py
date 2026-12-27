"""The wait for a full castle when the game ignores taps, and when its looks take long."""

from dataclasses import replace

import frames
import pytest
from attack_rig import quick_classifier
from fakes import FakeClock
from ranked_rig import RankedRig, RankedSim, wire
from test_castle_wait import CFG, Real

from cocbot.castle_look import Fill
from cocbot.castle_request import CastleRequest, CastleResult, CastleStatus
from cocbot.castle_wait import CastleWait
from cocbot.ranked_run import TRIES

SHORT = replace(CFG, ranked_wait_s=240)


class Game:
    """Its window ignores taps in the village until wake-up number ``helps``."""

    def __init__(self, sim: RankedSim, helps: int = 1) -> None:
        self.dead, self.woken = True, 0
        self.helps, real = helps, sim.tap

        def tap(point):
            if not (self.dead and sim.state == "village"):
                real(point)

        sim.tap = tap

    def wake_up(self) -> bool:
        self.woken += 1
        self.dead = self.woken < self.helps
        return True


@pytest.fixture
def dead(config, clock, tmp_path, monkeypatch):
    """A run whose looks really tap while the window is dead. Behind it stands a model: an
    army editor with a full castle."""

    def make(**kwargs):
        sim = RankedSim(clock)
        wire(monkeypatch, sim)
        r = RankedRig(config.scout, sim, clock, tmp_path, True)
        r.game = Game(sim, **kwargs)
        r.looks = []

        def look(device, ask: bool) -> CastleResult:
            if r.game.dead:
                found = CastleRequest(
                    device, quick_classifier(), frames.shipped_scout_layout(), 2.0,
                    sleep=sim.sleep, clock=clock,
                ).look(ask)  # fmt: skip
            else:
                found = CastleResult(CastleStatus.NOT_FREE, "", True, Fill.FULL, reached=True)
            r.looks.append((clock.now, found))
            return found

        r.routine._castle = CastleWait(SHORT, look, clock)
        return r

    return make


def test_a_look_whose_taps_are_ignored_wakes_the_window(dead):
    r = dead()
    r.tick()
    first = r.looks[0][1]
    assert first.ignored and not first.reached and first.home and first.fill is Fill.UNKNOWN
    assert r.game.woken == 1 and r.sim.fights == 0
    r.tick()
    assert len(r.looks) == 2 and r.sim.fights == 1
    r.clean()


@pytest.mark.parametrize("when", ["the last look", "the attack"])
def test_a_window_woken_at_the_end_begins_the_wait_again(dead, when):
    """Until then it could not be woken. The attack must not start with an empty castle."""
    r = dead()
    fight, wake_up, fighting = r.routine._fight, r.game.wake_up, []
    r.routine._fight = lambda *args: (fighting.append(1), fight(*args))[1]
    r.game.wake_up = lambda: (
        wake_up() if fighting or (when == "the last look" and r.routine._castle.why) else False
    )
    while r.game.woken == 0:
        r.tick()
    assert r.sim.fights == 0 and not r.looks[-1][1].reached
    assert len(fighting) == (when == "the attack")
    r.run(ticks=3)
    assert r.looks[-1][1].reached and r.sim.fights == 1 and r.routine.ended == "done"
    r.clean()


def test_a_window_that_stays_dead_does_not_wait_for_ever(dead):
    r = dead(helps=10**6)
    start = r.clock.now
    while not r.routine.ended:
        r.tick()
        assert r.clock.now - start < 4 * SHORT.ranked_wait_s
    assert r.routine.ended == "no_battle" and r.routine._tries == TRIES and r.sim.fights == 0


@pytest.mark.parametrize("took", [20.0, 58.0, 61.0, 75.0, 88.0, 95.0])
def test_the_time_of_long_looks_counts(took):
    clock = FakeClock()

    def look(_device, _ask) -> CastleResult:
        clock.advance(took)
        return CastleResult(CastleStatus.FAILED, "", True)

    wait, start = CastleWait(CFG, look, clock), clock.now
    while not wait.ready(Real(), clock.now):
        clock.advance(2.0)
        assert clock.now - start < CFG.ranked_wait_s + 3 * took


def test_a_lock_after_a_long_look_does_not_count():
    clock = FakeClock()

    def look(_device, _ask) -> CastleResult:
        clock.advance(75.0)
        return CastleResult(CastleStatus.NOT_FREE, "", True, Fill.NOT_FULL)

    wait, start = CastleWait(CFG, look, clock), clock.now
    assert not wait.ready(Real(), clock.now)
    clock.advance(7200.0)
    while not wait.ready(Real(), clock.now):
        clock.advance(2.0)
    assert clock.now - start >= 7200.0 + CFG.ranked_wait_s
