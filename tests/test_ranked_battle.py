"""A ranked battle that has begun is played, whatever comes between: a screen nobody knows, long
clouds, a dialog, a picture that fails. Every unit goes out once and is counted once."""

from collections import Counter

import frames
import pytest
from frames import texture
from ranked_rig import RankedRig, RankedSim, wire

from cocbot.attack_zap import Zap
from cocbot.errors import BotError
from cocbot.geometry import Point

DIALOG = "dialog"
ODD = {
    DIALOG: lambda: frames.dialog_frame(1, title=False),
    "village": lambda: frames.village_frame(1),
    "lost": frames.lost_frame,
}


@pytest.fixture
def rig(config, clock, tmp_path, monkeypatch):
    def make(**kwargs) -> RankedRig:
        sim = RankedSim(clock, **kwargs)
        wire(monkeypatch, sim)
        return RankedRig(config.scout, sim, clock, tmp_path, once=True)

    return make


def shown_instead(sim, picture):
    """``picture(sim)`` is what a look shows; None: what the model shows."""
    real = sim.screenshot

    def screenshot():
        frame = real()
        other = picture(sim)
        return frame if other is None else other

    sim.screenshot = screenshot


def fought(r, units=None) -> None:
    """The one battle was played by the plan, and the report says what the game saw."""
    assert r.run() == "done" and r.sim.fights == 1
    out = Counter(unit for unit, _ in r.sim.deployed)
    assert out["pekka"] == 11 and out["archer"] == 5 and out["overgrowth_spell"] == 5
    assert all(out[hero] == 1 for hero in ("barbarian_king", "archer_queen", "grand_warden"))
    assert out == Counter(r.result.report.deployed)
    assert units is None or out == units
    assert len(r.status.attacks) == 1 and r.status.attacks[0].stars is not None
    r.clean()


# (a)
@pytest.mark.parametrize("seconds", [45, 150])
def test_an_opponent_that_is_recognised_late_is_attacked(rig, seconds):
    r = rig()
    shown_instead(
        r.sim,
        lambda sim: texture(5) if sim.state == "battle" and sim.state_age < seconds else None,
    )
    fought(r)
    assert "ranked_scout" in r.saved


# (b)
@pytest.mark.parametrize("seconds", [310, 700])
def test_an_opponent_after_long_clouds_is_attacked(rig, seconds):
    r = rig(clouds_s=seconds)
    real = r.sim._enter

    def enter(state):
        if state == "going_home":
            r.sim.clouds_s = 1.5
        real(state)

    r.sim._enter = enter
    fought(r)


# (c)
@pytest.mark.parametrize(
    ("kind", "after"), [(DIALOG, 0.0), (DIALOG, 1.0), ("village", 1.0), ("lost", 1.0)]
)
def test_one_odd_picture_before_the_opponent_changes_nothing(rig, kind, after):
    r = rig(clouds_s=3.0)
    seen = []

    def picture(sim):
        if sim.state != "searching" or sim.state_age < after or seen:
            return None
        seen.append(1)
        return ODD[kind]()

    shown_instead(r.sim, picture)
    fought(r)
    assert seen


def test_a_dialog_that_stays_for_a_while_is_waited_out_and_the_battle_played(rig):
    """The search has given up by then: the way home finds the battle."""
    r = rig()
    shown_instead(
        r.sim, lambda sim: ODD[DIALOG]() if sim.state == "battle" and sim.state_age < 20 else None
    )
    fought(r)
    assert "ranked_unexpected" in r.saved


def test_a_lost_connection_before_the_battle_is_answered_and_the_battle_played(rig):
    r = rig()
    lost = [True]
    shown_instead(r.sim, lambda sim: ODD["lost"]() if sim.state == "battle" and lost else None)
    real = r.sim.tap

    def tap(point):
        if r.sim.state == "battle" and lost:
            lost.clear()  # TRY AGAIN; ``AttackSim`` proves its place elsewhere
        else:
            real(point)

    r.sim.tap = tap
    fought(r)
    assert not lost and r.result.reconnected


def fail_at(sim, state, looks):
    real, count = sim.screenshot, [0]

    def screenshot():
        frame = real()
        if sim.state == state:
            count[0] += 1
            if count[0] in looks:
                raise BotError("no picture")
        return frame

    sim.screenshot = screenshot
    return count


@pytest.mark.parametrize(
    ("state", "looks"),
    [
        ("battle", {1}),
        ("battle", {15}),
        ("fighting", {1}),
        ("fighting", {2}),
        ("fighting", {5, 6, 7}),
        ("fighting", {15}),
        ("fighting", {30, 60, 90, 120}),
    ],
)
def test_a_picture_that_fails_does_not_leave_the_army_in_the_bar(rig, state, looks):
    r = rig()
    count = fail_at(r.sim, state, looks)
    fought(r)
    assert count[0] >= max(looks)


@pytest.mark.parametrize("number", [1, 2, 7, 16])
def test_a_tap_that_reports_an_error_but_arrived_is_not_sent_again(rig, number):
    r = rig()
    real, count = r.sim.tap, [0]

    def tap(point):
        before = len(r.sim.deployed)
        real(point)
        count[0] += len(r.sim.deployed) > before
        if len(r.sim.deployed) > before and count[0] == number:
            raise BotError("no answer")

    r.sim.tap = tap
    fought(r)


def test_spells_on_buildings_are_not_dropped_twice(rig):
    r = rig()
    r.aim = lambda _frame, _spells: [Zap("overgrowth_spell", Point(600, 300), 3)]
    fail_at(r.sim, "fighting", {2})
    fought(r)
    assert r.sim.deployed[:3] == [("overgrowth_spell", Point(600, 300))] * 3


def test_a_battle_that_is_only_seen_shortly_after_the_plan_stopped_goes_on(rig):
    """Six seconds of an unknown screen, not one look, decide nothing."""
    r = rig()
    failed = []

    def picture(sim):
        if sim.state != "battle" or sim.state_age < 3:
            return None
        if not failed:
            failed.append(sim.state_age)
            raise BotError("no picture")
        return texture(5) if sim.state_age < failed[0] + 6 else None

    shown_instead(r.sim, picture)
    fought(r)


def test_a_plan_that_never_works_is_not_tried_for_ever(rig):
    r = rig()
    r.sim.red = {"sw", "se", "nw", "ne"}
    assert r.run() == "unsure" and r.sim.fights == 1
    assert not any(unit == "pekka" for unit, _ in r.sim.deployed)
    r.clean()
