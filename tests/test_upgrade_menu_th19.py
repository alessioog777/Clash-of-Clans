"""What town hall 19 writes otherwise (real crops of 27.12., checked by eye: no names).

* ``wall_bar_th19``: Region(236, 455, 330, 257), the bar of a level 19 wall: 10 000 000 gold
  in red (the storage held 9 million), 10 000 000 elixir in white, the ring button.
* ``builders_tab_1of6`` and ``builders_strip_1of6``: "1/6" on the open menu's tab and above
  the shop button of the village.
"""

import frames
import menu_frames as mf
import numpy as np

from cocbot.geometry import Point
from cocbot.state import Screen
from cocbot.upgrade_layout import BUILDER_STRIP
from cocbot.upgrade_menu_layout import BUILDERS_TAB
from cocbot.upgrade_menu_screens import read_builders
from cocbot.upgrade_menu_wall import bar_problem, read_wall_bar, wall_button

PRICE = 10_000_000


def bar_frame():
    frame = mf.menu_frame("menu_e01_p5")
    frames.put(frame, frames.data("menu/wall_bar_th19.png"), Point(236, 455))
    return frame


def test_the_eight_digits_of_a_wall_bar_are_read():
    bar = read_wall_bar(bar_frame())
    assert (bar.banner, bar.level, bar.ring, bar.gem) == (True, 19, True, False)
    assert [(b.resource, b.beige, b.price) for b in bar.buttons] == [
        ("gold", True, None),  # red: the storage does not hold it
        ("elixir", True, PRICE),
    ]


def test_only_the_button_that_can_pay_is_found():
    frame = bar_frame()
    assert wall_button(frame, level=19, resource="elixir", price=PRICE) == Point(403, 659)
    assert wall_button(frame, level=19, resource="gold", price=PRICE) is None
    assert wall_button(frame, level=19, resource="elixir", price=1_000_000) is None
    bar = read_wall_bar(frame)
    assert bar_problem(bar, level=19, resource="gold", price=PRICE) == f"price None not {PRICE}"


def test_one_free_builder_of_six_is_read_in_the_menu_and_in_the_village():
    frame = np.full((750, 1200, 3), 50, np.uint8)
    for name, region in (("tab", BUILDERS_TAB), ("strip", BUILDER_STRIP)):
        frames.put(frame, frames.data(f"menu/builders_{name}_1of6.png"), Point(region.x, region.y))
    assert read_builders(frame, Screen.BUILDER_MENU) == (1, 6)
    assert read_builders(frame, Screen.VILLAGE) == (1, 6)
