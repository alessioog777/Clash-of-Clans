"""The title "Wall (Level N)" of a wall's bar, read on the live bars of 21.12.

``tests/data/menu/walls/heap_bar.png`` and ``dark_front_bar.png`` are
Region(236, 455, 330, 257) of ``captures/20261221-214841-946_menu_wall_bar.png`` (the
live failure: a gold heap of the map behind "el 10)", the level was not read) and of
``captures/en/wall/walls/20261221-203500-263_gold17_bar.png`` (a dark map in front of the
"W": taken for a word). Checked by eye: the bar only, no name.
"""

import frames
import menu_wall_game as wg
import pytest

from cocbot.upgrade_menu_wall import banner_level, bar_problem, read_wall_bar, wall_button

BARE_GOLD, BARE_ELIXIR = wg.Point(350, 659), wg.Point(456, 659)


def bar_frame(name: str):
    frame = wg.mf.menu_frame("menu_e07_wall_sel")
    frames.put(frame, frames.data(f"menu/walls/{name}.png"), wg.BAR_AT)
    return frame


@pytest.mark.parametrize("name", ["heap_bar", "dark_front_bar", "pale_front_bar"])
def test_the_level_of_a_live_bar_is_read(name):
    frame = bar_frame(name)
    assert banner_level(frame) == (True, 10)
    bar = read_wall_bar(frame)
    assert [(b.centre, b.resource, b.price) for b in bar.buttons] == [
        (BARE_GOLD, "gold", 250_000),
        (BARE_ELIXIR, "elixir", 250_000),
    ]
    for resource, point in (("gold", BARE_GOLD), ("elixir", BARE_ELIXIR)):
        assert bar_problem(bar, level=10, resource=resource, price=250_000) == ""
        assert wall_button(frame, level=10, resource=resource, price=250_000) == point


@pytest.mark.parametrize(
    ("level", "price", "why"),
    [
        (11, 250_000, "banner_level 10 not 11"),
        (9, 250_000, "banner_level 10 not 9"),
        (10, 500_000, "price 250000 not 500000"),
    ],
)
def test_the_live_bar_of_level_10_is_no_other_bar(level, price, why):
    frame = bar_frame("heap_bar")
    assert bar_problem(read_wall_bar(frame), level=level, resource="elixir", price=price) == why
    assert wall_button(frame, level=level, resource="elixir", price=price) is None


def test_a_word_in_front_of_wall_still_hides_the_banner():
    # "Wa" of the title copied in front of its "W" (x 30..56 of the crop): a pale fill
    # there is a word, as "Town" of "Town Hall (Level N)" would be.
    crop = frames.data("menu/walls/heap_bar.png").copy()
    crop[18:50, 30:56] = crop[18:50, 60:86]
    frame = wg.mf.menu_frame("menu_e07_wall_sel")
    frames.put(frame, crop, wg.BAR_AT)
    assert banner_level(frame) == (False, None)
    assert bar_problem(read_wall_bar(frame), level=10, resource="elixir", price=250_000) == (
        "no_banner"
    )


def test_a_grey_button_of_the_live_bar_is_not_tapped():
    # The elixir button's beige body painted grey: one beige button only.
    crop = frames.data("menu/walls/heap_bar.png").copy()
    body = crop[186:222, 180:260]
    body[:] = body.mean(axis=2, keepdims=True).astype(body.dtype)
    frame = wg.mf.menu_frame("menu_e07_wall_sel")
    frames.put(frame, crop, wg.BAR_AT)
    assert wall_button(frame, level=10, resource="elixir", price=250_000) is None
