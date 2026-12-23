"""The bar of a selected obstacle: the three real ones, and one thing wrong at a time."""

from dataclasses import replace
from itertools import pairwise

import cv2
import numpy as np
import pytest
import upgrade_rig
from frames import data, put, template
from obstacles_game import BAR_AT, with_bar

from cocbot.geometry import Point, Region
from cocbot.obstacles_bar import (
    KIND_TITLES,
    TITLES,
    bar_problem,
    bar_shown,
    read_bar,
    read_title,
    same_bar,
)
from cocbot.obstacles_tap import remove_problem
from cocbot.obstacles_vision import KINDS

STORAGES = {"gold": 1_000_000, "elixir": 6_500_000}
TITLE = Region(440, 520, 320, 32)
PRICE = Region(508, 562, 79, 22)
ICON = Region(528, 584, 38, 34)


def frame_with(bar: str):
    return with_bar(upgrade_rig.home(), bar)


def problem(frame, kind="bush", *, max_price=10_000, storages=None, reserve=None) -> str:
    return bar_problem(
        read_bar(frame),
        kind,
        max_price=max_price,
        storages=STORAGES if storages is None else storages,
        reserve=reserve or {},
    )


@pytest.mark.parametrize(
    ("bar", "title", "price"),
    [
        ("bar_bush", "bush", 250),
        ("bar_bush_plain", "bush", 250),
        ("bar_mushroom", "mushroom", 100),
        # Live 23.12.2026: four digits stand on the bar without the usual gap.
        ("bar_fir", "tree", 2000),
        ("bar_tree", "tree", 7500),
        ("bar_trunk", "trunk", 1000),
        ("bar_log", "trunk", 1000),
        ("bar_gem_box", "gem_box", 1000),
        # Live 23.12.2026: five digits are wider than the strip once was.
        ("bar_big_tree", "tree", 10_000),
        ("bar_clashmas_tree", "clashmas_tree", 25_000),
    ],
)
def test_the_real_bars_are_read(bar, title, price):
    seen = read_bar(frame_with(bar))
    resource = "gold" if title == "clashmas_tree" else "elixir"
    assert (seen.title, seen.price, seen.resource) == (title, price, resource)
    assert seen.tap == Point(547, 605)
    assert (seen.removes, seen.body, seen.red, seen.gem, seen.others) == (1, True, False, False, 0)
    assert len(seen.blue) == 1
    kinds = [kind for kind, titles in KIND_TITLES.items() if title in titles]
    assert kinds and all(problem(frame_with(bar), kind, max_price=price) == "" for kind in kinds)
    assert remove_problem(seen) == ""


def test_a_title_must_fit_the_kind_that_was_tapped():
    assert problem(frame_with("bar_bush"), "mushroom") == "other_title"
    assert problem(frame_with("bar_bush"), "tree") == "other_title"
    assert problem(frame_with("bar_tree"), "trunk_a") == "other_title"
    assert problem(frame_with("bar_trunk"), "fir") == "other_title"
    assert problem(frame_with("bar_clashmas_tree"), "tree", max_price=30_000) == "other_title"


def test_every_kind_that_is_found_has_a_title():
    assert set(KIND_TITLES) == set(KINDS)
    assert {title for titles in KIND_TITLES.values() for title in titles} == set(TITLES)


def test_four_digits_with_a_gap_or_a_lost_digit_are_no_price():
    frame = frame_with("bar_tree")
    # The second digit gone: "7 00" is neither 700 nor 7500.
    label = PRICE.crop(frame)
    white = np.flatnonzero((label.min(axis=2) >= 200).any(axis=0))
    starts = [x for i, x in enumerate(white) if i == 0 or x - white[i - 1] > 1]
    label[:, starts[1] - 1 : starts[2] - 1] = (120, 170, 190)
    assert read_bar(frame).price is None
    assert problem(frame, "tree") == "price_unread"


def digit_columns(label) -> list[np.ndarray]:
    """The digits of a price with their soft edges, cut in the gaps of a real bar."""
    white = (label.min(axis=2) >= 200).astype(np.uint8)
    boxes = cv2.connectedComponentsWithStats(white, connectivity=8)[2][1:]
    spans = sorted((int(x), int(x + w)) for x, _, w, _, area in boxes if area >= 20)
    cuts = [spans[0][0] - 1, *((a[1] + b[0]) // 2 for a, b in pairwise(spans)), spans[-1][1] + 1]
    return [label[:, a:b].copy() for a, b in pairwise(cuts)]


@pytest.mark.parametrize("shift", [-3, -2, -1, 0, 1, 2, 3])
@pytest.mark.parametrize("order", ["2000", "20000", "50000", "25000", "75000"])
def test_a_price_of_five_digits_never_loses_one(order, shift):
    two, zero, _, _ = digit_columns(PRICE.crop(frame_with("bar_fir")))
    seven, five, _, _ = digit_columns(PRICE.crop(frame_with("bar_tree")))
    digits = [{"2": two, "0": zero, "7": seven, "5": five}[digit] for digit in order]
    frame = frame_with("bar_fir")
    cover(frame, PRICE)
    x = 547 + shift - sum(d.shape[1] for d in digits) // 2
    for digit in digits:
        put(frame, digit, Point(x, PRICE.y))
        x += digit.shape[1]
    assert read_bar(frame).price in ({2000} if order == "2000" else {None, int(order)})


@pytest.mark.parametrize("side", ["left", "right"])
def test_a_hidden_outer_digit_is_no_shorter_price(side):
    frame = frame_with("bar_tree")
    label = PRICE.crop(frame)
    white = np.flatnonzero((label.min(axis=2) >= 200).any(axis=0))
    width = digit_columns(label)[0 if side == "left" else -1].shape[1] + 1
    if side == "left":
        label[:, : white[0] + width] = (120, 170, 190)
    else:
        label[:, white[-1] + 1 - width :] = (120, 170, 190)
    assert read_bar(frame).price is None


def test_without_a_shovel_the_only_button_sits_in_the_middle():
    frame = frame_with("bar_bush")
    bar = frame[552:660, 494:603].copy()
    grass = np.full((108, 220, 3), (60, 150, 120), np.uint8)
    put(frame, grass, Point(490, 552))
    put(frame, bar, Point(546, 552))
    seen = read_bar(frame)
    assert seen.tap == Point(599, 605)
    assert seen.blue == ()
    assert problem(frame) == ""
    assert remove_problem(seen) == ""
    assert bar_shown(frame)


def cover(frame, region: Region, color=(155, 198, 215)):
    frame[region.y : region.y + region.h, region.x : region.x + region.w] = color
    return frame


def test_a_gem_price_is_refused():
    frame = cover(frame_with("bar_bush"), ICON)
    gem = template("village/gem.png")
    put(frame, gem, Point(547 - gem.shape[1] // 2, 601 - gem.shape[0] // 2))
    assert read_bar(frame).resource is None
    assert problem(frame) == "gem"


def test_a_gem_elsewhere_in_the_bar_is_refused():
    frame = frame_with("bar_bush")
    put(frame, template("village/gem.png"), Point(760, 600))
    assert problem(frame) == "gem"


def test_a_coin_means_gold():
    frame = cover(frame_with("bar_bush"), ICON)
    cv2.circle(frame, (547, 601), 15, (40, 200, 250), -1)
    seen = read_bar(frame)
    assert (seen.resource, seen.price) == ("gold", 250)
    assert problem(frame) == ""
    assert problem(frame, storages={"gold": 249, "elixir": 10**6}) == "no_storage"


def test_an_icon_that_is_neither_or_both_is_refused():
    assert problem(cover(frame_with("bar_bush"), ICON)) == "no_resource"
    both = frame_with("bar_bush")
    cv2.circle(both, (538, 592), 8, (40, 200, 250), -1)
    assert problem(both) == "no_resource"


def test_a_red_price_is_refused():
    frame = frame_with("bar_bush")
    label = PRICE.crop(frame)
    label[label.min(axis=2) > 190] = (40, 40, 230)
    assert problem(frame) == "price_red"


def test_an_unread_price_is_refused():
    frame = frame_with("bar_bush")
    frame[572:575, 515:580] = 0
    assert read_bar(frame).price is None
    assert problem(frame) == "price_unread"


def test_the_price_must_fit_the_limit_and_the_storage():
    frame = frame_with("bar_bush")
    assert problem(frame, max_price=249) == "over_price"
    assert problem(frame, max_price=250) == ""
    assert problem(frame, storages={"elixir": None}) == "no_storage"
    assert problem(frame, storages={"elixir": 1250}, reserve={"elixir": 1000}) == ""
    assert problem(frame, storages={"elixir": 1249}, reserve={"elixir": 1000}) == "no_storage"


def test_an_unknown_title_is_refused():
    frame = frame_with("bar_bush")
    title = TITLE.crop(frame)
    title[:] = title[:, ::-1].copy()
    assert read_title(frame) == ""
    assert problem(frame) == "unknown_title"


def test_an_unknown_title_counts_before_an_unread_price():
    frame = frame_with("bar_bush")
    title = TITLE.crop(frame)
    title[:] = title[:, ::-1].copy()
    cover(frame, PRICE)
    assert read_bar(frame).price is None
    assert problem(frame) == "unknown_title"


def test_a_longer_title_is_not_its_own_beginning():
    frame = frame_with("bar_bush")
    # "Bush" with more letters right behind it.
    put(frame, data("obstacles/bar_mushroom.png")[12:36, 82:160], Point(640, 524))
    assert read_title(frame) == ""


def test_a_second_beige_button_is_refused():
    frame = frame_with("bar_bush")
    put(frame, frame[552:660, 494:600].copy(), Point(710, 552))
    assert problem(frame) == "not_obstacle"
    # The same without its label.
    cover(frame, Region(720, 615, 90, 28))
    assert problem(frame) == "other_buttons"


def test_a_hammer_is_a_buildings_bar():
    frame = frame_with("bar_bush")
    put(frame, template("upgrade/bar_hammer.png"), Point(760, 590))
    assert problem(frame) == "other_buttons"


def test_a_blue_button_that_is_not_move_is_refused():
    frame = frame_with("bar_bush")
    label = frame[616:642, 625:682]
    label[label.min(axis=2) > 120] = (219, 148, 27)
    assert problem(frame) == "other_buttons"


def test_move_alone_is_no_obstacle_to_remove():
    frame = frame_with("bar_bush")
    put(frame, np.full((108, 108, 3), (60, 150, 120), np.uint8), Point(494, 552))
    seen = read_bar(frame)
    assert (seen.removes, seen.tap) == (0, None)
    assert problem(frame) == "not_obstacle"
    assert remove_problem(seen) != ""
    assert bar_shown(frame)


def test_a_blue_remove_is_never_tapped():
    seen = read_bar(frame_with("bar_bush"))
    over = replace(seen, blue=(Region(500, 555, 97, 95),))
    close = replace(seen, blue=(Region(570, 555, 97, 95),))
    assert "blue" in remove_problem(over) and "blue" in remove_problem(close)
    assert remove_problem(replace(seen, body=False)) != ""
    assert remove_problem(replace(seen, removes=2)) != ""


def test_same_bar():
    seen = read_bar(frame_with("bar_bush"))
    assert same_bar(seen, seen)
    assert not same_bar(seen, replace(seen, price=251))
    assert not same_bar(seen, replace(seen, tap=Point(551, 605)))
    assert not same_bar(seen, replace(seen, tap=None))


@pytest.mark.parametrize("view", ["zo2", "zr", "s5x01"])
def test_the_plain_village_shows_no_bar(view):
    assert not bar_shown(upgrade_rig.home(view=view))


@pytest.mark.parametrize("bar", ["bar_s5x10", "bar_zr", "bar_live12"])
def test_the_bar_of_a_wall_is_shown(bar):
    frame = upgrade_rig.selected(bar=bar)
    assert bar_shown(frame)
    assert problem(frame) == "not_obstacle"


def test_a_bar_with_one_plain_button_is_shown():
    # The Crafting Station's: neither a hammer nor a blue button.
    frame = frame_with("bar_one_button")
    assert bar_shown(frame)
    assert problem(frame) == "not_obstacle"
    assert BAR_AT == Point(440, 512)
