"""The union of builder-menu pages and the proof that the list was read to its end."""

from functools import cache

import menu_rig as rig
import pytest

from cocbot.upgrade_menu_layout import RowKind
from cocbot.upgrade_menu_listing import (
    COMPLETE,
    GAP,
    NEVER_MOVED,
    NO_END_PROOF,
    NO_PAGES,
    NO_TOWN_HALL,
    full_rows,
    union_pages,
)
from cocbot.upgrade_menu_vision import read_page

FIRST_PASS = ("menu_c1_top", "menu_c4_p1", "menu_c4_p2", "menu_c4_p3", "menu_c4_p4")
WHOLE_LIST = [
    ("hero", "bogenschuetzen_koenigin", 1, 49, 41000, "dark"),
    ("new", "squad_kaserne", 1, None, 850000, "elixir"),
    ("new", "fertigungsstation", 1, None, None, "free"),
    ("hero", "barbarenkoenig", 1, 41, 29000, "dark"),
    ("hero", "lakaienprinz", 1, 37, 21000, "dark"),
    ("hero", "grosser_waechter", 1, 34, 3700000, "elixir"),
    ("building", "bogenschuetzenturm", 7, 15, 650000, "coin"),
    ("building", "kanone", 6, 15, 600000, "coin"),
    ("building", "kanone", 1, 14, 500000, "coin"),
    ("building", "suchende_luftmine", 6, 3, 600000, "coin"),
    ("building", "skelettfalle", 3, 4, 500000, "coin"),
    ("building", "sprungfalle", 8, 6, 500000, "coin"),
    ("building", "riesenbombe", 6, 4, 375000, "coin"),
    ("building", "luftbombe", 6, 5, 275000, "coin"),
    ("building", "bombe", 6, 8, 250000, "coin"),
    ("wall", "mauer", 3, 13, 750000, "coin"),
    ("wall", "mauer", 10, 12, 500000, "coin"),
    ("wall", "mauer", 278, 11, 250000, "coin"),
    ("wall", "mauer", 2, 10, 100000, "coin"),
    ("town_hall", "rathaus", 1, None, 4500000, "coin"),
]


@cache
def page(name: str):
    return read_page(rig.panel(name)).rows


def pages(*names: str):
    return [page(name) for name in names]


def signatures(listing):
    return [
        (kind.value, name_id, count, badge, price, resource.value)
        for kind, name_id, count, badge, price, resource in (
            row.signature() for row in listing.rows
        )
    ]


def test_the_first_pass_gives_the_whole_list_ending_with_the_town_hall():
    listing = union_pages(pages(*FIRST_PASS))
    assert (listing.complete, listing.reason, listing.moved) == (True, COMPLETE, True)
    assert signatures(listing) == WHOLE_LIST
    assert listing.rows[-1].kind is RowKind.TOWN_HALL


def test_the_second_pass_ends_without_a_page_that_did_not_move():
    # s5x_04 repeats s5x_03 before the list ever moved; nothing repeats s5x_07. The end
    # is not proven until the page after the last swipe is seen again.
    names = ("menu_s5x_03", "menu_s5x_04", "menu_s5x_05", "menu_s5x_06", "menu_s5x_07")
    listing = union_pages(pages(*names))
    assert (listing.complete, listing.reason) == (False, NO_END_PROOF)
    listing = union_pages(pages(*names, "menu_s5x_07"))
    assert (listing.complete, listing.reason) == (True, COMPLETE)
    walls = [row.count for row in listing.rows if row.kind is RowKind.WALL]
    assert walls == [2, 1, 294, 2]
    assert len(listing.rows) == 20


def test_a_skipped_page_is_a_gap():
    listing = union_pages(pages("menu_c1_top", "menu_c4_p2", "menu_c4_p3", "menu_c4_p4"))
    assert (listing.complete, listing.reason) == (False, GAP)


def test_a_list_that_never_moved_is_not_complete():
    listing = union_pages(pages("menu_c4_p3", "menu_c4_p4"))
    assert (listing.complete, listing.reason, listing.moved) == (False, NEVER_MOVED, False)
    listing = union_pages(pages("menu_c1_top"))
    assert listing.reason == NEVER_MOVED


def test_a_pass_that_stops_before_the_end_has_no_proof():
    listing = union_pages(pages("menu_c1_top", "menu_c4_p1", "menu_c4_p2"))
    assert (listing.complete, listing.reason) == (False, NO_END_PROOF)


def test_a_list_that_stops_moving_above_the_town_hall_is_not_complete():
    listing = union_pages(pages("menu_c1_top", "menu_c4_p1", "menu_c4_p1"))
    assert (listing.complete, listing.reason) == (False, NO_TOWN_HALL)


def test_a_move_after_a_still_page_needs_a_new_still_page():
    listing = union_pages(pages("menu_c1_top", "menu_c4_p1", "menu_c4_p1", "menu_c4_p2"))
    assert listing.reason == NO_END_PROOF


@pytest.mark.parametrize("given", [[], [[]]])
def test_no_pages_or_an_empty_first_page(given):
    assert union_pages(given).reason == NO_PAGES


def test_cut_rows_and_headers_do_not_count():
    rows = page("menu_c1_top")
    kept = full_rows(rows)
    assert len(rows) - len(kept) == 3  # two headers, one cut row
    assert not any(row.partial or row.kind is RowKind.HEADER for row in kept)
