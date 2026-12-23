"""A wall's beige button missed on frame A or B of its tap (live 21.12., run 66): the
two looks before passed, the next one did not read the price. Real crops of
``captures/en/wall/walls`` (``menu_live_walls``):

- ``miss_gold_bar``: the bar of a level 10 wall (20:32, gold 250 000) whose gold price
  the reader missed (the map shows through the button);
- ``live_bar1``: the real bar of the second wall of ``LIVE`` (15:32, level 9), whose
  elixir price the reader missed.

Since 22.12. the reader reads both. ``missed`` covers the first digits of the paying price
in white, so that it stays a price nobody can read.

The button is tried again (two passing looks each time) and its frames are captured; a
later wall whose button is never found ends the call ``done`` with the walls bought.
"""

from dataclasses import replace
from types import SimpleNamespace

import menu_frames as mf
import menu_live_walls as lw
import menu_wall_game as wg
import pytest
from test_upgrade_menu_flow import captures, flow
from test_upgrade_menu_walls_first import chooser, entries, row_of, village, walls_config

from cocbot import upgrade_menu_row_run as row_run
from cocbot.state import Screen
from cocbot.upgrade_menu_vision import RowKind, read_page
from cocbot.upgrade_menu_wall import read_wall_bar
from cocbot.upgrade_menu_wall_flow import BUTTON_TRIES, settled_check, wait_bar
from cocbot.upgrade_result import UpgradeStatus

# Per crop: the paying resource, the wall's level and the price of both buttons.
MISSES = {"miss_gold_bar": ("gold", 10, 250_000), "live_bar1": ("elixir", 9, 100_000)}


def run_walls(config, game, *, budget, pay="elixir"):
    upgrade = flow(config, game, chooser=chooser(config))
    upgrade._wall_budget = budget
    step = game.steps[0]
    status, why = upgrade._walls(row_of(step.menu, step.badge), pay, village(game))
    return upgrade, status, why


def missed(name):
    """The crop ``name`` (a key of ``MISSES``) with its paying price covered."""
    pay, _, _ = MISSES[name]
    frame = lw.np.zeros((750, 1200, 3), lw.np.uint8)
    lw.frames.put(frame, lw.crop(name), lw.BAR_AT)
    centre = next(b.centre for b in read_wall_bar(frame).buttons if b.resource == pay)
    left, top = centre.x - 34 - lw.BAR_AT.x, centre.y - 38 - lw.BAR_AT.y
    crop = lw.crop(name).copy()
    crop[top : top + 12, left : left + 20] = 255
    return crop


def th_game(misses):
    return Flicker("miss_gold_bar", misses, steps=lw.TH, gold=14_000_000)


class Flicker(lw.LiveWallGame):
    """The bar of step ``at`` shows ``miss`` (a bar whose paying price is not read) on
    the looks listed in ``misses`` (counted from 0 over the looks at that bar), or on
    every look when ``misses`` is None; the step's own bar otherwise."""

    def __init__(self, miss, misses, at=0, **kwargs):
        super().__init__(**kwargs)
        self.miss, self.misses, self.at = miss, misses, at
        self.looks = 0

    def frame(self):
        if self.state != "bar" or self.step != self.at:
            return super().frame()
        look, self.looks = self.looks, self.looks + 1
        if self.misses is not None and look not in self.misses:
            return super().frame()
        frame = lw.panel(self.current.sel)
        lw.frames.put(frame, missed(self.miss), lw.BAR_AT)
        return lw.mg.MenuGame.stamp(self, frame)


@pytest.mark.parametrize("name", MISSES)
def test_the_miss_crops_read_the_bar_but_not_the_paying_price(name):
    pay, level, price = MISSES[name]
    other = "elixir" if pay == "gold" else "gold"
    for crop, paying in ((lw.crop(name), price), (missed(name), None)):
        frame = lw.np.zeros((750, 1200, 3), lw.np.uint8)
        lw.frames.put(frame, crop, lw.BAR_AT)
        bar = read_wall_bar(frame)
        assert (bar.banner, bar.level, len(bar.buttons)) == (True, level, 2)
        assert {b.resource: b.price for b in bar.buttons} == {pay: paying, other: price}


def test_a_price_missed_on_frame_a_is_tried_again_and_the_wall_bought(window_config):
    # Looks 0 and 1 pass (wait_bar), look 2 is frame A of the tap and misses the price.
    config = walls_config(window_config)
    game = th_game({2})
    upgrade, status, why = run_walls(config, game, budget=1, pay="gold")
    assert (status, why) == (UpgradeStatus.DONE, "")
    assert upgrade._walls_bought == 1 and game.gold == 13_750_000
    assert game.taps.count(lw.BARE_GOLD) == 1 and game.strays == []
    assert captures(game) == ["menu_wall_button_a"]


def test_a_price_missed_on_frame_b_captures_both_frames(window_config):
    config = walls_config(window_config)
    game = th_game({3})
    upgrade, status, _ = run_walls(config, game, budget=1, pay="gold")
    assert status is UpgradeStatus.DONE and upgrade._walls_bought == 1
    assert captures(game) == ["menu_wall_button_a", "menu_wall_button_b"]
    assert game.taps.count(lw.BARE_GOLD) == 1


def test_a_bar_that_moved_between_two_looks_is_not_tapped_from_them():
    # Two passing looks with the paying button at different places are no two alike.
    check = settled_check(row_of("th_list", 11), "gold")
    game = lw.LiveWallGame(steps=lw.TH, state="bar")
    frame = game.frame()
    assert check(frame) == "" and check(frame) == ""
    shifted = lw.np.roll(frame, 10, axis=1)
    shifted[:, 808:] = frame[:, 808:]
    assert check(shifted) == "the bar moved"


def test_a_first_wall_whose_button_is_never_found_aborts_after_its_tries(window_config):
    config = walls_config(window_config)
    game = th_game(None)
    upgrade, status, why = run_walls(config, game, budget=1, pay="gold")
    # Never two passing looks: the bar's wait ends it (nothing was bought, aborted).
    assert status is UpgradeStatus.ABORTED and why.startswith("wall bar: price None")
    assert upgrade._walls_bought == 0 and game.gold == 14_000_000
    assert lw.BARE_GOLD not in game.taps and game.strays == []


def test_a_first_wall_missed_on_every_tap_aborts_with_every_frame_captured(window_config):
    # The looks of wait_bar pass, every frame A misses: BUTTON_TRIES tries, no tap.
    config = walls_config(window_config)
    misses = {2 + 3 * k for k in range(BUTTON_TRIES)}
    game = th_game(misses)
    upgrade, status, why = run_walls(config, game, budget=1, pay="gold")
    assert (status, why) == (
        UpgradeStatus.ABORTED,
        "the wall button tap was withheld: the button is not found",
    )
    assert upgrade._walls_bought == 0 and lw.BARE_GOLD not in game.taps
    assert captures(game) == ["menu_wall_button_a"] * BUTTON_TRIES


def test_a_later_wall_whose_button_is_never_found_ends_the_call_done(window_config):
    # Live 21.12., run 66: the first wall was paid, the second wall's button was not
    # found; the call aborted and the menu stopped for the run. Now: done, one wall.
    config = walls_config(window_config)
    game = Flicker("live_bar1", None, at=1)
    upgrade, status, why = run_walls(config, game, budget=3)
    assert (status, why) == (UpgradeStatus.DONE, "")
    assert (upgrade._walls_bought, upgrade._spent) == (1, 100_000)
    assert game.elixir == 13_200_000 and game.strays == []
    assert len(entries(game)) == 2 and game.taps.count(lw.BARE_ELIXIR) == 1
    assert captures(game) == ["menu_wall_bar"]


def test_a_later_wall_missed_on_every_tap_ends_the_call_done(window_config):
    config = walls_config(window_config)
    misses = {2 + 3 * k for k in range(BUTTON_TRIES)}
    steps = (lw.LIVE[0], replace(lw.LIVE[1], bar="live_bar0"))
    game = Flicker("live_bar1", misses, at=1, steps=steps)
    upgrade, status, why = run_walls(config, game, budget=3)
    assert (status, why) == (UpgradeStatus.DONE, "")
    assert upgrade._walls_bought == 1 and game.elixir == 13_200_000
    assert captures(game) == ["menu_wall_button_a"] * BUTTON_TRIES
    assert game.taps.count(lw.BARE_ELIXIR) == 1 and game.strays == []


def test_a_later_wall_missed_once_is_bought_after_all(window_config):
    config = walls_config(window_config)
    game = Flicker("live_bar1", {2}, at=1)
    upgrade, status, why = run_walls(config, game, budget=3)
    assert (status, why) == (UpgradeStatus.DONE, "")
    assert upgrade._walls_bought == 3 and game.elixir == 13_300_000 - 450_000
    assert captures(game) == ["menu_wall_button_a"]


class BadDialog(lw.LiveWallGame):
    """The second wall's dialog shows the first one's price (a check fails)."""

    def frame(self):
        if self.state == "dialog" and self.step == 2:
            frame = lw.np.zeros((750, 1200, 3), lw.np.uint8)
            lw.frames.put(frame, lw.crop("live_dlg0"), lw.DLG_AT)
            return lw.mg.MenuGame.stamp(self, frame)
        return super().frame()


def test_a_later_wall_whose_dialog_fails_its_check_stays_an_abort(window_config):
    # Past the button nothing is softened: a dialog not as expected aborts the call.
    config = walls_config(window_config)
    game = BadDialog()
    upgrade, status, why = run_walls(config, game, budget=3)
    assert status is UpgradeStatus.ABORTED and why.startswith("dialog check")
    assert upgrade._walls_bought == 2 and game.taps[-1] == lw.BARE_ELIXIR


def test_the_live_bar_of_wall_x_87_passes_every_check():
    # 22.12., runs 90 to 92: the gold price was unread, and the gap of 8 px below the
    # selected row (a Crafting Station follows) made it a box too high for a row.
    frame = lw.panel("live_sel87")
    lw.frames.put(frame, lw.crop("live_bar87"), lw.BAR_AT)
    page = read_page(frame)
    (row,) = [row for row in page.rows if row.selected]
    assert (row.kind, row.count, row.badge, row.price) == (RowKind.WALL, 87, 11, 250_000)
    for pay in ("gold", "elixir"):
        check = settled_check(row, pay)
        assert (check(frame), check(frame)) == ("", "")


def test_a_selected_row_between_two_crafting_stations_is_the_selected_row():
    # 23.12., run 111, twice: the 8 px gap above the row made its box a cut one, so the
    # wall round ended after every row that was bought.
    page = read_page(lw.panel("live_sel159"))
    (row,) = [row for row in page.rows if row.selected]
    assert (row.kind, row.count, row.badge, row.price) == (RowKind.WALL, 159, 12, 500_000)
    assert not row.partial and row.top > 294


def test_a_bar_that_is_right_only_at_the_deadline_gets_its_second_look():
    # Live 23.12. (run 122): the call ended "wall bar: " with ten walls to buy on screen.
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds

    def wait(check):
        now[0] = 0.0
        frame = mf.menu_frame(wg.WALL_PAGES[0])
        tapper = SimpleNamespace(shot=lambda: frame, screen=lambda _: Screen.BUILDER_MENU)
        return wait_bar(tapper, check, sleep=sleep, clock=lambda: now[0], capture=None, wait_s=2.0)

    assert wait(lambda _: "" if now[0] >= 2.0 else "not yet") is None and now[0] > 2.0
    # One good look alone never counts.
    assert wait(lambda _: "" if now[0] == 2.0 else "gone") == (
        UpgradeStatus.ABORTED,
        "wall bar: gone",
    )


@pytest.mark.parametrize(
    ("totals", "expected"),
    [
        # Readable for the first time at the deadline (the fifth look).
        ([None] * 4 + [500, 500], (500, "")),
        ([None] * 4 + [500, 700, 700], (None, "row bar: the total changed")),
        ([None] * 4 + [500, None, 500, 500], (None, "row bar: unread")),
    ],
)
def test_a_row_total_first_read_at_the_deadline_gets_its_second_look(monkeypatch, totals, expected):
    now, left = [0.0], iter(totals)

    def sleep(seconds):
        now[0] += seconds

    def bar(_):
        total = next(left)
        return SimpleNamespace(buttons=[SimpleNamespace(price=total)], unread=total is None)

    monkeypatch.setattr(row_run, "read_row_bar", bar)
    monkeypatch.setattr(row_run, "is_builder_menu", lambda frame: True)
    monkeypatch.setattr(row_run, "selected_problem", lambda frame, row: "")
    monkeypatch.setattr(row_run, "row_bar_problem", lambda b, level: "unread" if b.unread else "")
    call = SimpleNamespace(
        tapper=SimpleNamespace(shot=lambda: None, screen=lambda _: Screen.BUILDER_MENU),
        _clock=lambda: now[0],
        _sleep=sleep,
        _open_s=2.0,
        _capture=None,
    )
    assert row_run.WallRows._row_total(call, None, 11) == expected
