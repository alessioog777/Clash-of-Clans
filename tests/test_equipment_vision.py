import cv2
import numpy as np
import pytest
from equipment_game import PLACES, ROW_TOPS, crop, frame_of, paste

from cocbot.equipment_layout import PRICE_LINE
from cocbot.equipment_vision import (
    confirm_label,
    dialog_shown,
    forge_shown,
    read_dialog_ore,
    read_ore,
    read_price_line,
    read_rows,
    title_item,
    title_question,
)
from cocbot.errors import VisionError

# capture: item, question, confirm, price, counters (shiny, glowy, starry)
DIALOGS = {
    "tome2": ("eternal_tome", True, True, {"shiny": 1440}, (9318, 932, 61)),
    "tome3": ("eternal_tome", False, False, {"shiny": 1800, "glowy": 200}, (7878, 932, 61)),
    "tome4": ("eternal_tome", True, True, {"shiny": 1800, "glowy": 200}, (7878, 932, 61)),
    "tome5": ("eternal_tome", False, False, {"shiny": 1900}, (6078, 732, 61)),
    "arrow1": ("giant_arrow", True, True, {"shiny": 2000}, (6078, 732, 61)),
    "arrow2": ("giant_arrow", False, False, {"shiny": 2100, "glowy": 400}, (4078, 732, 61)),
    "heal1": ("healer_puppet", True, True, {"shiny": 1440}, (4078, 732, 61)),
    "heal2": ("healer_puppet", False, False, {"shiny": 1800, "glowy": 200}, (2638, 732, 61)),
    "orb1": ("dark_orb", True, True, {"shiny": 120}, (2638, 732, 61)),
    "orb2": ("dark_orb", False, False, {"shiny": 240, "glowy": 20}, (2518, 732, 61)),
    "pants1": ("metal_pants", True, True, {"shiny": 120}, (2518, 732, 61)),
    "pants2": ("metal_pants", False, False, {"shiny": 240, "glowy": 20}, (2398, 732, 61)),
    # The longest names are smaller in the list and start further left in the title.
    "boots1": ("earthquake_boots", True, True, {"shiny": 1120}, (2688, 885, 64)),
    "puppet1": ("barbarian_puppet", True, True, {"shiny": 1120}, (2688, 885, 64)),
}
PRICES = {
    "barbarian_puppet": 1120,
    "earthquake_boots": 1120,
    "giant_arrow": 2000,
    "healer_puppet": 1440,
    "dark_orb": 120,
    "metal_pants": 120,
    "eternal_tome": 1440,
    "rage_gem": 1120,
}


def test_the_forge_tab_is_told_from_the_other_screens():
    assert forge_shown(frame_of("forge")) is True
    for screen in ("village", "lab", "dialog:tome2"):
        assert forge_shown(frame_of(screen)) is False
    assert dialog_shown(frame_of("dialog:tome2")) is True
    assert dialog_shown(frame_of("forge")) is False


def test_the_ore_counters_and_every_equipped_row_are_read():
    frame = frame_of("forge")
    assert read_ore(frame) == {"shiny": 9318, "glowy": 932, "starry": 61}
    rows = read_rows(frame)
    assert [row.item for row in rows] == list(ROW_TOPS)
    assert {row.item: row.price for row in rows} == PRICES
    assert {row.item: row.top for row in rows} == ROW_TOPS
    assert all(row.tap.x == 980 and row.tap.y == row.top + 7 for row in rows)


def test_a_row_without_the_shiny_icon_has_no_price():
    frame = frame_of("forge")
    frame[115:140, 1160:1198] = (60, 90, 120)  # the first row's icon covered
    rows = {row.item: row for row in read_rows(frame)}
    assert rows["barbarian_puppet"].price is None
    assert rows["earthquake_boots"].price == 1120


def test_a_row_without_its_equipped_status_is_left_out():
    frame = frame_of("forge")
    frame[118:140, 905:975] = (60, 90, 120)
    assert "barbarian_puppet" not in {row.item for row in read_rows(frame)}


@pytest.mark.parametrize("name", list(DIALOGS))
def test_every_dialog_is_read(name):
    item, question, confirm, price, ore = DIALOGS[name]
    frame = frame_of(f"dialog:{name}")
    assert title_item(frame) == item
    assert title_question(frame) is question
    assert confirm_label(frame) is confirm
    assert read_price_line(frame) == price
    assert read_dialog_ore(frame) == dict(zip(("shiny", "glowy", "starry"), ore, strict=True))


def test_the_counters_drop_by_exactly_the_price():
    before = read_dialog_ore(frame_of("dialog:tome2"))
    after = read_dialog_ore(frame_of("dialog:tome3"))
    assert before["shiny"] - after["shiny"] == 1440
    assert before["glowy"] == after["glowy"]
    before = read_dialog_ore(frame_of("dialog:tome4"))
    after = read_dialog_ore(frame_of("dialog:tome5"))
    assert (before["shiny"] - after["shiny"], before["glowy"] - after["glowy"]) == (1800, 200)


def _button(name: str) -> np.ndarray:
    return crop(f"{name}_btn").copy()


def _with_button(name: str, image: np.ndarray) -> np.ndarray:
    frame = frame_of(f"dialog:{name}")
    paste(frame, "", "btn", image)
    return frame


def _line_box(left: int, right: int) -> tuple[slice, slice]:
    at = PLACES["btn"]
    y0 = PRICE_LINE.y - at.y
    return slice(y0 + 2, y0 + PRICE_LINE.h - 4), slice(left - at.x, right - at.x)


def test_an_icon_that_is_no_ore_makes_the_price_unread():
    image = _button("tome2")
    rows, cols = _line_box(996, 1036)
    # A green gem-like blob with a dark outline where the shiny icon was.
    image[rows, cols] = (40, 200, 60)
    image[rows, cols][::6, :] = (10, 10, 10)
    assert read_price_line(_with_button("tome2", image)) is None


def test_a_number_without_its_icon_makes_the_price_unread():
    image = _button("tome2")
    rows, cols = _line_box(996, 1036)
    image[rows, cols] = image[rows, 5:45]  # button green over the icon
    assert read_price_line(_with_button("tome2", image)) is None


def test_a_grey_button_is_no_confirm():
    grey = cv2.cvtColor(cv2.cvtColor(_button("tome2"), cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    frame = _with_button("tome2", grey)
    assert confirm_label(frame) is False


def test_a_frame_of_another_size_is_refused():
    with pytest.raises(VisionError):
        forge_shown(np.zeros((100, 100, 3), np.uint8))
