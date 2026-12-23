"""The bar and the dialog of a whole row of walls, on the real crops of 22.12."""

import frames
import menu_live_walls as lw
import menu_long_game as long
import menu_rig as rig
import menu_row_game as rg
import numpy as np
import pytest

from cocbot.errors import UpgradeError
from cocbot.geometry import Point
from cocbot.upgrade_menu_listing import at_top
from cocbot.upgrade_menu_names import match_name
from cocbot.upgrade_menu_tap import check_menu_point
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_menu_wall import banner_level, bar_problem, read_wall_bar
from cocbot.upgrade_menu_wall_row import (
    read_row_bar,
    row_bar_problem,
    row_dialog_problem,
    row_dialog_shown,
    select_row_point,
    total_problem,
)
from cocbot.upgrade_vision import template

TOWER_TOP = 399
GOLD, ELIXIR = "gold", "elixir"


# -- the archer tower with a wide time (A) ---------------------------------------------------


def test_the_time_20h_is_no_text_after_the_name():
    page = read_page(rig.panel(rg.JUMP))
    row = next(row for row in page.rows if row.top == TOWER_TOP)
    assert (row.name_id, row.count, row.badge, row.price) == ("archer_tower", 1, 17, 900_000)
    assert at_top(page.rows)
    assert all(row.name_id for row in page.rows if not row.partial)


@pytest.mark.parametrize("x", [1010, 1040, 1100])
def test_any_other_text_after_the_name_still_refuses_it(x):
    # The "x 7" of the wall row above, copied behind "Archer Tower" (its name ends at 1010).
    frame = rig.panel(rg.JUMP)
    frame[TOWER_TOP + 2 : TOWER_TOP + 30, x + 2 : x + 26] = frame[335:363, 917:941]
    match = match_name(frame, TOWER_TOP, 875)
    assert match.name_id is None or match.count == 7
    letters = rig.panel(rg.JUMP)
    letters[TOWER_TOP + 2 : TOWER_TOP + 30, x + 5 : x + 35] = frame[335:363, 874:904]
    found = match_name(letters, TOWER_TOP, 875)
    assert found.name_id is None and "archer_tower" in found.reason


def test_a_text_before_the_time_or_ending_elsewhere_is_no_time():
    # The time moved left by 6 px no longer ends where a time ends.
    frame = rig.panel(rg.JUMP)
    line = frame[TOWER_TOP + 5 : TOWER_TOP + 28]
    line[:, 1126:1160] = line[:, 1132:1166].copy()
    line[:, 1160:1166] = line[:, 1125:1126]
    assert match_name(frame, TOWER_TOP, 875).reason == "text after archer_tower"


# -- the bar of one wall -----------------------------------------------------------------------


def test_the_live_bar_with_a_tower_before_its_banner_is_read():
    bar = read_wall_bar(rg.one_wall_frame())
    for pay in (GOLD, ELIXIR):
        assert bar_problem(bar, level=10, resource=pay, price=250_000) == ""


def test_select_row_is_found_on_the_bar_of_one_wall_only():
    point = select_row_point(rg.one_wall_frame())
    assert abs(point.x - rg.SELECT_ROW.x) <= 2 and abs(point.y - rg.SELECT_ROW.y) <= 2
    assert select_row_point(rg.row_frame()) is None
    assert select_row_point(rig.panel(long.LONG[5])) is None


@pytest.mark.parametrize("name", ["th_bar", "w10_bar", "ring_bar", "live_bar2", "heap_bar"])
def test_select_row_is_found_on_the_other_captured_bars(name):
    frame = lw.panel("row_sel_panel")
    frames.put(frame, lw.crop(name), lw.BAR_AT)
    assert select_row_point(frame) is not None


# -- the bar of the row --------------------------------------------------------------------------


def test_the_live_bar_of_the_row_is_read():
    bar = read_row_bar(rg.row_frame())
    assert row_bar_problem(bar, level=10) == ""
    assert [(b.resource, b.price, b.centre) for b in bar.buttons] == [
        (GOLD, rg.TOTAL, rg.ROW_GOLD),
        (ELIXIR, rg.TOTAL, rg.ROW_ELIXIR),
    ]


def test_a_glint_beside_the_total_is_no_digit():
    # Live 23.12.: a sliver 1 px wide right of the gold total of five walls.
    frame = rg.row_frame()
    frames.put(frame, lw.crop("row_row_bar_glint"), rg.ROW_BAR_AT)
    bar = read_row_bar(frame)
    assert row_bar_problem(bar, level=10) == ""
    assert [b.price for b in bar.buttons] == [1_250_000, 1_250_000]


def test_the_row_bar_is_no_bar_of_one_wall_and_the_other_way_round():
    assert banner_level(rg.row_frame()) == (False, None)
    assert bar_problem(read_wall_bar(rg.row_frame()), level=10, resource=GOLD, price=rg.TOTAL)
    assert row_bar_problem(read_row_bar(rg.one_wall_frame()), level=10) == "no_rotate_row"


def painted(x0, x1, y0=568, y1=650):
    """The live row bar with its body colour over x0..x1, y0..y1 of the frame."""
    frame = rg.row_frame()
    frame[y0:y1, x0:x1] = frame[600, 445]
    return frame


@pytest.mark.parametrize(
    ("frame", "why"),
    [
        (painted(252, 338), "no_rotate_row"),
        (painted(466, 552), "1 beige row buttons"),
        (painted(368, 377, 571, 582), "totals 500000 and 3500000"),
    ],
)
def test_a_bar_with_something_missing_is_refused(frame, why):
    assert row_bar_problem(read_row_bar(frame), level=10) == why


def test_another_level_or_a_gem_is_refused():
    assert row_bar_problem(read_row_bar(rg.row_frame()), level=11) == "banner_level 10 not 11"
    frame = rg.row_frame()
    gem = template("upgrade/gem_button.png").image
    frame[572 : 572 + gem.shape[0], 340 : 340 + gem.shape[1]] = gem
    assert row_bar_problem(read_row_bar(frame), level=10) == "gem"


@pytest.mark.parametrize(
    ("total", "most", "spendable", "why"),
    [
        (3_500_000, 20, 14_000_000, ""),
        (3_500_000, 14, 3_500_000, ""),
        (3_500_000, 13, 14_000_000, "14 walls, at most 13"),
        (3_500_000, 20, 3_499_999, "3500000 is more than the 3499999 there is"),
        (3_600_000, 20, 14_000_000, "3600000 is no multiple of 250000"),
        (250_000, 20, 14_000_000, "a row of one wall"),
        (0, 20, 14_000_000, "a row of one wall"),
    ],
)
def test_what_a_row_may_cost(total, most, spendable, why):
    assert total_problem(total, price=250_000, most=most, spendable=spendable) == why


# -- the dialog ------------------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "total"), [("gold35", 3_500_000), ("gold40", 4_000_000)])
def test_the_live_dialogs_ask_their_total_in_gold(name, total):
    frame = rg.dialog_frame(lw.crop(f"row_dlg_{name}"))
    assert row_dialog_problem(frame, total=total, resource=GOLD) == ""
    assert row_dialog_problem(frame, total=total, resource=ELIXIR) == "resource gold not elixir"
    other = 7_500_000 - total
    assert row_dialog_problem(frame, total=other, resource=GOLD) == f"amount {total} not {other}"


def test_the_composed_elixir_dialog_asks_elixir():
    frame = rg.dialog_frame(rg.elixir_dialog())
    assert row_dialog_problem(frame, total=rg.TOTAL, resource=ELIXIR) == ""
    assert row_dialog_problem(frame, total=rg.TOTAL, resource=GOLD) == "resource elixir not gold"


@pytest.mark.parametrize(
    ("name", "total", "resource", "other"),
    [
        ("elixir75", 7_500_000, ELIXIR, GOLD),
        # The "6" and the "9" were unread with digits scaled from other windows.
        ("gold65", 6_500_000, GOLD, ELIXIR),
        ("elixir975", 9_750_000, ELIXIR, GOLD),
    ],
)
def test_the_live_dialogs_of_rows_bought_by_hand(name, total, resource, other):
    # 22.12. (captures/en/more: 163602 e9, 163811 e12, 180344 g7).
    frame = rg.dialog_frame(lw.crop(f"row_dlg_{name}"))
    assert row_dialog_problem(frame, total=total, resource=resource) == ""
    assert row_dialog_problem(frame, total=total, resource=other) == (
        f"resource {resource} not {other}"
    )


def covered(x0, x1, y0, y1, colour=None):
    """The live dialog with its paper (or ``colour``) over a box of the frame."""
    frame = rg.dialog_frame(lw.crop("row_dlg_gold35"))
    frame[y0:y1, x0:x1] = frame[300, 400] if colour is None else colour
    return frame


@pytest.mark.parametrize(
    ("frame", "why"),
    [
        (covered(612, 626, 349, 367), "amount 350 not 3500000"),  # a digit gone: a gap
        (covered(571, 584, 349, 358), "amount_unread"),  # half a "3"
        (covered(654, 668, 349, 367), "amount 350000 not 3500000"),
        (covered(674, 716, 349, 367), "amount_unread"),
        (covered(715, 729, 349, 367), "resource_unread"),
        (covered(378, 824, 318, 346), "text"),
        (covered(470, 731, 230, 270), "no_row_dialog"),
        (covered(380, 580, 422, 508), "no_row_dialog"),
        (covered(630, 810, 480, 502, (90, 90, 90)), "okay_not_green"),
        (covered(676, 762, 445, 480, (60, 200, 60)), "okay"),
        (covered(500, 520, 380, 395, (40, 40, 40)), "more_text"),
    ],
)
def test_a_dialog_with_anything_else_is_refused(frame, why):
    assert row_dialog_problem(frame, total=rg.TOTAL, resource=GOLD) == why


def test_a_gem_in_the_dialog_is_refused():
    gem = template("upgrade/gem_button.png").image
    frame = rg.dialog_frame(lw.crop("row_dlg_gold35"))
    frame[285 : 285 + gem.shape[0], 740 : 740 + gem.shape[1]] = gem
    assert row_dialog_problem(frame, total=rg.TOTAL, resource=GOLD) == "gem"


def test_no_dialog_is_shown_on_any_other_frame():
    use = lw.panel("ring_use_panel")
    frames.put(use, lw.crop("ring_use"), lw.USE_AT)
    dialog = np.zeros((750, 1200, 3), np.uint8)
    frames.put(dialog, lw.crop("live_dlg2"), lw.DLG_AT)
    for frame in (use, dialog, rg.row_frame(), rg.one_wall_frame(), rig.panel(rg.JUMP)):
        assert not row_dialog_shown(frame)
        assert row_dialog_problem(frame, total=rg.TOTAL, resource=GOLD) == "no_row_dialog"


def test_the_points_of_the_row_are_where_the_buttons_are():
    for kind, spot in (
        ("wall_select_row", rg.SELECT_ROW),
        ("wall_row_buy", rg.ROW_GOLD),
        ("wall_row_buy", rg.ROW_ELIXIR),
        ("wall_row_okay", Point(720, 465)),
        ("wall_row_cancel", Point(478, 465)),
    ):
        assert check_menu_point(kind, spot) == spot
        for danger in (rg.ROTATE_ROW, rg.UPGRADE_MORE, Point(295, 561)):
            with pytest.raises(UpgradeError):
                check_menu_point(kind, danger)
