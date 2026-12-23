"""A disconnect, system dialog or popup over the game during an upgrade call ends that call
without stopping upgrading for the run (live 22.12., run 74: "disconnected" while the
wall path zoomed out stopped upgrading for hours); an unknown screen, or an overlay after
a commit or a selection, or one that turns unknown, still stops as before. No input goes
out after the look that saw the overlay."""

from dataclasses import dataclass, replace

import frames
import menu_game as mg
import pytest
import upgrade_rig as rig
from fakes import FakeClock
from test_upgrade_menu_flow import captures, flow, king_config, menu_config, tower_chooser
from test_upgrade_menu_run import NOTHING, Rig
from test_upgrade_run import Calls, Harness, Screens, cfg
from test_upgrade_zoom import Scripted

from cocbot.state import Screen
from cocbot.upgrade import UpgradeStatus
from cocbot.upgrade_menu_run import FREE_ABORT_WAITS_S

OVERLAYS = [
    pytest.param(lambda: frames.dialog_frame(0), "disconnected", id="disconnected"),
    pytest.param(lambda: frames.popup_frame(0), "popup", id="popup"),
]


def test_the_rig_frames_are_classified_as_the_overlays():
    classifier = frames.shipped_classifier()
    assert classifier.classify(frames.dialog_frame(0)).screen is Screen.DISCONNECTED
    assert classifier.classify(frames.popup_frame(0)).screen is Screen.POPUP


# -- the wall path -----------------------------------------------------------------------


def plain(game):
    return rig.home(game.seed, game.gold, view=game.view)


def wall_call(window_config, game):
    config = rig.upgrade_config(window_config)
    return rig.make(config, game, FakeClock(), frames.shipped_classifier()).run()


def covered_after_wheel(n, maker):
    def cover(game):
        game.frames["home"] = maker

    return Scripted({n: cover}, zoom=3)


@pytest.mark.parametrize(("maker", "screen"), OVERLAYS)
def test_an_overlay_while_zooming_skips_the_call_without_more_input(window_config, maker, screen):
    # The live case: -10, +1, -2, then the game shows "disconnected".
    game = covered_after_wheel(3, maker)
    result = wall_call(window_config, game)
    assert (result.status, result.overlay) == (UpgradeStatus.SKIPPED, True)
    assert result.reason == (f"while zooming the screen is {screen}; the last screen is {screen}")
    assert (game.wheels, game.taps) == ([-10, 1, -2], [])
    assert result.taps == ("zoom", "zoom", "zoom")
    assert ("capture", "upgrade_stuck") not in game.actions


def test_an_overlay_at_the_look_after_the_zoom_out_skips_the_call(window_config):
    def cover(game):
        plain = rig.home(game.seed, game.gold, view=game.view)
        game.once = [plain] * 3 + [frames.popup_frame(0)] * 4

    game = Scripted({4: cover}, zoom=3)
    result = wall_call(window_config, game)
    assert (result.status, result.overlay) == (UpgradeStatus.SKIPPED, True)
    assert result.reason.startswith("the screen is popup, not the village")
    assert (game.wheels, game.taps) == ([-10, 1, -2, -2], [])


def test_an_overlay_fading_in_while_zooming_skips_the_call(window_config):
    # A window sliding in dims the village first (it reads unknown), then shows.
    def cover(game):
        game.once = [rig.dimmed(plain(game))]
        game.frames["home"] = lambda: frames.dialog_frame(0)

    game = Scripted({3: cover}, zoom=3)
    result = wall_call(window_config, game)
    assert (result.status, result.overlay) == (UpgradeStatus.SKIPPED, True)
    assert result.reason.startswith("while zooming the screen is disconnected")
    assert (game.wheels, game.taps) == ([-10, 1, -2], [])
    assert ("capture", "upgrade_stuck") not in game.actions


def test_an_overlay_fading_in_at_the_look_after_the_zoom_out_skips_the_call(window_config):
    def cover(game):
        game.once = [plain(game)] * 3 + [rig.dimmed(plain(game))] + [frames.popup_frame(0)] * 4

    game = Scripted({4: cover}, zoom=3)
    result = wall_call(window_config, game)
    assert (result.status, result.overlay) == (UpgradeStatus.SKIPPED, True)
    assert result.reason.startswith("the screen is popup, not the village")
    assert (game.wheels, game.taps) == ([-10, 1, -2, -2], [])


def test_a_dimmed_look_that_clears_goes_on_zooming(window_config):
    def flicker(game):
        game.once = [rig.dimmed(plain(game))]

    game = Scripted({1: flicker}, zoom=3)
    result = wall_call(window_config, game)
    assert result.status is not UpgradeStatus.STUCK and not result.overlay
    assert game.wheels == [-10, 1, -2, -2]


def test_an_overlay_after_a_plain_skip_past_the_wheel_is_passing(window_config):
    # The look after the zoom-out finds no view (no overlay seen yet); the end look shows
    # the popup: wheel turns only went out, so it is passing all the same.
    def cover(game):
        game.once = [plain(game)] * 3 + [rig.zoomed(2, game.seed, game.gold)] * 2
        game.frames["home"] = lambda: frames.popup_frame(0)

    game = Scripted({4: cover}, zoom=3)
    result = wall_call(window_config, game)
    assert (result.status, result.overlay) == (UpgradeStatus.SKIPPED, True)
    assert result.reason.endswith("the last screen is popup")
    assert game.taps == []


def test_an_unknown_screen_while_zooming_is_still_stuck(window_config):
    game = covered_after_wheel(3, rig.unknown)
    result = wall_call(window_config, game)
    assert (result.status, result.overlay) == (UpgradeStatus.STUCK, False)
    assert ("capture", "upgrade_stuck") in game.actions


@pytest.mark.parametrize(("maker", "screen"), OVERLAYS)
def test_upgrading_goes_on_after_an_overlay_while_zooming(window_config, maker, screen):
    result = wall_call(window_config, covered_after_wheel(3, maker))
    # The classifier answers the village: only a look after a call would ask it.
    screens = Screens(Screen.VILLAGE)
    harness = Harness(cfg(window_config), Calls(result, Calls().results[0]), screens)
    harness.tick(100.0)
    assert harness.upgrader.stopped is None
    # No look at the village after the call: the supervisor deals with the overlay first.
    assert screens.calls == 0
    harness.refill()
    harness.tick(170.0)
    assert len(harness.calls.devices) == 2 and harness.upgrader.stopped is None
    assert screens.calls == 1


def test_an_unknown_screen_while_zooming_still_stops_upgrading(window_config):
    result = wall_call(window_config, covered_after_wheel(3, rig.unknown))
    harness = Harness(cfg(window_config), Calls(result), Screens(Screen.UNKNOWN))
    harness.tick(100.0)
    assert harness.upgrader.stopped is not None and "stuck" in harness.upgrader.stopped
    harness.refill()
    harness.tick(5000.0)
    assert len(harness.calls.devices) == 1


# -- the builder menu --------------------------------------------------------------------


@dataclass
class CoveredGame(mg.MenuGame):
    """The menu game with an overlay over it from the first look after the open tap
    (``on="open"``) or after the wheel turn (``on="wheel"``), for good."""

    on: str = "open"
    cover: object = None
    inputs_before: int | None = None

    def _start(self) -> None:
        if self.inputs_before is None:
            self.inputs_before = len(self.inputs)

    def tap(self, point):
        super().tap(point)
        if self.on == "open" and point == mg.OPEN_POINT:
            self._start()

    def wheel(self, point, notches):
        super().wheel(point, notches)
        if self.on == "wheel":
            self._start()

    def screenshot(self):
        if self.inputs_before is None:
            return super().screenshot()
        self.actions.append(("screenshot",))
        return self.stamp(self.cover())


@pytest.mark.parametrize(("maker", "screen"), OVERLAYS)
def test_an_overlay_over_the_menu_is_a_free_abort(window_config, maker, screen):
    game = CoveredGame(on="open", cover=maker)
    result = flow(menu_config(window_config), game).run()
    assert (result.status, result.overlay, result.free_abort) == (
        UpgradeStatus.ABORTED,
        True,
        True,
    )
    assert result.reason.endswith(f"the screen is {screen} (passing)")
    assert result.taps == ("menu_open",)
    assert len(game.inputs) == game.inputs_before
    assert captures(game) == ["menu_not_home"]


def test_an_unknown_screen_over_the_menu_is_still_stuck(window_config):
    game = CoveredGame(on="open", cover=rig.unknown)
    result = flow(menu_config(window_config), game).run()
    assert (result.status, result.overlay, result.free_abort) == (
        UpgradeStatus.STUCK,
        False,
        False,
    )
    assert captures(game) == ["menu_stuck"]
    assert len(game.inputs) == game.inputs_before


def aborted_on_the_dialog(window_config, game):
    """The king's dialog fails its check: X, the menu's X, the zoom-out (the building is
    selected), where the overlay comes."""
    config = king_config(window_config, reserve_dark=0)
    upgrade = flow(config, game)
    upgrade._cfg = replace(config.upgrade.menu, reserve_dark=mg.DARK)
    return upgrade.run()


@pytest.mark.parametrize(("maker", "screen"), OVERLAYS)
def test_an_overlay_while_a_selected_building_is_zoomed_out_is_still_not_home(
    window_config, maker, screen
):
    # The entry tap selected the king: under the overlay it stays selected (a popup does not
    # deselect it, nothing would): no free abort, the call stops as before.
    game = CoveredGame(on="wheel", cover=maker)
    result = aborted_on_the_dialog(window_config, game)
    assert (result.status, result.overlay, result.free_abort) == (
        UpgradeStatus.NOT_HOME,
        False,
        False,
    )
    assert f"while zooming out the screen is {screen}" in result.reason
    assert "menu_entry" in result.taps and result.taps[-1] == "menu_zoom"
    # Nothing after the wheel turn: no deselect on a frame the overlay covers.
    assert len(game.inputs) == game.inputs_before and game.inputs[-1][0] == "wheel"


@dataclass
class TurningUnknown(CoveredGame):
    """A popup over the menu for ``popups`` looks, then an unknown screen."""

    popups: int = 0
    looks: int = 0

    def screenshot(self):
        if self.inputs_before is None:
            return super().screenshot()
        self.looks += 1
        self.actions.append(("screenshot",))
        frame = frames.popup_frame(0) if self.looks <= self.popups else rig.unknown()
        return self.stamp(frame)


@pytest.mark.parametrize("popups", [1, 2, 11, 25, 39])
def test_an_overlay_that_turns_unknown_is_not_home_without_the_mark(window_config, popups):
    game = TurningUnknown(on="open", popups=popups)
    result = flow(menu_config(window_config), game).run()
    assert result.overlay is False
    assert result.status in (UpgradeStatus.NOT_HOME, UpgradeStatus.STUCK)
    assert len(game.inputs) == game.inputs_before


def test_an_overlay_that_turns_unknown_still_stops_both(window_config):
    result = flow(menu_config(window_config), TurningUnknown(on="open", popups=20)).run()
    assert (result.status, result.overlay) == (UpgradeStatus.NOT_HOME, False)
    screens = Screens(Screen.UNKNOWN)
    rig_ = Rig(window_config, result, NOTHING, screens=screens)
    rig_.tick(100.0)
    assert screens.calls >= 1
    assert rig_.scheduler.stopped is not None and rig_.upgrader.stopped is not None


def test_an_overlay_after_a_purchase_is_still_not_home(window_config):
    config = menu_config(window_config)
    game = CoveredGame(after="village", on="wheel", cover=lambda: frames.popup_frame(0))
    result = flow(config, game, chooser=tower_chooser(config)).run()
    assert (result.status, result.overlay, result.free_abort) == (
        UpgradeStatus.NOT_HOME,
        False,
        False,
    )
    # The purchase was proven; the overlay after it stops the menu as before.
    assert "menu_confirm" in result.taps and result.spent > 0
    assert len(game.inputs) == game.inputs_before


@pytest.mark.parametrize(("maker", "screen"), OVERLAYS)
def test_the_menu_backs_off_and_the_walls_go_on_after_an_overlay(window_config, maker, screen):
    result = flow(menu_config(window_config), CoveredGame(on="open", cover=maker)).run()
    assert result.reason.endswith(f"the screen is {screen} (passing)")
    screens = Screens(Screen.VILLAGE)
    rig_ = Rig(window_config, result, NOTHING, screens=screens, menu_retry_s=60)
    rig_.tick(100.0)
    # No look at the village after the call: the supervisor deals with the overlay first.
    assert len(rig_.menu_calls.devices) == 1 and screens.calls == 0
    assert rig_.scheduler.stopped is None and rig_.upgrader.stopped is None
    assert (rig_.scheduler.free_aborts, rig_.scheduler.resume_at) == (
        1,
        100.0 + FREE_ABORT_WAITS_S[0],
    )
    # The next tick (back at the village) belongs to the walls; the menu waits its back-off.
    rig_.tick(110.0)
    assert len(rig_.walls.devices) == 1 and len(rig_.menu_calls.devices) == 1
    assert rig_.upgrader.stopped is None and rig_.scheduler.stopped is None


def test_a_menu_call_stuck_on_an_unknown_screen_still_stops_both(window_config):
    result = flow(menu_config(window_config), CoveredGame(on="open", cover=rig.unknown)).run()
    rig_ = Rig(window_config, result, NOTHING, screens=Screens(Screen.UNKNOWN))
    rig_.tick(100.0)
    assert rig_.scheduler.stopped is not None and rig_.upgrader.stopped is not None


@dataclass
class DraggedMap(mg.MenuGame):
    """The first page swipe moves the map behind the menu, where dark rocks read as a box
    over the village; the wheel out brings the village back (unless ``stays``)."""

    dragged: bool = False
    stays: bool = False

    def swipe(self, start, end, duration_ms=300):
        super().swipe(start, end, duration_ms)
        self.dragged = True

    def wheel(self, point, notches):
        super().wheel(point, notches)
        self.dragged = self.dragged and self.stays

    def screenshot(self):
        frame = super().screenshot()
        if self.dragged and self.state in ("home", "selected"):
            frame[200:260, 600:680] = (30, 28, 25)
        return frame


def test_a_map_dragged_behind_the_menu_is_zoomed_out_not_a_stop(window_config):
    # Live 23.12., run 112: menu and laboratory stopped for the run.
    game = DraggedMap()
    result = flow(menu_config(window_config), game).run()
    assert result.status is not UpgradeStatus.NOT_HOME, result.reason
    assert game.inputs[-1][0] == "wheel" and result.taps.count("menu_zoom") == 1
    assert game.state == "home"


def test_a_box_that_stays_after_the_wheel_is_still_not_home(window_config):
    game = DraggedMap(stays=True)
    result = flow(menu_config(window_config), game).run()
    assert result.status is UpgradeStatus.NOT_HOME
    assert result.reason.endswith("something covers the village")
    assert result.taps.count("menu_zoom") == 1 and game.inputs[-1][0] == "wheel"


def test_a_dragged_map_with_a_building_selected_is_zoomed_out_too(window_config):
    # The king's dialog fails its check: the building stays selected on the dragged map.
    game = DraggedMap()
    tap = game.tap

    def tap_and_drag(point):
        tap(point)
        if game.state == "selected" and game.zoomed:
            game.dragged = True

    game.tap = tap_and_drag
    result = aborted_on_the_dialog(window_config, game)
    assert result.status is UpgradeStatus.ABORTED and result.free_abort, result.reason
    assert game.state == "home" and result.taps[-2:] == ("menu_zoom", "menu_deselect")
