"""Whole calls of ``cocbot upgrade`` on the offline rig (recorded crops, no game)."""

import logging
from dataclasses import replace

import frames
import numpy as np
import pytest
import upgrade_rig as rig
from fakes import FakeClock

from cocbot.errors import UpgradeError
from cocbot.handlers import DryRunDevice
from cocbot.upgrade import UpgradeStatus, WallCursor
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_X_POINT
from cocbot.upgrade_tap import BUDGETS, MAX_INPUTS
from cocbot.village import read_resources


@pytest.fixture
def cfg(window_config):
    return rig.upgrade_config(window_config)


ZOOM = ("zoom",) * 4


def run(cfg, game, clock=None, **kwargs):
    clock = clock or FakeClock()
    upgrade = rig.make(cfg, game, clock, frames.shipped_classifier(), **kwargs)
    return upgrade, upgrade.run()


def test_a_full_gold_storage_pays_one_wall_and_the_village_is_left_as_found(cfg):
    game = rig.Game()
    upgrade, result = run(cfg, game)
    assert result.status is UpgradeStatus.DONE
    assert (result.price, result.spent, result.wall) == (rig.PRICE, rig.PRICE, "w1")
    assert result.taps == ZOOM + ("wall", "upgrade_button", "confirm", "deselect")
    assert game.wheels == [-10, 1, -2, -2]
    assert game.taps == [rig.WALL_POINT, rig.GOLD_BUTTON, CONFIRM_POINT, rig.DESELECT_POINT]
    assert game.gold == rig.CAPACITY - rig.PRICE
    assert game.state == "home"
    assert upgrade.cursor.last == "w1"


def test_every_input_stays_within_the_budgets_of_one_call(cfg):
    upgrade, _ = run(cfg, rig.Game())
    kinds = [record.kind for record in upgrade.tapper.taps]
    assert len(kinds) <= MAX_INPUTS
    for kind, budget in BUDGETS.items():
        assert kinds.count(kind) <= budget


@pytest.fixture
def upgrade_logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot.upgrade")
    return caplog


def test_dry_run_logs_the_wall_tap_sends_nothing_and_stops(cfg, upgrade_logs):
    caplog = upgrade_logs
    game = rig.Game()
    _, result = run(cfg, DryRunDevice(game))
    assert result.status is UpgradeStatus.DRY_RUN
    assert result.taps == ZOOM + ("wall",)
    assert (game.taps, game.wheels) == ([], [])
    assert "upgrade_would_tap" in caplog.text
    assert caplog.text.count("upgrade_would_wheel") == 4
    decision = [r.getMessage() for r in caplog.records if "upgrade_decision" in r.getMessage()]
    assert len(decision) == 1
    for part in ("target=wall", "resource=gold", "gold=14000000", "cost_cap=1500000"):
        assert part in decision[0]
    assert "builders=5/5" in decision[0]


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"gold": rig.CAPACITY // 2}, "not full"),
        ({"gold": None}, "gold counter"),
        ({"builders": False}, "builder counter"),
    ],
)
def test_no_input_without_full_gold_or_a_readable_builder_counter(cfg, change, why):
    gold = change.get("gold", rig.CAPACITY)
    builders = change.get("builders", True)
    game = rig.Game(frames={"home": lambda: rig.home(0, gold, builders=builders)})
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.SKIPPED
    assert why in result.reason
    assert (game.taps, game.wheels) == ([], [])


def test_no_input_without_a_free_builder(cfg, monkeypatch):
    monkeypatch.setattr("cocbot.upgrade.read_fraction", lambda frame, region: (0, 5))
    game = rig.Game()
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (UpgradeStatus.SKIPPED, "no free builder")
    assert (game.taps, game.wheels) == ([], [])


def test_gold_below_the_cost_cap_is_not_spent(cfg):
    game = rig.Game()
    _, result = run(cfg, game, cost_cap=rig.CAPACITY + 1)
    assert result.status is UpgradeStatus.SKIPPED
    assert "below the cost cap" in result.reason
    assert (game.taps, game.wheels) == ([], [])


def test_an_unset_town_hall_skips_without_looking(cfg):
    game = rig.Game()
    _, result = run(cfg, game, cost_cap=None)
    assert result.status is UpgradeStatus.SKIPPED
    assert game.actions == []


def test_a_dimmed_village_gets_no_input(cfg):
    # Dimmed to half, the village's anchors fail: an unknown screen, never a village.
    game = rig.Game(frames={"home": lambda: rig.dimmed(rig.home())})
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.STUCK,
        "the screen is unknown, not the village",
    )
    assert (game.taps, game.wheels) == ([], [])
    assert ("capture", "upgrade_stuck") in game.actions


def test_an_unknown_screen_before_the_first_tap_is_stuck_without_input(cfg):
    game = rig.Game(frames={"home": rig.unknown})
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.STUCK
    assert game.taps == []
    assert ("capture", "upgrade_stuck") in game.actions


def test_an_unexpected_screen_after_the_wall_tap_ends_the_call_without_more_input(cfg):
    game = rig.Game(frames={"selected": rig.unknown})
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.STUCK
    assert game.taps == [rig.WALL_POINT]


def test_an_unexpected_screen_instead_of_the_dialog_gets_no_confirm(cfg):
    game = rig.Game(frames={"dialog": rig.unknown})
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.STUCK
    assert CONFIRM_POINT not in game.taps
    assert game.taps == [rig.WALL_POINT, rig.GOLD_BUTTON]


def _gem_dialog():
    frame = rig.dialog()
    frames.put(frame, frames.template("upgrade/gem_button.png"), frames.Point(600, 640))
    return frame


def test_a_gem_in_the_dialog_closes_it_without_the_confirm(cfg):
    game = rig.Game(frames={"dialog": _gem_dialog})
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.ABORTED
    assert "gem" in result.reason
    assert CONFIRM_POINT not in game.taps
    assert game.taps[-2:] == [DIALOG_X_POINT, rig.DESELECT_POINT]
    assert game.gold == rig.CAPACITY
    assert game.state == "home"


def test_a_gem_appearing_right_before_the_confirm_withholds_it(cfg):
    game = rig.Game()
    original = game.frame
    looks = {"dialog": 0}

    def frame():
        if game.state == "dialog":
            looks["dialog"] += 1
            # Frames 1 and 2 (the flow's and frame A) are clean, frame B shows a gem.
            if looks["dialog"] >= 3:
                return _gem_dialog()
        return original()

    game.frame = frame
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.ABORTED
    assert "confirm withheld" in result.reason
    assert CONFIRM_POINT not in game.taps
    assert game.gold == rig.CAPACITY


def test_a_dimmed_dialog_gets_no_confirm(cfg):
    game = rig.Game(frames={"dialog": lambda: rig.dimmed(rig.dialog())})
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.STUCK,
        "after the upgrade button the screen is unknown",
    )
    assert game.taps == [rig.WALL_POINT, rig.GOLD_BUTTON]
    assert game.gold == rig.CAPACITY


def test_a_dialog_of_another_building_is_closed_without_the_confirm(cfg):
    other = {"dialog": lambda: rig.dialog(lower="dialog_lower_e03", title="title_e03")}
    game = rig.Game(frames=other)
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.ABORTED
    assert "title" in result.reason
    assert CONFIRM_POINT not in game.taps
    assert DIALOG_X_POINT in game.taps


def test_a_price_over_the_cost_cap_is_not_confirmed(cfg, monkeypatch):
    # The bar's price is not read: the dialog's price is the one checked.
    monkeypatch.setattr("cocbot.upgrade_tap.bar_price", lambda frame, centre: None)
    game = rig.Game()
    _, result = run(cfg, game, cost_cap=rig.PRICE - 1)
    # Gold is far above this cap: the call starts, the dialog's price is refused.
    assert result.status is UpgradeStatus.ABORTED
    assert "price_over_cap" in result.reason
    assert CONFIRM_POINT not in game.taps


def test_a_selected_building_that_is_no_wall_gets_no_button_tap_and_is_deselected(cfg):
    game = rig.Game(frames={"selected": lambda: rig.selected(bar="bar_s5x18")})
    upgrade, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.ABORTED,
        "wall w1: the tap selected no wall",
    )
    assert game.taps == [rig.WALL_POINT, rig.DESELECT_POINT]
    assert game.state == "home"
    assert upgrade.cursor.dead == {"w1"}


def test_a_building_that_stays_selected_is_reported_as_not_home(cfg):
    game = rig.Game(
        frames={"selected": lambda: rig.selected(bar="bar_s5x18")}, deselect_ignored=True
    )
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.NOT_HOME
    assert result.reason == "wall w1: the tap selected no wall; a building is still selected"
    assert game.taps == [rig.WALL_POINT, rig.DESELECT_POINT]


def test_a_passing_frame_on_the_bar_skips_without_killing_the_wall_point(cfg):
    game = rig.Game()
    original = game.frame
    looks = {"selected": 0}

    def frame():
        if game.state == "selected":
            looks["selected"] += 1
            # Look 1 is the banner check, look 2 frame A of the gold button: unknown.
            if looks["selected"] == 2:
                return rig.unknown()
        return original()

    game.frame = frame
    cursor = WallCursor(("w1",))
    _, result = run(cfg, game, cursor=cursor)
    assert (result.status, result.reason) == (
        UpgradeStatus.SKIPPED,
        "wall w1: the screen is unknown",
    )
    assert game.taps == [rig.WALL_POINT, rig.DESELECT_POINT]
    assert cursor.dead == set()
    # The next call of the run uses the point again and pays.
    _, again = run(cfg, game, cursor=cursor)
    assert again.status is UpgradeStatus.DONE


def test_a_red_gold_price_gets_no_button_tap_the_wall_is_deselected_and_counted(cfg):
    def no_button():
        # Too little gold: the game writes the price of the gold button in red.
        frame = rig.selected()
        frame[555:580, 600:640] = (40, 40, 220)
        return frame

    game = rig.Game(frames={"selected": no_button})
    upgrade, result = run(cfg, game, wall="w1")
    assert (result.status, result.reason, result.no_button) == (
        UpgradeStatus.SKIPPED,
        "wall w1 showed no gold button",
        True,
    )
    assert game.taps == [rig.WALL_POINT, rig.DESELECT_POINT]
    assert ("capture", "upgrade_no_button") in game.actions
    # Once may be a bar that was not read: the point is dead only the second time.
    assert (upgrade.cursor.dead, upgrade.cursor.no_buttons) == (set(), {"w1": 1})
    _, again = run(cfg, rig.Game(frames={"selected": no_button}), cursor=upgrade.cursor)
    assert again.no_button
    assert upgrade.cursor.dead == {"w1"}


def test_a_dead_wall_point_is_not_tried_again_in_the_run(cfg):
    cursor = WallCursor(("w1",), dead={"w1"})
    game = rig.Game()
    _, result = run(cfg, game, cursor=cursor)
    assert result.status is UpgradeStatus.SKIPPED
    assert game.taps == []


def test_the_cursor_rotates_through_the_wall_points():
    cursor = WallCursor(("a", "b", "c"))
    assert cursor.order() == ["a", "b", "c"]
    cursor.last = "b"
    assert cursor.order() == ["c", "a", "b"]
    cursor.dead.add("a")
    assert cursor.order() == ["c", "b"]


def test_an_unknown_wall_name_is_refused(cfg):
    with pytest.raises(UpgradeError, match="nope"):
        run(cfg, rig.Game(), wall="nope")


def test_a_confirm_without_payment_is_unverified_and_the_dialog_closed(cfg):
    game = rig.Game(confirm_ignored=True)
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.UNVERIFIED
    assert result.spent == 0
    assert game.taps.count(CONFIRM_POINT) == 1
    assert game.taps[-2:] == [DIALOG_X_POINT, rig.DESELECT_POINT]


def test_a_wrong_gold_drop_is_unverified(cfg):
    game = rig.Game()
    game.price = rig.PRICE + 1
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.UNVERIFIED
    assert "not by the price" in result.reason
    assert game.taps.count(CONFIRM_POINT) == 1


def test_a_wall_still_selected_at_the_end_is_not_home(cfg):
    game = rig.Game(deselect_ignored=True)
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.NOT_HOME
    assert result.spent == rig.PRICE


def test_the_confirm_is_never_sent_twice(cfg):
    game = rig.Game()
    upgrade, _ = run(cfg, game)
    with pytest.raises(UpgradeError, match="never twice"):
        upgrade.tapper.confirm(rig.PRICE, rig.CAPACITY, "gold")


def test_the_gold_marker_round_trips():
    frame = rig.home(gold=12_345_678)
    assert rig.read_gold(frame) == 12_345_678
    assert rig.read_gold(np.zeros_like(frame)) is None


TWO_WALLS = """
frame_size = [1200, 750]
deselect = [941, 419]
[[view_probe]]
template = "upgrade/view_left.png"
at = [195, 438]
[[view_probe]]
template = "upgrade/view_right.png"
at = [905, 420]
[[wall]]
name = "w1"
point = [759, 226]
[[wall]]
name = "w2"
point = [700, 250]
"""


def test_a_second_wall_after_a_dead_first_one_is_paid_and_deselected(window_config, tmp_path):
    layout = tmp_path / "upgrade.toml"
    layout.write_text(TWO_WALLS, encoding="utf-8")
    cfg = rig.upgrade_config(window_config, after_tap_s=0.2)
    cfg = replace(cfg, upgrade=replace(cfg.upgrade, layout_file=layout))
    w2 = frames.Point(700, 250)
    game = rig.Game(walls={rig.WALL_POINT: "w1", w2: "w2"})

    def bar():
        frame = rig.selected(gold=game.gold)
        if game.selected_wall == "w1":
            # w1 is at its maximum for this gold: a red price, no eligible button.
            frame[555:580, 600:640] = (40, 40, 220)
        return frame

    game.frames["selected"] = bar
    upgrade, result = run(cfg, game)
    assert result.status is UpgradeStatus.DONE
    assert result.wall == "w2"
    # The second deselect came sooner than the limiter allows: it waited and was sent.
    assert game.taps == [
        rig.WALL_POINT,
        rig.DESELECT_POINT,
        w2,
        rig.GOLD_BUTTON,
        CONFIRM_POINT,
        rig.DESELECT_POINT,
    ]
    assert game.state == "home"
    assert upgrade.cursor.no_buttons == {"w1": 1}
    assert result.no_button and "upgrade_button" in result.taps


def test_the_payment_is_proved_with_the_real_gold_counter_reader(cfg, monkeypatch):
    # Two committed gold strips 2,450,000 apart stand for the counter before and after.
    before, after = 5_374_895, 2_924_895
    strips = {before: "gold_5374895_1", after: "gold_2924895_1"}
    cfg = replace(cfg, farm=replace(cfg.farm, gold_capacity=before))
    monkeypatch.setattr("cocbot.upgrade_vision.read_green_number", lambda f, r: before - after)
    game = rig.Game(gold=before, price=before - after)
    game.frames["home"] = lambda: rig.home(gold=None, counters={"gold": strips[game.gold]})
    game.frames["selected"] = lambda: rig.selected(gold=None, counters={"gold": strips[game.gold]})
    counters = rig.load_upgrade_files(cfg).village.counters
    upgrade = rig.make(
        cfg,
        game,
        FakeClock(),
        frames.shipped_classifier(),
        cost_cap=3_000_000,
        storage_reader=lambda frame, name: read_resources(frame, counters)[name],
    )
    result = upgrade.run()
    assert (result.status, result.price, result.spent) == (
        UpgradeStatus.DONE,
        before - after,
        before - after,
    )
    assert game.taps[-2:] == [CONFIRM_POINT, rig.DESELECT_POINT]


def test_a_wrong_drop_on_the_real_gold_counter_is_unverified(cfg):
    before, after = 5_374_895, 2_924_895
    strips = {before: "gold_5374895_1", after: "gold_2924895_1"}
    cfg = replace(cfg, farm=replace(cfg.farm, gold_capacity=before))
    # The dialog asks the recorded 250,000, the counter drops by 2,450,000.
    game = rig.Game(gold=before, price=before - after)
    game.frames["home"] = lambda: rig.home(gold=None, counters={"gold": strips[game.gold]})
    game.frames["selected"] = lambda: rig.selected(gold=None, counters={"gold": strips[game.gold]})
    counters = rig.load_upgrade_files(cfg).village.counters
    upgrade = rig.make(
        cfg,
        game,
        FakeClock(),
        frames.shipped_classifier(),
        storage_reader=lambda frame, name: read_resources(frame, counters)[name],
    )
    result = upgrade.run()
    assert result.status is UpgradeStatus.UNVERIFIED
    assert result.reason == f"gold dropped by {before - after}, not by the price {rig.PRICE}"
    assert result.spent == 0


def test_a_wall_at_its_town_halls_last_level_is_skipped_and_not_tried_again(cfg):
    maxed = {"dialog": lambda: rig.dialog(lower="dialog_lower_hall13")}
    game = rig.Game(frames=maxed)
    upgrade, result = run(cfg, game)
    assert result.status is UpgradeStatus.SKIPPED
    assert "higher town hall" in result.reason
    assert CONFIRM_POINT not in game.taps
    assert DIALOG_X_POINT in game.taps
    assert game.gold == rig.CAPACITY
    assert result.wall in upgrade.cursor.dead


def _grass_spoiled(monkeypatch, times):
    """``is_grass`` of the tapper fails its first ``times`` calls (snow, a fade-out)."""
    import cocbot.upgrade_tap as tap
    from cocbot.upgrade_vision import Verdict

    real, calls = tap.is_grass, []

    def spoiled(frame, point):
        calls.append(point)
        if len(calls) <= times:
            return Verdict(False, "not plain grass (share 0.94, spread 37.2)", 0.94)
        return real(frame, point)

    monkeypatch.setattr(tap, "is_grass", spoiled)
    return calls


def test_grass_spoiled_once_is_looked_at_again_and_the_wall_deselected(cfg, monkeypatch):
    _grass_spoiled(monkeypatch, 1)
    game = rig.Game()
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.DONE
    assert game.state == "home"


def test_grass_spoiled_twice_leaves_the_wall_selected_without_a_tap(cfg, monkeypatch):
    _grass_spoiled(monkeypatch, 99)
    game = rig.Game()
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.NOT_HOME
    assert result.spent == rig.PRICE
    assert result.taps.count("deselect") == 0
