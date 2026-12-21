import numpy as np
import pytest
from items_game import SLOTS, canvas, frame_of, paste

from cocbot.errors import VisionError
from cocbot.geometry import Point, Region
from cocbot.items_layout import ITEMS, TARGETED, USABLE, WITH_ICON
from cocbot.items_vision import (
    bag_shown,
    dialog_shown,
    dialog_title,
    find_slot,
    home_buttons,
    read_bar,
    read_expiry,
    sell_button,
    use_button,
)

ALL = [spec.name for spec in ITEMS]


def test_the_catalog_names_every_captured_dialog():
    assert USABLE == (
        "power_potion",
        "resource_potion",
        "builder_potion",
        "hero_potion",
        "research_potion",
    )
    assert TARGETED == ("book_of_building", "wall_ring", "hammer_of_building")
    assert len(ALL) == 14


@pytest.mark.parametrize("item", ALL)
def test_every_dialog_title_is_read_as_its_item(item):
    assert dialog_title(frame_of(f"dialog:{item}")) == item


def test_a_title_without_the_dialog_x_is_not_read():
    frame = canvas(False)
    paste(frame, "title_power_potion", "title")
    assert dialog_shown(frame) is False
    assert dialog_title(frame) is None


def test_a_dialog_no_template_knows_has_no_title():
    frame = frame_of("confirm")
    assert dialog_shown(frame) is True
    assert dialog_title(frame) is None


@pytest.mark.parametrize("item", ALL)
def test_use_is_seen_only_on_the_dialogs_that_have_it(item):
    frame = frame_of(f"dialog:{item}")
    assert (use_button(frame) is not None) == (item in USABLE)
    assert use_button(frame) in (None, Point(740, 545))
    # Sell is red on every dialog but the pet potion's (grey: none owned).
    assert sell_button(frame) == (item != "pet_potion")


def test_sell_is_never_taken_for_use():
    frame = canvas(False)
    paste(frame, "buttons_sell_only", "buttons")
    assert use_button(frame) is None
    assert sell_button(frame) is True


def test_the_backpack_and_its_slots():
    frame = frame_of("bag")
    assert bag_shown(frame) is True
    assert dialog_shown(frame) is False
    for index, name in enumerate(SLOTS):
        expected = Point((155, 305, 455, 605, 750, 900, 1045)[index % 7], (290, 440)[index // 7])
        assert find_slot(frame, name) == (expected if name in WITH_ICON else None), name


def test_an_open_dialog_hides_the_backpack():
    assert bag_shown(frame_of("dialog:power_potion")) is False


def test_no_slot_is_found_without_the_backpack():
    frame = frame_of("village")
    assert find_slot(frame, "power_potion") is None
    assert bag_shown(frame) is False


def test_the_home_buttons():
    assert home_buttons(frame_of("village")) is True
    assert home_buttons(frame_of("unknown")) is False


def test_the_treat_bar_cards():
    cards = read_bar(frame_of("bar"))
    assert cards is not None
    assert [(c.left, c.usable, c.kind, c.expires_min) for c in cards] == [
        (441, False, "lollipop", None),
        (562, False, "cake", None),
        (682, True, "cake", 21 * 60 + 52),
        (805, True, "cupcake", 23 * 60 + 18),
    ]
    assert [c.use_point for c in cards] == [None, None, Point(713, 533), Point(836, 533)]


def test_a_closed_bar_reads_none():
    assert read_bar(frame_of("village")) is None


def test_an_expiry_with_a_unit_never_captured_is_not_read():
    frame = frame_of("bar")
    # "21H 52M" with its "H" blotted out into a square: no unit template fits.
    frame[612:624, 719:730] = 255
    assert read_expiry(frame, Region(686, 606, 108, 30)) is None
    assert read_expiry(frame_of("bar"), Region(686, 606, 108, 30)) == 1312


def test_an_expiry_cut_by_its_strip_is_not_read():
    assert read_expiry(frame_of("bar"), Region(700, 606, 60, 30)) is None


def test_a_frame_of_another_size_is_refused():
    with pytest.raises(VisionError):
        bag_shown(np.zeros((100, 100, 3), np.uint8))
