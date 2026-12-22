"""A FREE "New" row claimed and placed by ``MenuUpgrade`` on the offline game of
``menu_game``: the entry on the "Crafting Station / New / FREE" row of e01 opens the
placement of 21.12. (``test_upgrade_menu_free``); the green check places it, the red X
cancels it."""

import logging
from dataclasses import dataclass

import frames
import menu_game as mg
import pytest
import test_upgrade_menu_flow as tf
import test_upgrade_menu_free as tfree

from cocbot.geometry import Point
from cocbot.upgrade_menu_run import make_chooser
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_result import UpgradeStatus

CHECK, CANCEL = tfree.CHECK, tfree.CANCEL
GRASS_AT = Point(900, 420)


@dataclass
class FreeGame(mg.MenuGame):
    # The footprint the game shows: "green", "red"; "stays": the check does nothing;
    # "none": no placement shows after the entry.
    spot: str = "green"
    # Looks at the placement before it shows (the game takes a moment after the entry).
    placed: bool = False

    def frame(self):
        if self.once:
            return self.once.pop(0)
        if self.state == "placement":
            return self.stamp(tfree.place_frame(swap=self.spot == "red"))
        if self.state == "placed":
            # Open grass right of the village (the free-grass crop of 21.12.).
            frame = tfree.place_frame("placed_m21_craft")
            frames.put(frame, frames.data("upgrade/free_grass_live.png"), GRASS_AT)
            return self.stamp(frame)
        return super().frame()

    def tap(self, point: Point) -> None:
        if self.state == "placement":
            self.actions.append(("tap", point))
            if mg._near(point, CHECK, 3) and self.spot == "green":
                self.state, self.placed = "placed", True
            elif mg._near(point, CANCEL, 3):
                self.state = "home"
            elif not mg._near(point, CHECK, 3):
                self.strays.append(("tap", point))
            return
        if self.state == "placed":
            # A tap on the open grass deselects the station.
            self.actions.append(("tap", point))
            if 900 <= point.x < 1070 and 420 <= point.y < 550:
                self.state = "home"
            else:
                self.strays.append(("tap", point))
            return
        super().tap(point)

    def _entry(self, point: Point) -> None:
        page = read_page(mg.mf.menu_frame(self.pages[self.page]))
        assert page is not None
        rows = [row for row in page.rows if row.top + 10 <= point.y < row.top + 28]
        if len(rows) == 1 and rows[0].name_id == "crafting_station":
            # "none": the menu closes and no placement shows (the village as it was).
            self.state = "home" if self.spot == "none" else "placement"
        else:
            super()._entry(point)


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot.upgrade")
    return caplog


def config(window_config, **menu):
    return tf.menu_config(window_config, new_free=True, **menu)


def entries(game):
    return [t for t in game.taps if t.x == 940]


def test_the_free_station_is_claimed_placed_and_deselected(window_config, logs):
    game = FreeGame()
    result = tf.flow(config(window_config), game).run()
    assert (result.status, result.item, result.kind) == (
        UpgradeStatus.DONE,
        "crafting_station",
        "new",
    )
    assert result.reason == "menu_new_free: crafting_station placed for free"
    assert game.placed and game.state == "home" and game.strays == []
    # Nothing paid, no builder taken, no confirm of a dialog: no purchase of the menu.
    assert (game.gold, game.elixir, game.dark, game.free) == (mg.GOLD, mg.ELIXIR, mg.DARK, 5)
    assert result.spent == 0 and "menu_confirm" not in result.taps
    assert result.taps.count("menu_place_confirm") == 1 and "menu_place_cancel" not in result.taps
    # One entry, on the station's name (never its "i"); the check where craft1 shows it.
    assert len(entries(game)) == 1 and CHECK in game.taps
    # The check, then one tap on the open grass, and nothing after it.
    assert game.taps.index(CHECK) == len(game.taps) - 2
    assert result.taps[-2:] == ("menu_place_confirm", "menu_deselect")
    events = ("entry", "confirmed", "placed", "deselect")
    for event in (f"event=menu_new_free_{name}" for name in events):
        assert event in logs.text
    assert not result.free_abort


def test_a_red_footprint_is_cancelled_with_the_x_and_backed_off(window_config, logs):
    game = FreeGame(spot="red")
    result = tf.flow(config(window_config), game).run()
    assert result.status is UpgradeStatus.ABORTED
    assert result.reason == "menu_new_free: the footprint is red"
    assert CHECK not in game.taps and CANCEL in game.taps
    assert result.taps.count("menu_place_cancel") == 1
    assert "menu_place_confirm" not in result.taps
    # Nothing was paid or placed: a free abort (the scheduler backs off, no stop).
    assert result.free_abort and not game.placed and game.state == "home"
    assert "menu_new_free_refused" in logs.text
    assert "menu_new_free_refused" in tf.captures(game)


def test_a_check_that_does_nothing_ends_unverified(window_config):
    game = FreeGame(spot="stays")
    result = tf.flow(config(window_config), game).run()
    assert result.status is UpgradeStatus.UNVERIFIED
    assert result.reason.startswith("menu_new_free: placed?")
    assert game.taps.count(CHECK) == 1 and not result.free_abort
    assert "menu_new_free_unproven" in tf.captures(game)
    # Home: the placement left open is cancelled by its X (nothing was paid).
    assert CANCEL in game.taps and game.state == "home"


def test_a_placement_that_moves_between_the_looks_is_refused(window_config):
    game = FreeGame()
    moved = mg.mf.village()
    shifted = Point(tfree.PLACE_AT.x + 20, tfree.PLACE_AT.y)
    frames.put(moved, frames.data("menu/place_m21_craft.png"), shifted)
    original, looks = game.frame, []

    def frame():
        # The wait sees the placement, the first look too, the second 20 px to the right.
        if game.state == "placement":
            looks.append(1)
            if len(looks) == 3:
                return game.stamp(moved)
        return original()

    game.frame = frame
    result = tf.flow(config(window_config), game).run()
    assert result.status is UpgradeStatus.ABORTED
    assert result.reason == "menu_new_free: the placement moved between the looks"
    assert CHECK not in game.taps and CANCEL in game.taps and result.free_abort


def test_no_placement_after_the_entry_is_captured_and_backed_off(window_config, logs):
    game = FreeGame(spot="none")
    result = tf.flow(config(window_config), game).run()
    assert result.status is UpgradeStatus.ABORTED and result.free_abort
    assert result.reason.startswith("the placement did not show")
    assert CHECK not in game.taps and CANCEL not in game.taps and game.strays == []
    assert "menu_new_free_no_placement" in tf.captures(game)
    assert "event=menu_new_free_refused" in logs.text


def test_without_new_free_the_free_row_is_left_alone(window_config):
    game = FreeGame()
    result = tf.flow(tf.menu_config(window_config, new_free=False), game).run()
    assert result.item != "crafting_station"
    assert game.state != "placement" and not game.placed


@pytest.mark.parametrize("spot", ["none", "red"])
def test_a_refused_free_row_is_skipped_by_the_next_calls_of_the_run(window_config, logs, spot):
    # One chooser lives for the run: the next call no longer picks the station.
    conf = config(window_config)
    chooser = make_chooser(conf.upgrade.menu)
    first = tf.flow(conf, FreeGame(spot=spot), chooser=chooser).run()
    assert first.status is UpgradeStatus.ABORTED and first.free_abort
    assert "event=menu_new_free_skipped" in logs.text
    second = tf.flow(conf, FreeGame(spot=spot), chooser=chooser, decide_only=True).run()
    assert second.item not in (None, "crafting_station")
