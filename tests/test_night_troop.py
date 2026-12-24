"""The window of a troop and "Upgrade Units", on the pictures of 24.12.2026."""

from dataclasses import replace

import numpy as np
import pytest
from frames import data

from cocbot.geometry import Point, Region
from cocbot.night_cli import describe
from cocbot.night_rows import NightRow, Paid, night_panel, read_night_page
from cocbot.night_troop import BUTTON, framed_row, read_troop_offer, troop_dialog
from cocbot.night_vision import lab_free, troop_window, units_window
from cocbot.state import Screen
from cocbot.upgrade_vision import GEM_LIMIT, gem_anywhere, template

# Live: the row was tapped here.
TAPPED = Point(925, 275)


def window():
    return data("night/troop_dialog.png").copy()


def giant() -> NightRow:
    """The row as the panel shows it, on another picture of the same day."""
    return next(r for r in read_night_page(data("night/menu_lab.png")) if r.name == "boxer_giant")


def test_what_the_window_says():
    offer, why = read_troop_offer(window())
    assert why == "" and offer is not None
    assert (offer.level, offer.price, offer.resource) == (10, 1200000, Paid.ELIXIR)
    assert (offer.button, offer.framed.price) == (Point(932, 652), "200000")
    assert abs(offer.framed.y - TAPPED.y) <= 1


def test_the_level_of_a_row_is_the_one_it_upgrades_to():
    """The row says 10 and so does the title (the troop itself is at 9 in "Upgrade Units")."""
    row = giant()
    dialog, why = troop_dialog(window(), row, TAPPED)
    assert why == "" and dialog is not None and dialog.area == BUTTON
    assert (dialog.name, dialog.level, dialog.price, dialog.resource) == (
        row.name,
        row.level,
        row.price,
        row.resource,
    )


@pytest.mark.parametrize(
    ("tapped", "change", "why"),
    [
        (Point(925, 210), {}, "another row"),
        (Point(925, 340), {}, "another row"),
        (TAPPED, {"name": None}, "another row"),
        (TAPPED, {"price": 1300000}, "another price"),
    ],
)
def test_an_offer_of_another_row_is_none(tapped, change, why):
    dialog, reason = troop_dialog(window(), replace(giant(), **change), tapped)
    assert dialog is None and why in reason


@pytest.mark.parametrize(
    ("area", "why"),
    [
        ((slice(36, 70), slice(704, 742)), "level"),
        ((slice(25, 80), slice(1005, 1060)), "window"),
        ((slice(30, 78), slice(150, 250)), "window"),  # no arrow back
        ((slice(30, 75), slice(436, 600)), "window"),
        ((slice(620, 680), slice(980, 1030)), "icon"),
        ((slice(634, 668), slice(900, 915)), "price"),
        ((slice(604, 700), slice(828, 1038)), "green"),
        ((slice(240, 250), slice(1071, 1200)), "framed"),
        ((slice(270, 296), slice(1120, 1140)), "framed"),
    ],
)
def test_a_window_with_an_unread_part_is_no_offer(area, why):
    frame = window()
    frame[area] = 90
    dialog, reason = troop_dialog(frame, giant(), TAPPED)
    assert dialog is None and why in reason


def test_a_gem_instead_of_the_drop_is_no_offer():
    frame, gem = window(), template("upgrade/gem_button.png").image
    frame[618:682, 978:1030] = frame[690, 1000]
    frame[630 : 630 + gem.shape[0], 984 : 984 + gem.shape[1]] = gem
    assert gem_anywhere(frame, BUTTON) >= GEM_LIMIT
    offer, why = read_troop_offer(frame)
    assert offer is None and "icon" in why


def test_a_window_under_another_one_is_not_read():
    dark = (window() * 0.55).astype(np.uint8)
    assert read_troop_offer(dark)[0] is None and troop_window(dark) is None


def test_upgrade_units_has_an_x_and_no_offer():
    frame = data("night/upgrade_units.png")
    assert units_window(frame) == troop_window(window())
    assert troop_window(frame) is None and units_window(window()) is None
    assert read_troop_offer(frame)[0] is None and framed_row(frame) is None
    # Its button is recognised as one for gems.
    assert gem_anywhere(frame, Region(860, 140, 176, 80)) >= GEM_LIMIT
    assert gem_anywhere(window(), BUTTON) < GEM_LIMIT


def test_the_panel_afterwards_proves_the_purchase():
    frame = data("night/menu_lab_busy.png")
    assert night_panel(frame) == "lab" and lab_free(frame, panel_open=True) == (0, 1)
    assert read_night_page(frame)[0].busy


def test_night_read_describes_the_window():
    lines = describe(window(), Screen.NIGHT_TROOP_DIALOG)
    assert "level 10 for 1200000 elixir" in lines[1]
