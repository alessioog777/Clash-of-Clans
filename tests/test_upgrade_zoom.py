"""The zoom-out of ``cocbot upgrade`` on the offline rig: from any zoom, after a reload,
with a wheel the game does not take, on a dry run."""

import logging
from dataclasses import replace

import frames
import pytest
import upgrade_rig as rig
from fakes import FakeClock

from cocbot import upgrade_tap
from cocbot.handlers import DryRunDevice
from cocbot.upgrade import UpgradeStatus
from cocbot.upgrade_layout import CONFIRM_POINT


@pytest.fixture
def cfg(window_config):
    return rig.upgrade_config(window_config)


@pytest.fixture
def upgrade_logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot.upgrade")
    return caplog


def run(cfg, game, **kwargs):
    upgrade = rig.make(cfg, game, FakeClock(), frames.shipped_classifier(), **kwargs)
    return upgrade, upgrade.run()


# -- the zoom-out --------------------------------------------------------------------------


@pytest.mark.parametrize("zoom", [0, 1, 4, 10])
def test_the_village_is_zoomed_out_from_any_zoom_and_stays_zoomed_out(cfg, zoom):
    game = rig.Game(zoom=zoom)
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.DONE
    assert game.wheels == [-10, 1, -2, -2]
    assert game.taps[0] == rig.WALL_POINT
    assert (game.zoom, game.state) == (0, "home")


def test_after_a_reload_the_points_are_mapped_onto_the_view_the_wheel_reached(cfg):
    game = rig.Game(view="zr", zoom=3)
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.DONE
    assert game.taps == [
        rig.at("zr", rig.WALL_POINT),
        rig.GOLD_BUTTON,
        CONFIRM_POINT,
        rig.at("zr", rig.DESELECT_POINT),
    ]
    assert game.taps[0] == frames.Point(766, 248)


def test_a_wheel_the_game_does_not_take_ends_the_call_without_a_tap(cfg):
    game = rig.Game(zoom=3, wheel_ignored=True)
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.ABORTED,
        "a turn of the mouse wheel (+1) did not move the view",
    )
    assert game.wheels == [-10, 1]
    assert game.taps == []


def test_a_village_ten_notches_do_not_zoom_out_gets_no_tap(cfg):
    game = rig.Game(zoom=12, max_zoom=12)
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.ABORTED,
        "the wheel did not bring the view back to where -10 left it",
    )
    assert game.wheels == [-10, 1, -2]
    assert game.taps == []


def test_a_zoomed_out_view_the_probes_do_not_find_gets_no_tap(cfg):
    game = rig.Game(view="zin1")
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.SKIPPED,
        "the view is not the zoomed-out village",
    )
    assert game.wheels == [-10, 1, -2, -2]
    assert game.taps == []


def test_a_selected_building_gets_no_wheel_turn(cfg):
    game = rig.Game(state="selected")
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.NOT_HOME,
        "a wall is selected; a wall is still selected",
    )
    assert (game.taps, game.wheels) == ([], [])


def test_a_dry_run_on_a_zoomed_in_village_logs_the_turns_and_taps_nothing(cfg, upgrade_logs):
    game = rig.Game(zoom=3)
    _, result = run(cfg, DryRunDevice(game))
    assert (result.status, result.reason) == (
        UpgradeStatus.SKIPPED,
        "the view is not the zoomed-out village",
    )
    assert (game.taps, game.wheels, game.zoom) == ([], [], 3)
    assert upgrade_logs.text.count("upgrade_would_wheel") == 4


def test_the_second_minus_two_waits_once_for_the_limiter(cfg, upgrade_logs):
    # Both -2 turns are one target: the second comes 1.5 s after the first (three looks
    # at rest) and waits for the limiter's interval once.
    game = rig.Game(zoom=3)
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.DONE
    assert game.wheels == [-10, 1, -2, -2]
    lines = [record.getMessage() for record in upgrade_logs.records]
    withheld = [line for line in lines if "upgrade_tap_withheld" in line]
    assert len(withheld) == 1 and "kind=zoom" in withheld[0]


class Scripted(rig.Game):
    """The rig's game with something happening right after the n-th wheel turn."""

    def __init__(self, after: dict[int, object], **kwargs) -> None:
        super().__init__(**kwargs)
        self.after = after

    def wheel(self, point, notches) -> None:
        super().wheel(point, notches)
        action = self.after.get(len(self.wheels))
        if action is not None:
            action(self)


def plain(game):
    return rig.home(game.seed, game.gold, view=game.view)


@pytest.mark.parametrize(
    ("rest", "why"),
    [
        (3, "wheel +1 withheld: the screen is unknown"),
        (4, "wheel +1 withheld: frame B: the screen is unknown"),
    ],
)
def test_a_popup_between_two_turns_skips_the_call_without_more_input(cfg, rest, why):
    # The view comes to rest after -10; then a window sliding in dims the village on frame A or B of
    # the +1 turn: no failed proof, the call is skipped and the next one starts again.
    def popup(game):
        game.once = [plain(game)] * rest + [rig.dimmed(plain(game))]

    game = Scripted({1: popup}, zoom=3)
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (UpgradeStatus.SKIPPED, why)
    assert (game.wheels, game.taps) == ([-10], [])


def test_a_view_that_never_comes_to_rest_skips_the_call(cfg):
    seeds = iter(range(1, 1000))

    def moving(game):
        game.frames["home"] = lambda: rig.home(next(seeds), game.gold)

    game = Scripted({1: moving}, zoom=3)
    upgrade, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.SKIPPED,
        "the view did not come to rest after a wheel turn",
    )
    assert (game.wheels, game.taps) == ([-10], [])
    assert upgrade.tapper.taps[0].kind == "zoom"


def test_a_last_turn_that_moves_the_view_aborts_without_a_tap(cfg):
    def closer(game):
        game.zoom = 1

    game = Scripted({4: closer}, zoom=3)
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.ABORTED,
        "the village is not known to be zoomed out",
    )
    assert (game.wheels, game.taps) == ([-10, 1, -2, -2], [])


def test_an_unknown_screen_while_zooming_ends_the_call_stuck_with_a_capture(cfg):
    def gone(game):
        game.frames["home"] = rig.unknown

    game = Scripted({1: gone}, zoom=3)
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (
        UpgradeStatus.STUCK,
        "while zooming the screen is unknown",
    )
    assert (game.wheels, game.taps) == ([-10], [])
    assert ("capture", "upgrade_stuck") in game.actions


def test_two_looks_at_neighbouring_scale_steps_still_tap_and_deselect(cfg, monkeypatch):
    # After a reload one frame fits at 1.045 and the next at 1.050 (scores 0.863 and
    # 0.843 on the zr crops): both map every point within a pixel of each other.
    real = upgrade_tap.view_fit
    looks = iter(range(10_000))

    def flipping(frame, probes):
        fit = real(frame, probes)
        if fit.ok and next(looks) % 2:
            return replace(fit, scale=1.05, dx=0.0, dy=26.05, score=0.843)
        return fit

    monkeypatch.setattr(upgrade_tap, "view_fit", flipping)
    game = rig.Game(view="zr", zoom=3)
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.DONE
    assert game.taps == [
        frames.Point(767, 247),
        rig.GOLD_BUTTON,
        CONFIRM_POINT,
        frames.Point(958, 450),
    ]
    assert game.state == "home"


def test_a_dry_run_on_the_default_view_logs_the_wall_tap_at_the_mapped_point(cfg, upgrade_logs):
    # The default view after loading lies inside the scales the probes search: a dry run
    # takes it as it is and logs the wall tap mapped onto it.
    game = rig.Game(view="s5x01")
    _, result = run(cfg, DryRunDevice(game))
    assert result.status is UpgradeStatus.DRY_RUN
    assert (game.taps, game.wheels) == ([], [])
    w1 = rig.at("s5x01", rig.WALL_POINT)
    assert w1 == frames.Point(763, 250)
    assert f"upgrade_would_tap kind=wall target=w1 x={w1.x} y={w1.y}" in upgrade_logs.text
