"""A full clan castle before each ranked attack: the look into the editor, and the wait between
the ticks of a ranked run."""

import logging
from dataclasses import replace

import frames
import pytest
from fakes import FakeClock
from frames import REPO_ROOT, shipped_classifier
from ranked_rig import RankedRig, RankedSim, wire
from test_castle import Looks, Sim

from cocbot import castle_request, castle_wait, cli, run_cli
from cocbot.castle_config import CastleConfig
from cocbot.castle_look import Fill
from cocbot.castle_request import CastleRequest, CastleResult, CastleStatus
from cocbot.castle_wait import CastleWait, make_castle_wait
from cocbot.config import load_config
from cocbot.control import RunControl
from cocbot.errors import ScreenshotError, SessionLocked, WindowMinimized
from cocbot.handlers import DryRunDevice

CFG = CastleConfig(True, 1200, 600, 1500, 90)
FULL, NOT_FULL, UNKNOWN = Fill.FULL, Fill.NOT_FULL, Fill.UNKNOWN


# -- one look into the editor --------------------------------------------------------------


@pytest.fixture
def editor(monkeypatch):
    clock = FakeClock()
    sim = Sim(clock)
    sim.fill, sim.halt = NOT_FULL, False
    looks = {
        "castle_fill": lambda f: sim.fill if f == "editor" else UNKNOWN,
        "request_free": lambda f: f == "editor" and sim.free,
        "request_ready": lambda f: f == "editor" and sim.free,
        "request_window": lambda f: f == "window",
        "text_empty": lambda f: f == "window" and not sim.text,
        "field_taken": lambda f, before: f == "window" and sim.focus and not sim.text,
        "window_top": lambda f: 96 if f == "window" else None,
    }
    for name, look in looks.items():
        monkeypatch.setattr(castle_request, name, look)
    layout = frames.shipped_scout_layout()

    def look(ask: bool = True) -> CastleResult:
        return CastleRequest(
            sim, Looks(), layout, 1.0, sleep=clock.sleep, clock=clock, halt=lambda: sim.halt
        ).look(ask)

    return sim, look


def test_a_full_castle_is_not_asked_for(editor):
    sim, look = editor
    sim.fill = FULL
    result = look()
    assert (result.fill, result.home, result.asked) == (FULL, True, False)
    assert sim.sent == 0 and sim.bad == [] and sim.state == "village"


@pytest.mark.parametrize("fill", [NOT_FULL, UNKNOWN])
def test_the_free_request_is_sent_when_it_is_not_full(editor, fill):
    sim, look = editor
    sim.fill = fill
    result = look()
    assert (result.status, result.fill, result.asked) == (CastleStatus.SENT, fill, True)
    assert sim.sent == 1 and sim.bad == [] and result.home


def test_a_price_is_never_tapped(editor):
    sim, look = editor
    sim.free = False
    result = look()
    assert (result.status, result.fill) == (CastleStatus.NOT_FREE, NOT_FULL)
    assert result.home and not result.asked and sim.sent == 0
    # The one tap in the editor is its X.
    assert sim.taps.count("editor") == 1 and sim.bad == []


def test_a_look_without_a_request(editor):
    sim, look = editor
    assert look(ask=False).fill is NOT_FULL
    assert sim.sent == 0 and "window" not in sim.taps and sim.state == "village"


@pytest.mark.parametrize("state", ["menu", "editor", "window"])
def test_the_editor_is_closed_when_a_picture_fails(editor, state):
    sim, look = editor
    sim.fails_in = state
    result = look()
    assert result.status is CastleStatus.FAILED and result.home and sim.bad == []


@pytest.mark.parametrize("state", ["village", "menu", "editor", "window"])
def test_a_stop_on_the_way_goes_home_without_a_request(editor, state):
    sim, look = editor
    real = sim.screenshot

    def screenshot():
        sim.halt = sim.halt or sim.state == state
        return real()

    sim.screenshot = screenshot
    sim.halt = state == "village"
    result = look()
    assert result.status is CastleStatus.HALTED and result.home
    assert sim.sent == 0 and sim.bad == [] and sim.state == "village"


@pytest.mark.parametrize("ask", [True, False])
def test_a_stop_while_the_castle_is_read(editor, monkeypatch, ask):
    sim, look = editor
    reads = []

    def fill(frame):
        reads.append(frame)
        sim.halt = True
        return NOT_FULL

    monkeypatch.setattr(castle_request, "castle_fill", fill)
    result = look(ask)
    assert result.status is CastleStatus.HALTED and len(reads) == 1
    assert result.home and sim.state == "village" and sim.sent == 0 and sim.bad == []


def test_full_must_show_twice(editor, monkeypatch):
    sim, look = editor
    seen = iter([FULL, NOT_FULL, FULL, UNKNOWN])
    monkeypatch.setattr(castle_request, "castle_fill", lambda f: next(seen, NOT_FULL))
    assert look(ask=False).fill is NOT_FULL


# -- the wait ------------------------------------------------------------------------------


class Castle:
    """What each look finds; the last one stays."""

    def __init__(self, *found: object) -> None:
        self.found, self.asks = list(found), []

    def __call__(self, _device, ask: bool) -> CastleResult:
        self.asks.append(ask)
        now = self.found.pop(0) if len(self.found) > 1 else self.found[0]
        if isinstance(now, Exception):
            raise now
        if isinstance(now, CastleResult):
            return replace(now, asked=now.asked and ask)
        return CastleResult(CastleStatus.NOT_FREE, "", True, now)


class Real:
    """A device whose taps are sent."""


def result(status: CastleStatus, fill: Fill = NOT_FULL, home: bool = True) -> CastleResult:
    return CastleResult(status, "", home, fill, asked=status is not CastleStatus.HALTED)


def started(castle: Castle, cfg: CastleConfig = CFG, step: float = 10.0):
    """When the attack starts, and the wait behind it."""
    wait = CastleWait(cfg, castle)
    for n in range(1000):
        if wait.ready(Real(), 100.0 + n * step):
            return n * step, wait
    raise AssertionError("it waits for ever")


def test_a_full_castle_waits_for_nothing(caplog):
    caplog.set_level(logging.INFO)
    castle = Castle(FULL)
    at, wait = started(castle)
    assert (at, wait.why, len(castle.asks)) == (0, "full", 1)
    assert "castle_ready why=full" in caplog.text


def test_it_looks_now_and_then_until_the_castle_is_full():
    castle = Castle(NOT_FULL, UNKNOWN, NOT_FULL, FULL)
    at, wait = started(castle)
    assert (at, wait.why, len(castle.asks)) == (270, "full", 4)


@pytest.mark.parametrize(("fill", "why"), [(NOT_FULL, "waited_too_long"), (UNKNOWN, "not_known")])
def test_the_limit_ends_the_wait(fill, why, caplog):
    caplog.set_level(logging.INFO)
    castle = Castle(fill)
    at, wait = started(castle)
    assert (at, wait.why) == (1500, why) and f"castle_ready why={why}" in caplog.text
    assert len(castle.asks) == 18, "every 90 s, and once more when the time is up"


def test_a_limit_of_zero_is_one_look():
    castle = Castle(NOT_FULL)
    assert started(castle, replace(CFG, ranked_wait_s=0))[0] == 0 and castle.asks == [True]


@pytest.mark.parametrize(
    ("status", "pause"),
    [(CastleStatus.SENT, 1200), (CastleStatus.UNCLEAR, 1200), (CastleStatus.FAILED, 600)],
)
def test_the_clan_is_not_asked_at_every_look(status, pause):
    castle = Castle(result(status))
    started(castle)
    # Look n comes n * 90 s after the first one, the last one at 1500 s.
    first = -(-pause // 90)
    assert [n for n, ask in enumerate(castle.asks) if ask][:2] == [0, first]


def test_an_error_does_not_look_again_at_once():
    castle = Castle(SessionLocked("locked"), WindowMinimized("minimized"), FULL)
    wait = CastleWait(CFG, castle)
    with pytest.raises(SessionLocked):
        wait.ready(Real(), 0.0)
    assert not wait.ready(Real(), 89.0)
    with pytest.raises(WindowMinimized):
        wait.ready(Real(), 90.0)
    assert not wait.ready(Real(), 100.0) and wait.ready(Real(), 180.0)


def test_a_stop_during_the_last_look_decides_nothing():
    castle = Castle(NOT_FULL, result(CastleStatus.HALTED, UNKNOWN), FULL)
    wait = CastleWait(replace(CFG, ranked_wait_s=50), castle)
    assert not wait.ready(Real(), 0.0)
    assert not wait.ready(Real(), 50.0) and wait.why == ""
    assert wait.ready(Real(), 51.0) and wait.why == "full"


def ticks(wait: CastleWait, start: float, seconds: float) -> bool:
    """The main loop asks every 10 s: whether the attack may start in this time."""
    return any(wait.ready(Real(), start + n * 10.0) for n in range(int(seconds / 10) + 1))


def test_time_without_looks_does_not_count():
    """Locked, paused or without a connection: nobody asks for two hours."""
    castle = Castle(NOT_FULL)
    wait = CastleWait(CFG, castle)
    assert not ticks(wait, 0.0, 600)
    assert not ticks(wait, 7800.0, 890)
    assert wait.ready(Real(), 8700.0) and wait.why == "waited_too_long"


def test_the_time_with_a_minimized_window_does_not_count():
    """The main loop goes on, and every look raises."""
    castle = Castle(NOT_FULL, *[WindowMinimized("minimized")] * 50, NOT_FULL)
    wait, raised, at = CastleWait(CFG, castle), 0, 0.0
    while len(castle.found) > 1:
        try:
            assert not wait.ready(Real(), at)
        except WindowMinimized:
            raised += 1
        at += 10.0
    assert raised == 50 and at > 4000
    assert not ticks(wait, at, 1400) and ticks(wait, at + 1410, 200)


@pytest.mark.parametrize("status", [CastleStatus.SENT, CastleStatus.UNCLEAR])
def test_no_attack_in_the_look_that_sent_the_first_request(status):
    castle = Castle(result(CastleStatus.NOT_FREE), result(status))
    wait = CastleWait(replace(CFG, ranked_wait_s=50), castle)
    assert not wait.ready(Real(), 0.0) and not wait.ready(Real(), 50.0)
    assert not wait.ready(Real(), 60.0) and len(castle.asks) == 2, "no look on every tick"
    assert not wait.ready(Real(), 110.0)
    assert wait.ready(Real(), 140.0) and wait.why == "waited_too_long"


def test_a_lock_in_the_first_look_and_the_request_two_hours_later():
    castle = Castle(SessionLocked("locked"), result(CastleStatus.SENT))
    wait = CastleWait(CFG, castle)
    with pytest.raises(SessionLocked):
        wait.ready(Real(), 0.0)
    assert not wait.ready(Real(), 7200.0) and wait.why == ""
    assert not ticks(wait, 7210.0, 1480) and wait.ready(Real(), 8700.0)


def test_the_attack_does_not_start_when_the_look_did_not_come_home():
    wait = CastleWait(CFG, Castle(result(CastleStatus.NOT_FREE, FULL, home=False)))
    assert not wait.ready(Real(), 0.0) and wait.ready(Real(), 10.0)


def test_a_dry_run_waits_for_nothing():
    castle = Castle(NOT_FULL)
    device = DryRunDevice(RankedSim(FakeClock()))
    assert CastleWait(CFG, castle).ready(device, 0.0) and castle.asks == []


# -- in the ranked run ---------------------------------------------------------------------


@pytest.fixture
def rig(config, clock, tmp_path, monkeypatch):
    def make(castle: Castle | None, once: bool = False, **kwargs) -> RankedRig:
        sim = RankedSim(clock, **kwargs)
        wire(monkeypatch, sim)
        r = RankedRig(config.scout, sim, clock, tmp_path, once)
        r.routine._castle = None if castle is None else CastleWait(CFG, castle)
        return r

    return make


def test_every_attack_waits_for_a_full_castle(rig):
    castle = Castle(FULL, NOT_FULL, NOT_FULL, FULL)
    r = rig(castle)
    r.tick()
    assert r.sim.fights == 1
    for _ in range(3):
        r.tick()  # 30 s each: one look, and two ticks between it and the next one
    assert r.sim.fights == 1 and len(castle.asks) == 2 and r.sim.state == "village"
    assert r.run() == "done" and r.sim.fights == 2 and len(castle.asks) == 4
    r.clean()


def test_the_attack_is_made_after_the_limit(rig):
    r = rig(Castle(NOT_FULL), once=True)
    assert r.run(ticks=50) == "" and r.sim.fights == 0
    assert r.run(ticks=5) == "done" and r.sim.fights == 1
    r.clean()


def test_a_failed_try_does_not_wait_again(rig):
    castle = Castle(FULL, NOT_FULL)
    r = rig(castle, once=True)
    real, broken = r.sim.screenshot, []

    def screenshot():
        if r.sim.state == "army_window" and not broken:
            broken.append(1)
            raise ScreenshotError("no picture")
        return real()

    r.sim.screenshot = screenshot
    assert r.run() == "done" and broken and len(castle.asks) == 1 and r.sim.fights == 1


@pytest.mark.parametrize(
    ("change", "end"),
    [({"signed_up": False}, "not_signed_up"), ({"used": 2}, "none_left"),
     ({"unreadable": True}, "not_open")],
)  # fmt: skip
def test_nobody_waits_for_an_attack_that_is_not_there(rig, change, end):
    castle = Castle(NOT_FULL)
    r = rig(castle)
    for name, value in change.items():
        setattr(r.sim, name, value)
    r.tick()
    assert r.routine.ended == end and len(castle.asks) == 1
    assert r.sim.fights == 0 and r.sim.state == "village"
    r.clean()


@pytest.mark.parametrize("first", [SessionLocked("locked"), WindowMinimized("minimized")])
def test_the_card_is_read_after_a_first_look_that_raised(rig, first):
    castle = Castle(first, NOT_FULL)
    r = rig(castle)
    r.sim.used = 2
    with pytest.raises(type(first)):
        r.tick()
    r.tick()
    assert r.routine.ended == "none_left" and len(castle.asks) == 1
    r.clean()


def test_the_card_is_read_after_a_first_look_that_did_not_come_home(rig):
    castle = Castle(result(CastleStatus.NOT_FREE, home=False), NOT_FULL)
    r = rig(castle)
    r.sim.used = 2
    r.tick()
    assert r.routine.ended == "" and r.sim.taps == []
    r.tick()
    assert r.routine.ended == "none_left" and len(castle.asks) == 1
    r.clean()


def test_the_card_is_looked_for_once_per_look_until_it_was_read(rig):
    castle = Castle(NOT_FULL)
    r = rig(castle)
    seen, real = [], r.routine._card_look

    def card_look(ctx):
        seen.append(len(castle.asks))
        if len(seen) > 2:
            real(ctx)

    r.routine._card_look = card_look
    r.run(ticks=20)
    assert seen == [1, 2, 3] and len(castle.asks) > 4


def test_the_card_is_read_again_for_the_next_attack(rig):
    r = rig(Castle(NOT_FULL, FULL, NOT_FULL))
    seen, real = [], r.routine._card_look
    r.routine._card_look = lambda ctx: (seen.append(r.sim.fights), real(ctx))
    r.run(ticks=8)
    assert seen == [0, 1]


def test_no_card_is_opened_while_a_stop_is_asked_for(rig):
    castle = Castle(NOT_FULL)
    r = rig(castle)
    r.sim.used, r.halt = 2, True
    r.tick()
    assert r.sim.taps == [] and r.routine.ended == ""
    r.halt = False
    r.tick()
    assert r.routine.ended == "none_left" and len(castle.asks) == 1


def test_a_tournament_that_ends_during_the_wait(rig):
    r = rig(Castle(NOT_FULL))
    r.run(ticks=10)
    r.sim.unreadable = True
    assert r.run(ticks=60) == "not_open" and r.sim.fights == 0
    r.clean()


def test_an_attack_made_by_hand_during_the_wait_ends_the_run(rig):
    r = rig(Castle(NOT_FULL), total=5)
    r.run(ticks=10)
    r.sim.used += 1
    assert r.run(ticks=60) == "unsure" and r.sim.fights == 0
    r.clean()


def test_a_stop_after_the_wait_is_obeyed_before_the_attack(rig):
    r = rig(Castle(FULL))
    r.halt = True
    r.tick()
    assert r.sim.fights == 0 and r.sim.state == "village" and r.routine.ended == ""


def test_an_army_that_was_not_set_is_not_waited_for(rig):
    castle = Castle(NOT_FULL)
    r = rig(castle)
    r.not_ready = "the tab did not open"
    assert r.run() == "no_battle" and castle.asks == []


# -- the switch ----------------------------------------------------------------------------


def registry(tmp_path, monkeypatch, enabled: bool):
    config = load_config(REPO_ROOT / "config" / "default.toml")
    config = replace(config, castle=replace(config.castle, enabled=enabled))
    routines = []
    real = run_cli.make_ranked

    def make_ranked(*args, **kwargs):
        made = kwargs["made"]
        kwargs["made"] = lambda routine: (routines.append(routine), made(routine))
        return real(*args, **kwargs)

    monkeypatch.setattr(run_cli, "make_ranked", make_ranked)
    run_cli._run_registry(
        cli.build_parser().parse_args(["run", "--ranked"]), config, shipped_classifier(),
        RunControl(tmp_path), lambda s: None, lambda: 0.0,
    )  # fmt: skip
    return routines[0]


def test_off_is_a_run_without_a_look_or_a_wait(tmp_path, monkeypatch):
    routine = registry(tmp_path, monkeypatch, False)
    assert routine._castle is None


def test_on_waits_and_the_other_request_is_not_there(tmp_path, monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("the clan would be asked twice")

    monkeypatch.setattr(run_cli, "make_castle_routine", refuse)
    routine = registry(tmp_path, monkeypatch, True)
    assert isinstance(routine._castle, CastleWait)


def test_the_shipped_limits(config):
    assert make_castle_wait(config, None, halt=lambda: False) is None
    assert (config.castle.ranked_wait_s, config.castle.ranked_look_s) == (1500, 90)
    assert castle_wait.TOO_LONG == "waited_too_long"
