"""The walls of one menu call on the real crops of 21.12. (``menu_live_walls``): several
walls paid from one storage with the list read again between them, a wall ring on the
dearest row, the bar without rings, and where the call stops."""

from dataclasses import replace

import menu_live_walls as lw
from test_upgrade_menu_flow import flow, menu_config

from cocbot.geometry import Point
from cocbot.state import Screen
from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_menu_kinds import MENU_BUDGETS
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_menu_walls_run import Village, wall_block
from cocbot.upgrade_priority import MenuDecision, PriorityChooser, PriorityTable
from cocbot.upgrade_result import UpgradeStatus
from cocbot.upgrade_tap import TapRecord

FULL_FILL = 0.95


def walls_config(window_config, **menu):
    settings = {"walls_first_when_full": True, "heroes": False, **menu}
    return menu_config(window_config, **settings)


def chooser(config):
    table = PriorityTable(("defense",), {"defense": ("archer_tower",)})
    return PriorityChooser(
        table,
        config.upgrade.menu,
        game_caps(),
        wall_resources=("gold", "elixir"),
        wall_min_fill=FULL_FILL,
    )


def row_of(name, badge):
    page = read_page(lw.panel(name))
    assert page is not None
    return next(row for row in page.rows if row.name_id == "wall" and row.badge == badge)


def village(game):
    return Village((game.free, game.total), {"gold": game.gold, "elixir": game.elixir})


def run_walls(config, game, *, budget, pick=None, first=None):
    upgrade = flow(config, game, chooser=pick or chooser(config))
    upgrade._wall_budget = budget
    step = game.steps[0]
    status, why = upgrade._walls(first or row_of(step.menu, step.badge), "elixir", village(game))
    return upgrade, status, why


def entries(game):
    return [t for t in game.taps if t.x == 940]


# -- the page ----------------------------------------------------------------------------


def test_every_wall_row_must_lie_on_the_page():
    page = read_page(lw.panel("live_list0"))
    assert [(r.badge, r.count) for r in wall_block(page)] == [(13, 1), (11, 268), (10, 2)]
    # Rows cut at an edge: a wall row could hide below; nothing is chosen.
    cut = replace(page, rows=page.rows[:-2])
    assert wall_block(cut) is None
    assert (
        wall_block(replace(page, rows=tuple(r for r in page.rows if r.name_id != "wall"))) is None
    )


# -- several walls -----------------------------------------------------------------------


def test_three_walls_in_one_call_the_cheapest_row_each_time(window_config):
    config = walls_config(window_config)
    game = lw.LiveWallGame()
    upgrade, status, why = run_walls(config, game, budget=3)
    assert (status, why) == (UpgradeStatus.DONE, "")
    assert (upgrade._walls_bought, upgrade._rings_used, upgrade._spent) == (3, 0, 450_000)
    assert game.elixir == 13_300_000 - 450_000 and game.strays == []
    # Each wall: its row, the beige elixir button, the green confirm; the rows moved.
    assert [t.y for t in entries(game)] == [509, 509, 497]
    assert game.taps.count(lw.BARE_ELIXIR) == 3 and game.taps.count(lw.BARE_GOLD) == 0
    assert upgrade.tapper.rounds == 2


def test_the_call_stops_once_the_storage_is_below_the_fraction(window_config):
    # 13.3 M of 14 M (95 %); after one wall 13.2 M is below 94.5 %.
    config = walls_config(window_config, walls_until_fraction=0.945)
    game = lw.LiveWallGame()
    upgrade, status, why = run_walls(config, game, budget=20)
    assert status is UpgradeStatus.DONE and upgrade._walls_bought == 1
    assert game.elixir == 13_200_000 and len(entries(game)) == 1 and game.strays == []


def test_the_budget_of_the_call_is_the_most(window_config):
    config = walls_config(window_config)
    game = lw.LiveWallGame()
    upgrade, status, _ = run_walls(config, game, budget=2)
    assert status is UpgradeStatus.DONE and upgrade._walls_bought == 2
    assert game.elixir == 13_100_000 and len(entries(game)) == 2


def test_without_a_picker_only_the_decided_wall_is_bought(window_config):
    class OnlyChoose:
        def choose(self, snapshot):
            return MenuDecision(None, None, "-")

    config = walls_config(window_config)
    game = lw.LiveWallGame()
    upgrade, status, _ = run_walls(config, game, budget=3, pick=OnlyChoose())
    assert status is UpgradeStatus.DONE and upgrade._walls_bought == 1


# -- rings -------------------------------------------------------------------------------


def test_one_ring_on_the_dearest_row_is_spent_and_proven(window_config):
    config = walls_config(window_config, use_wall_rings=True)
    game = lw.LiveWallGame(steps=lw.RING)
    # The decision was the cheapest row (level 10); the ring goes to the dearest (13).
    upgrade, status, why = run_walls(config, game, budget=1, first=row_of("ring_list", 10))
    assert (status, why) == (UpgradeStatus.DONE, "")
    assert (upgrade._walls_bought, upgrade._rings_used, upgrade._spent) == (1, 1, 0)
    assert game.taps[1:] == [lw.RING_BUTTON, lw.RING_CONFIRM, lw.RING_USE]
    assert game.elixir == 13_300_000 and game.strays == []
    kinds = [r.kind for r in upgrade.tapper.taps]
    assert kinds == ["menu_entry", "wall_ring", "ring_confirm", "ring_use"]


def test_a_ring_after_a_long_list_read_keeps_room_for_its_use_and_the_x(window_config):
    # The list read to its end and the swipes back used every menu_page swipe (8 + 4):
    # the ring's four inputs and the menu's X must still fit in the call.
    config = walls_config(window_config, use_wall_rings=True)
    game = lw.LiveWallGame(steps=lw.RING)
    upgrade = flow(config, game, chooser=chooser(config))
    menu = upgrade.tapper
    menu.taps.append(TapRecord("menu_open", "face", Point(0, 0), Screen.VILLAGE, 0.0))
    for at in range(MENU_BUDGETS["menu_page"]):
        menu.taps.append(TapRecord("menu_page", "p", Point(0, 0), Screen.BUILDER_MENU, at))
    menu._used.update({"menu_open": 1, "menu_page": MENU_BUDGETS["menu_page"]})
    upgrade._wall_budget = 1
    first = row_of("ring_list", 10)
    status, why = upgrade._walls(first, "elixir", village(game))
    assert (status, why) == (UpgradeStatus.DONE, "")
    assert upgrade._rings_used == 1 and menu.taps[-1].kind == "ring_use"
    assert len(menu.taps) < menu._max_inputs and menu.remaining("menu_x") == 1


def test_a_ring_not_proven_by_the_list_is_unverified(window_config):
    config = walls_config(window_config, use_wall_rings=True)
    # The list after the ring still shows "Wall x 3": the ring is not proven.
    game = lw.LiveWallGame(steps=(replace(lw.RING[0], after="ring_list"),))
    upgrade, status, why = run_walls(config, game, budget=1, first=row_of("ring_list", 10))
    assert status is UpgradeStatus.UNVERIFIED and "holds 3, not 2" in why
    assert upgrade._walls_bought == 0


class OnlyBadge(PriorityChooser):
    """The chooser with one wall row left (the dearest is the cheapest)."""

    def __init__(self, config, badge):
        super().__init__(
            PriorityTable(("defense",), {"defense": ("archer_tower",)}),
            config.upgrade.menu,
            game_caps(),
            wall_resources=("gold", "elixir"),
            wall_min_fill=FULL_FILL,
        )
        self.badge = badge

    def wall_rows(self, snapshot, *, pay, min_fill):
        found = super().wall_rows(snapshot, pay=pay, min_fill=min_fill)
        return [(index, level) for index, level in found if level == self.badge]


def test_a_bar_without_rings_pays_the_same_row_with_elixir(window_config):
    # No ring left (w10): the bar has no ring button and the beige buttons sit further
    # right; the row is the cheapest as well, so its elixir button is tapped at once.
    config = walls_config(window_config, use_wall_rings=True)
    game = lw.LiveWallGame(steps=lw.W10)
    upgrade, status, why = run_walls(config, game, budget=1, pick=OnlyBadge(config, 11))
    assert (status, why) == (UpgradeStatus.DONE, "")
    assert (upgrade._walls_bought, upgrade._rings_used, upgrade._spent) == (1, 0, 250_000)
    assert game.taps[1:] == [lw.BARE_ELIXIR, lw.CONFIRM]
    assert len(entries(game)) == 1 and game.strays == []


# -- a page that does not stand still after a wall ------------------------------------------


class Restless(lw.LiveWallGame):
    """After the first wall the menu shows the list before and after it in turn for
    ``looks`` screenshots (the rows re-sort), then the list after it."""

    def __init__(self, looks, **kwargs):
        super().__init__(**kwargs)
        self.looks = looks

    def frame(self):
        moved = self.step > 0 or self.done
        if self.state == "menu" and moved and self.looks > 0:
            self.looks -= 1
            step = self.steps[self.step - 1] if self.step else self.current
            return lw.mg.MenuGame.stamp(self, lw.panel(step.menu if self.looks % 2 else step.after))
        return super().frame()


def test_a_restless_page_after_a_wall_ends_the_call_with_the_wall_bought(window_config):
    config = walls_config(window_config)
    game = Restless(looks=40)
    upgrade, status, why = run_walls(config, game, budget=3)
    # The wall stands: done (the menu goes on), not an abort that stops it for the run.
    assert (status, why) == (UpgradeStatus.DONE, "")
    assert upgrade._walls_bought == 1 and game.elixir == 13_200_000
    assert len(entries(game)) == 1 and game.strays == []


def test_a_restless_page_after_a_ring_is_looked_at_again_until_it_stands(window_config):
    config = walls_config(window_config, use_wall_rings=True)
    game = Restless(looks=6, steps=lw.RING)
    upgrade, status, why = run_walls(config, game, budget=1, first=row_of("ring_list", 10))
    assert (status, why) == (UpgradeStatus.DONE, "")
    assert (upgrade._walls_bought, upgrade._rings_used) == (1, 1) and game.looks == 0
