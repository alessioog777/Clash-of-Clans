"""The union of builder-menu pages and the proof that the list was read to its end."""

from dataclasses import replace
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
    NOT_AT_TOP,
    at_top,
    full_rows,
    union_pages,
)
from cocbot.upgrade_menu_vision import OTHER, SUGGESTED, read_page

FIRST_PASS = rig.FIRST_PASS
WHOLE_LIST = [
    ("hero", "archer_queen", 1, None, None, "unknown"),
    ("hero", "barbarian_king", 1, 41, 29000, "dark"),
    ("new", "squad_barracks", 1, None, 850000, "elixir"),
    ("new", "crafting_station", 1, None, None, "free"),
    ("hero", "minion_prince", 1, 37, 21000, "dark"),
    ("hero", "grand_warden", 1, 34, 3700000, "elixir"),
    ("building", "archer_tower", 7, 15, 650000, "coin"),
    ("building", "cannon", 6, 15, 600000, "coin"),
    ("building", "cannon", 1, 14, 500000, "coin"),
    ("building", "seeking_air_mine", 6, 3, 600000, "coin"),
    ("building", "skeleton_trap", 3, 4, 500000, "coin"),
    ("building", "spring_trap", 8, 6, 500000, "coin"),
    ("building", "giant_bomb", 6, 4, 375000, "coin"),
    ("building", "air_bomb", 6, 5, 275000, "coin"),
    ("building", "bomb", 6, 8, 250000, "coin"),
    ("wall", "wall", 6, 13, 750000, "coin"),
    ("wall", "wall", 1, 12, 500000, "coin"),
    ("wall", "wall", 273, 11, 250000, "coin"),
    ("wall", "wall", 2, 10, 100000, "coin"),
    ("town_hall", "town_hall", 1, None, 4500000, "coin"),
]


@cache
def page(name: str):
    return read_page(rig.panel(name)).rows


def pages(*names: str):
    return [page(name) for name in names]


def signatures(listing):
    return [
        (kind.value, name_id, count, badge, price, resource.value)
        for kind, name_id, count, badge, price, resource, _ in (
            row.signature() for row in listing.rows
        )
    ]


def test_the_first_pass_gives_the_whole_list_ending_with_the_town_hall():
    listing = union_pages(pages(*FIRST_PASS))
    assert (listing.complete, listing.reason, listing.moved) == (True, COMPLETE, True)
    assert signatures(listing) == WHOLE_LIST
    assert listing.rows[-1].kind is RowKind.TOWN_HALL


def test_the_second_pass_ends_without_a_page_that_did_not_move():
    # e11 repeats e02 before the list ever moved; nothing repeats p5. The end is not
    # proven until the page after the last swipe is seen again.
    names = ("menu_e02_top", "menu_e11_top2", "menu_e01_p2", "menu_e01_p3", "menu_e01_p5")
    listing = union_pages(pages(*names))
    assert (listing.complete, listing.reason) == (False, NO_END_PROOF)
    listing = union_pages(pages(*names, "menu_e01_p6"))
    assert (listing.complete, listing.reason) == (True, COMPLETE)
    walls = [row.count for row in listing.rows if row.kind is RowKind.WALL]
    assert walls == [6, 1, 273, 2]
    assert len(listing.rows) == 20


def test_the_overscrolled_page_joins_into_the_same_list():
    # p4 lies 7 px above p5 (overscroll). Its town hall, once read without its coin (the
    # icon's glow over the row's border, see test_upgrade_menu_twice), joins p5 now, and
    # the list is the one read without it.
    listing = union_pages(pages(*FIRST_PASS[:3], "menu_e01_p4", *FIRST_PASS[3:]))
    assert (listing.complete, listing.reason) == (True, COMPLETE)
    assert signatures(listing) == WHOLE_LIST


def test_a_skipped_page_is_a_gap():
    listing = union_pages(pages("menu_e01_p1", "menu_e01_p3", "menu_e01_p5", "menu_e01_p6"))
    assert (listing.complete, listing.reason) == (False, GAP)


def test_a_list_that_never_moved_is_not_complete():
    listing = union_pages(pages("menu_e01_p5", "menu_e01_p6"))
    assert (listing.complete, listing.reason, listing.moved) == (False, NEVER_MOVED, False)
    listing = union_pages(pages("menu_e01_p1"))
    assert listing.reason == NEVER_MOVED


def test_a_pass_that_stops_before_the_end_has_no_proof():
    listing = union_pages(pages("menu_e01_p1", "menu_e01_p2", "menu_e01_p3"))
    assert (listing.complete, listing.reason) == (False, NO_END_PROOF)


def test_a_list_that_stops_moving_above_the_town_hall_is_not_complete():
    listing = union_pages(pages("menu_e01_p1", "menu_e01_p2", "menu_e01_p2"))
    assert (listing.complete, listing.reason) == (False, NO_TOWN_HALL)


def test_a_move_after_a_still_page_needs_a_new_still_page():
    listing = union_pages(pages("menu_e01_p1", "menu_e01_p2", "menu_e01_p2", "menu_e01_p3"))
    assert listing.reason == NO_END_PROOF


@pytest.mark.parametrize("given", [[], [[]]])
def test_no_pages_or_an_empty_first_page(given):
    assert union_pages(given).reason == NO_PAGES


def test_cut_rows_and_headers_do_not_count():
    rows = page("menu_e01_p1")
    kept = full_rows(rows)
    assert len(rows) - len(kept) == 4  # two headers, two cut rows
    assert not any(row.partial or row.kind is RowKind.HEADER for row in kept)


@pytest.mark.parametrize("name", rig.POSITIVES)
def test_only_the_top_pages_are_at_the_top(name):
    # The top: the strip, the busy queen, then "Suggested upgrades" (e01 p1, e02, e04, e11).
    assert at_top(page(name)) == (rig.EXPECTED[name] is rig.TOP)


def test_the_headers_tell_their_section():
    headers = [row.name_id for row in page("menu_e01_p1") if row.kind is RowKind.HEADER]
    assert headers == [SUGGESTED, OTHER]
    assert [row.name_id for row in page("menu_e01_p2") if row.kind is RowKind.HEADER] == [OTHER]


def test_a_pass_that_begins_below_the_top_is_not_complete():
    # A menu that opened scrolled down: the in-progress rows (a busy hero) are not read.
    listing = union_pages(pages(*FIRST_PASS[1:]))
    assert (listing.complete, listing.reason) == (False, NOT_AT_TOP)
    assert union_pages(pages("menu_e11_top2", *FIRST_PASS[1:])).reason == COMPLETE


@pytest.mark.parametrize(
    "change",
    [
        {"top": 56},  # the strip not at the list's top
        {"bottom": 70},  # higher than the strip: a cut row above the queen
    ],
)
def test_the_top_strip_must_be_the_panel_strip(change):
    rows = list(page("menu_e01_p1"))
    rows[0] = replace(rows[0], **change)
    assert not at_top(rows)


def test_a_row_not_in_progress_or_a_cut_row_above_the_header_is_no_top():
    rows = list(page("menu_e01_p1"))
    assert not at_top([rows[0], replace(rows[1], in_progress=False), *rows[2:]])
    assert not at_top([rows[0], replace(rows[1], partial=True), *rows[2:]])
    assert not at_top([rows[0], rows[1], replace(rows[2], name_id=OTHER), *rows[3:]])
    assert not at_top([rows[0], rows[1]])
