"""The panel and the upgrade window, on the pictures of 23.12.2026."""

import numpy as np
import pytest
from frames import data

from cocbot.geometry import Point
from cocbot.night_names import NAMES, UNSEEN, dialog_name, mask
from cocbot.night_rows import (
    NightDialog,
    Paid,
    night_panel,
    read_night_dialog,
    read_night_page,
    read_row,
)
from cocbot.upgrade_menu_rows import RowBox
from cocbot.upgrade_vision import GEM_LIMIT, gem_anywhere


def night(name):
    return data(f"night/{name}")


def rows(name):
    return {
        row.name: (row.count, row.level, row.price, row.affordable, row.resource)
        for row in read_night_page(night(name))
        if row.name and not row.new
    }


GOLD, ELIXIR = Paid.GOLD, Paid.ELIXIR


def test_the_rows_of_the_builders():
    assert rows("menu_1.png") == {
        "wall": (122, 5, 150000, True, GOLD),
        "star_laboratory": (1, 7, 2000000, False, ELIXIR),
        "battle_machine": (1, 6, 1500000, False, ELIXIR),
        "healing_hut": (1, 2, 2000000, False, ELIXIR),
        "gold_storage": (2, 7, 1500000, False, ELIXIR),
        "gem_mine": (1, 6, 1500000, False, ELIXIR),
    }
    assert rows("menu_3.png")["cannon"] == (2, 7, 1800000, False, GOLD)
    assert rows("menu_3.png")["double_cannon"] == (1, 7, 2200000, False, GOLD)
    assert rows("menu_3.png")["giant_cannon"] == (1, 2, 2100000, False, GOLD)
    last = rows("menu_4.png")
    assert last["builder_hall"] == (1, 8, 2800000, False, GOLD)
    assert last["ottos_outpost"] == (1, 2, 1000000, False, GOLD)
    assert last["archer_tower"] == (3, 6, 1200000, False, GOLD)


def test_new_rows_are_told_apart_and_the_one_for_gems_shows_gems():
    new = [row for row in read_night_page(night("menu_1.png")) if row.new]
    assert [(row.name, row.resource) for row in new] == [
        ("army_camp", ELIXIR),
        ("botos_shack", Paid.GEM),
    ]


def test_a_job_in_progress_is_busy_and_nothing_else():
    first, *others = read_night_page(night("menu_busy.png"))
    assert (first.busy, first.name, first.price) == (True, None, None)
    assert not any(row.busy for row in others)
    assert rows("menu_busy.png")["cannon"] == (1, 6, 1000000, True, GOLD)


def test_the_rows_of_the_laboratory():
    page = {row.name: row for row in read_night_page(night("menu_lab.png"))}
    assert (page["boxer_giant"].level, page["boxer_giant"].price) == (10, 1200000)
    assert page["baby_dragon"].price == 1600000
    locked = {name for name, row in page.items() if row.locked}
    assert locked == {"raged_barbarian", "sneaky_archer", "cannon_cart", "drop_ship"}


def test_which_list_the_panel_shows():
    assert night_panel(night("menu_2.png")) == "builders"
    assert night_panel(night("menu_lab.png")) == "lab"
    assert night_panel(night("village.jpg")) is None
    assert night_panel((night("menu_2.png") * 0.55).astype(np.uint8)) is None


def test_every_name_has_a_mask_or_is_known_to_have_none():
    assert {name for name in NAMES if mask(name) is None} == UNSEEN


def test_a_row_whose_name_is_changed_is_unknown():
    frame = night("menu_2.png").copy()
    # "Double Cannon" without its first word starts further right: not a "Cannon".
    frame[540:562, 870:945] = frame[545, 1050]
    page = {row.top: row for row in read_night_page(frame)}
    assert page[535].name is None


def test_the_upgrade_window():
    dialog, why = read_night_dialog(night("dialog.png"))
    assert why == "" and dialog is not None
    assert (dialog.name, dialog.level, dialog.price, dialog.resource) == (
        "star_laboratory",
        7,
        2000000,
        ELIXIR,
    )
    assert isinstance(dialog, NightDialog) and (dialog.button.x, dialog.button.y) == (604, 610)


@pytest.mark.parametrize(
    ("area", "why"),
    [
        ((slice(145, 190), slice(215, 520)), "name"),
        ((slice(84, 122), slice(703, 745)), "level"),
        ((slice(592, 626), slice(650, 705)), "icon"),
        ((slice(592, 626), slice(600, 625)), "price"),
        ((slice(70, 135), slice(940, 1010)), "window"),
    ],
)
def test_a_window_with_an_unread_part_is_no_offer(area, why):
    frame = night("dialog.png").copy()
    frame[area] = 128
    dialog, reason = read_night_dialog(frame)
    assert dialog is None and why in reason


def test_a_gem_on_the_button_is_seen_and_the_drop_is_none():
    from cocbot.night_rows import BUTTON
    from cocbot.upgrade_vision import template

    frame = night("dialog.png").copy()
    assert gem_anywhere(frame, BUTTON) < GEM_LIMIT
    gem = template("upgrade/gem_button.png").image
    frame[595 : 595 + gem.shape[0], 662 : 662 + gem.shape[1]] = gem
    assert gem_anywhere(frame, BUTTON) >= GEM_LIMIT


def test_no_name_is_read_from_another_window():
    assert dialog_name(night("cart.png")) is None


def test_the_row_right_below_the_header_with_exactly_one_job_running():
    """Both read as one box: the glow of the icon lights the border between them."""
    frame = night("menu_busy.png").copy()
    page = read_night_page(frame)
    assert all(row.name or row.busy for row in page)
    assert (page[1].name, page[1].new, page[1].tap) == ("army_camp", True, Point(925, 162))
    assert (page[1].price, page[1].affordable, page[1].resource) == (3000000, False, ELIXIR)
    # Drawn: the price once it can be paid.
    price = frame[161:186, 1040:1168]
    red = (price[:, :, 2] > 100) & (price[:, :, 2] > price[:, :, 1] * 1.6)
    price[red] = price[red][:, 2:3]
    row = read_night_page(frame)[1]
    assert (row.name, row.price, row.affordable) == ("army_camp", 3000000, True)


def test_a_header_and_a_row_without_a_border_between_them_stay_one_unread_box():
    frame = night("menu_busy.png").copy()
    frame[133, 880:1000] = 200
    odd = [row for row in read_night_page(frame) if not (row.name or row.busy)]
    assert [(row.new, row.price) for row in odd] == [(True, None)]


def test_a_box_too_low_for_a_row_is_a_cut_one():
    # The end of the list (23.12.2026): 27 px of a row at the upper edge.
    assert read_row(night("menu_4.png"), RowBox(64, 90)) is None
