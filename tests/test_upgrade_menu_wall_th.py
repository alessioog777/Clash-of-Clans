"""The wall row right above the town hall row, selected (live 21.12. 20:26, "Wall x 211"):
its white border leaves one dark row between it and the town hall, lit by the town hall's
glow, so that both rows read as one box and the wall button was withheld on frame B
(``menu_live_walls.TH``, real crops)."""

import menu_live_walls as lw
from test_upgrade_menu_flow import flow
from test_upgrade_menu_walls_first import chooser, village, walls_config

from cocbot.upgrade_menu_rows import row_boxes
from cocbot.upgrade_menu_tap import check_menu_point
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_menu_wall import read_wall_bar, wall_button
from cocbot.upgrade_menu_wall_flow import bar_check, selected_problem
from cocbot.upgrade_menu_walls_run import NO_RING
from cocbot.upgrade_result import UpgradeStatus

PRICE = 250_000


def scene(state):
    game = lw.LiveWallGame(steps=lw.TH)
    game.state = state
    return game.frame()


def rows(name):
    page = read_page(lw.panel(name))
    assert page is not None
    return [(r.name_id, r.count, r.badge, r.price, r.selected) for r in page.rows[1:-1]]


def test_the_selected_row_above_the_town_hall_is_its_own_row():
    boxes = [(b.top, b.bottom, b.selected) for b in row_boxes(lw.panel("th_sel"))]
    assert (479, 537, True) in boxes and (544, 628, False) in boxes
    walls = [r for r in rows("th_sel") if r[0] == "wall"]
    assert walls == [
        ("wall", 1, 13, 750_000, False),
        ("wall", 59, 12, 500_000, False),
        ("wall", 211, 11, PRICE, True),
    ]
    assert rows("th_sel")[-1] == ("town_hall", 1, None, 4_500_000, False)
    # The same list unselected reads alike, but for the selection.
    assert [r[:4] for r in rows("th_list")] == [r[:4] for r in rows("th_sel")]


def test_the_bar_of_the_frame_gives_the_gold_and_the_elixir_button():
    frame = scene("bar")
    bar = read_wall_bar(frame)
    assert (bar.banner, bar.level, bar.ring, bar.gem) == (True, 10, False, False)
    row = next(r for r in read_page(frame).rows if r.badge == 11)
    assert selected_problem(frame, row) == ""
    for pay, point in (("gold", lw.BARE_GOLD), ("elixir", lw.BARE_ELIXIR)):
        assert bar_check(frame, row, pay) == ""
        assert wall_button(frame, level=10, resource=pay, price=PRICE) == point
        assert check_menu_point("wall_bar", point) == point
    # Another level or price is no button.
    assert wall_button(frame, level=11, resource="gold", price=PRICE) is None
    assert wall_button(frame, level=10, resource="gold", price=500_000) is None


def test_no_ring_on_the_dearest_row_goes_on_to_the_cheapest_and_pays_it(window_config):
    # Rings on: the dearest row (level 13) is tapped first; its bar has no ring button
    # (stood in for by ``_ring``), so the cheapest row, right above the town hall, is
    # tapped and paid with gold.
    config = walls_config(window_config, use_wall_rings=True)
    game = lw.LiveWallGame(steps=lw.TH, gold=14_000_000)
    upgrade = flow(config, game, chooser=chooser(config))
    upgrade._wall_budget = 1
    rung = []

    def no_ring(row, _village):
        rung.append(row.badge)
        game.strays.remove(("tap", game.taps[-1]))  # the dearest row's tap: no bar here
        return NO_RING

    upgrade._ring = no_ring
    page = read_page(lw.panel("th_list"))
    first = next(r for r in page.rows if r.badge == 11)
    status, why = upgrade._walls(first, "gold", village(game))
    assert (status, why) == (UpgradeStatus.DONE, "")
    assert rung == [13]
    assert (upgrade._walls_bought, upgrade._rings_used, upgrade._spent) == (1, 0, PRICE)
    assert game.gold == 14_000_000 - PRICE and game.strays == []
    assert game.taps[-2:] == [lw.BARE_GOLD, lw.CONFIRM]
    assert [t.y for t in game.taps if t.x == 940] == [366, 497]
