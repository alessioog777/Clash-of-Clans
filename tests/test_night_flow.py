"""Whole trips: the order of the parts, and always back home."""

import logging
from dataclasses import replace

import pytest
from night_game import NightGame, make_hand, make_travel, patch_counters

from cocbot import night_flow
from cocbot.config import load_config
from cocbot.errors import ScreenshotError, SessionLocked, VisionError
from cocbot.handlers import DryRunDevice
from cocbot.night_config import NightConfig
from cocbot.night_flow import NightFlow, Part, configured_parts, make_flow_factory
from cocbot.night_result import BattleSummary, NightEnd, NightStatus
from cocbot.night_state import NightLog
from cocbot.night_tap import NightError
from cocbot.state import Resources

ALL = frozenset(Part)
LIVE = NightConfig(enabled=True, dry_run=False)


def make_flow(monkeypatch, game, battles=None, *, config=LIVE, **parts):
    patch_counters(monkeypatch, game)
    hand = make_hand(game, config, **parts)
    return NightFlow(hand, make_travel(hand), battles)


def stub(monkeypatch, flow, calls, *, fail=None, error=None):
    """Every step only notes its name; the step ``fail`` raises ``error``."""

    def step(name):
        def run(*_args, **more):
            calls.append((name, *more.values()))
            if name == fail:
                raise error

        return run

    for owner, name in (
        (flow.collector, "bubbles"),
        (flow.collector, "cart"),
        (flow.collector, "clock_tower"),
        (flow.upgrader, "run"),
        (flow.upgrader, "research"),
    ):
        monkeypatch.setattr(owner, name, step(name))


def test_a_trip_collects_and_comes_home(monkeypatch):
    game = NightGame(in_cart=700)
    flow = make_flow(monkeypatch, game)
    result = flow.run(frozenset({Part.COLLECT, Part.CART}), 0)
    assert result.status is NightStatus.DONE, result.reason
    assert {"gold", "elixir", "gem", "cart"} <= set(result.collected)
    assert game.place == "home" and not flow.away
    assert result.taps[0] == "boat_home" and result.taps[-1] == "boat_back"
    assert flow.hand.memory.last_trip > 0


def amounts(caplog) -> list[str]:
    lines = [record.getMessage() for record in caplog.records]
    head = "event=night_resources when="
    return [line.removeprefix(head) for line in lines if line.startswith(head)]


def test_the_amounts_are_logged_at_the_start_and_the_end(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="cocbot.night")
    flow = make_flow(monkeypatch, NightGame(gold=5000, elixir=300, in_cart=700))
    flow.run(frozenset({Part.CART}), 0)
    assert amounts(caplog) == ["start gold=5000 elixir=300", "end gold=5000 elixir=1000"]


def test_amounts_that_still_count_up_are_read_once_they_stand(monkeypatch, caplog):
    """Live 23.12.2026: 121460, then 127906, on the first frames after a battle."""
    caplog.set_level(logging.INFO, logger="cocbot.night")
    flow = make_flow(monkeypatch, NightGame())
    seen = iter([(121460, 130687), (127906, 137623), (127906, None), (127906, 137623)] * 2)
    monkeypatch.setattr(night_flow, "night_resources", lambda _: Resources(*next(seen)))
    flow.run(frozenset(), 0)
    assert amounts(caplog) == [f"{when} gold=127906 elixir=unknown" for when in ("start", "end")]


@pytest.mark.parametrize(
    ("looks", "gold"),
    [
        ([(121460, 130687), (121460, 130700), (127906, 137000), (130000, 137623)], "unknown"),
        ([(121460, None), (121460, None), (127906, None), (None, None)], "unknown"),
        ([(121460, None), (121460, None), (127906, None), (127906, None)], 127906),
        ([(127906, None), (127906, None), (None, None), (None, None)], 127906),
    ],
)
def test_an_amount_a_later_look_contradicts_is_not_logged(monkeypatch, caplog, looks, gold):
    caplog.set_level(logging.INFO, logger="cocbot.night")
    flow = make_flow(monkeypatch, NightGame())
    seen = iter(looks * 2)
    monkeypatch.setattr(night_flow, "night_resources", lambda _: Resources(*next(seen)))
    flow.run(frozenset(), 0)
    assert amounts(caplog) == [f"{when} gold={gold} elixir=unknown" for when in ("start", "end")]


def test_unread_amounts_are_unknown_and_change_nothing(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="cocbot.night")
    game = NightGame()
    trips = []

    def broken(_frame):
        raise ScreenshotError("x")

    for reader in (None, lambda _: Resources(None, None), broken):
        game = NightGame(in_cart=700)
        flow = make_flow(monkeypatch, game)
        if reader is not None:
            caplog.clear()
            monkeypatch.setattr(night_flow, "night_resources", reader)
        result = flow.run(frozenset({Part.COLLECT, Part.CART}), 0)
        trips.append((result, game.actions, game.place))
        if reader is not None:
            assert amounts(caplog) == [f"{w} gold=unknown elixir=unknown" for w in ("start", "end")]
    assert trips[0] == trips[1] == trips[2] and trips[0][0].status is NightStatus.DONE


def test_the_order_without_battles(monkeypatch):
    game, calls = NightGame(), []
    flow = make_flow(monkeypatch, game)
    stub(monkeypatch, flow, calls)
    assert flow.run(ALL, 3).status is NightStatus.NOTHING
    # No battles can be fought: the battle machine may be upgraded at once.
    assert calls == [("bubbles",), ("cart",), ("run", False), ("research",), ("clock_tower",)]
    assert game.place == "home"
    assert any("battles" in note for note in flow.hand.result.notes)


def test_after_the_battles_it_collects_and_upgrades_again(monkeypatch):
    game, calls = NightGame(), []

    def fight(count):
        calls.append(("battles", count))
        game.place = "bonus"
        return BattleSummary(fought=2, stars=9)

    flow = make_flow(monkeypatch, game, fight)
    stub(monkeypatch, flow, calls)
    result = flow.run(ALL, 3)
    first = [("bubbles",), ("cart",), ("run", True), ("research",), ("clock_tower",)]
    again = [("bubbles",), ("cart",), ("run", False), ("research",)]
    assert calls == [*first, ("battles", 3), *again]
    assert (result.status, result.battles, result.stars) == (NightStatus.DONE, 2, 9)
    assert "bonus_okay" in result.taps and game.place == "home"


def test_the_limit_of_the_day_counts(monkeypatch):
    fought = []
    memory = NightLog(None)
    for _ in range(8):
        memory.battle()
    flow = make_flow(
        monkeypatch, NightGame(), lambda n: fought.append(n) or BattleSummary(), memory=memory
    )
    flow.run(frozenset({Part.BATTLE}), 3)
    assert fought == [1]
    memory.battle()
    flow = make_flow(
        monkeypatch, NightGame(), lambda n: fought.append(n) or BattleSummary(), memory=memory
    )
    flow.run(frozenset({Part.BATTLE}), 3)
    assert fought == [1]


def test_the_star_bonus_on_arrival_is_taken(monkeypatch):
    game = NightGame(bonus=True)
    flow = make_flow(monkeypatch, game)
    assert "bonus_okay" in flow.run(frozenset(), 0).taps and game.place == "home"


STEPS = ("bubbles", "cart", "run", "research", "clock_tower")


@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize(
    ("error", "status"),
    [
        (NightEnd(NightStatus.UNREADABLE, "x"), NightStatus.UNREADABLE),
        (NightEnd(NightStatus.UNVERIFIED, "x"), NightStatus.UNVERIFIED),
        (NightError("x"), NightStatus.LOST),
    ],
)
def test_an_error_at_any_step_still_goes_home(monkeypatch, step, error, status):
    game, calls = NightGame(), []
    flow = make_flow(monkeypatch, game)
    stub(monkeypatch, flow, calls, fail=step, error=error)
    result = flow.run(ALL, 0)
    assert (result.status, result.reason) == (status, "x")
    assert calls[-1][0] == step and game.place == "home" and not flow.away


def test_an_error_in_a_battle_still_goes_home(monkeypatch):
    game = NightGame()

    def fight(_count):
        raise NightError("x")

    flow = make_flow(monkeypatch, game, fight)
    assert flow.run(frozenset({Part.BATTLE}), 1).status is NightStatus.LOST
    assert game.place == "home"


@pytest.mark.parametrize("step", STEPS)
def test_an_error_of_a_reader_goes_home_and_up(monkeypatch, step):
    game = NightGame()
    flow = make_flow(monkeypatch, game)
    stub(monkeypatch, flow, [], fail=step, error=VisionError("x"))
    with pytest.raises(VisionError):
        flow.run(ALL, 0)
    assert game.place == "home" and not flow.away


def test_a_locked_session_goes_up_at_once_and_is_tidied_later(monkeypatch):
    game = NightGame()
    flow = make_flow(monkeypatch, game)
    stub(monkeypatch, flow, [], fail="cart", error=SessionLocked("x"))
    with pytest.raises(SessionLocked):
        flow.run(ALL, 0)
    assert game.place == "night" and flow.away
    assert flow.tidy() and game.place == "home" and not flow.away


def test_no_way_home_is_stuck_and_an_unproven_purchase_stays_the_status(monkeypatch):
    flow = make_flow(monkeypatch, NightGame(fault="no_return"))
    result = flow.run(frozenset(), 0)
    assert result.status is NightStatus.STUCK and flow.away
    flow = make_flow(monkeypatch, NightGame(fault="no_return"))
    unproven = NightEnd(NightStatus.UNVERIFIED, "cannon")
    stub(monkeypatch, flow, [], fail="run", error=unproven)
    result = flow.run(ALL, 0)
    assert result.status is NightStatus.UNVERIFIED and "cannon; " in result.reason


def test_without_a_boat_nothing_is_tapped(monkeypatch):
    game = NightGame(boat=False)
    game.swipe = lambda *args: None  # the map is dragged up a little
    flow = make_flow(monkeypatch, game)
    assert flow.run(ALL, 0).status is NightStatus.BOAT_NOT_FOUND
    assert game.taps == [] and not flow.away


def test_a_strange_screen_at_the_start_is_left_alone(monkeypatch):
    game = NightGame(place="strange")
    patch_counters(monkeypatch, game)
    hand = make_hand(game)
    flow = NightFlow(hand, make_travel(hand, problem="the screen is unknown"))
    assert flow.run(ALL, 0).status is NightStatus.UNREADABLE
    assert game.actions == [] and not flow.away


def test_a_trip_that_cannot_be_noted_goes_home(monkeypatch, tmp_path):
    (tmp_path / "file").write_text("x")
    game = NightGame()
    flow = make_flow(monkeypatch, game, memory=NightLog(tmp_path / "file" / "night.json"))
    result = flow.run(ALL, 0)
    assert result.status is NightStatus.UNREADABLE and result.collected == []
    assert game.place == "home"


@pytest.mark.parametrize("place", ["home", "night"])
@pytest.mark.parametrize("parts", [ALL, frozenset()])
def test_a_dry_device_gets_no_input(monkeypatch, place, parts):
    game = NightGame(place=place)
    flow = make_flow(monkeypatch, game, device=DryRunDevice(game))
    assert flow.run(parts, 0).status is NightStatus.DRY
    assert game.actions == [] and not flow.away


def test_the_parts_of_the_configuration():
    assert configured_parts(LIVE) == ALL
    off = replace(LIVE, attack=False, lab=False, elixir_cart=False, clock_tower=False)
    assert configured_parts(off) == {Part.COLLECT, Part.UPGRADE}


@pytest.mark.parametrize("dry", [True, False])
def test_the_factory_obeys_dry_run(monkeypatch, dry):
    game = NightGame()
    patch_counters(monkeypatch, game)
    from obstacles_game import CLASSIFIER

    factory = make_flow_factory(
        load_config(),
        replace(LIVE, dry_run=dry),
        CLASSIFIER,
        NightLog(None),
        save=lambda frame, label: None,
        sleep=game.clock.sleep,
        clock=game.clock,
    )
    result = factory(game).run(frozenset(), 0)
    assert result.status is (NightStatus.DRY if dry else NightStatus.NOTHING), result.reason
    assert (game.actions == []) is dry and game.place == "home"
