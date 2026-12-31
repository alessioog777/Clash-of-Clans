"""The short swipe that still ended on "list gap" (live 19.12. run 33): the blue "New" row
"Crafting Station ... FREE" read its price as FREE on the first page and as unknown on the
second, so no run of rows of the two pages had equal signatures. The colour match of
"FREE" scored 0.934 at the row's first place and 0.899 at its second (the threshold 0.9):
the blue body's gradient and the list's fractional scroll. "FREE" is now matched on the
darkest channel (0.92..1.0), and the join takes a field read on one page only as open.

``menu_gap_0`` / ``_1`` are the panel strips (x 808..1199) of the hand-made repeat,
``captures/en/gap/*g_before.png`` and ``*g_after.png`` (950,604 -> 950,496).
``menu_call_new`` stacks the Crafting Station row (from 10 px above its top, 70 px high,
x 808..1199) of the 50 frames of ``captures/en/menucall`` (0.4 s apart, the menu open
with its shimmer, then the swipe) where the row is whole. Checked by eye: no player name
in any of them.
"""

from dataclasses import replace

import frames
import menu_rig as rig
import numpy as np
import pytest
from test_upgrade_menu_busy import CANNON, moved_up

from cocbot.upgrade_menu_layout import Resource, RowKind
from cocbot.upgrade_menu_listing import GAP, NO_END_PROOF, union_pages
from cocbot.upgrade_menu_rows import RowBox
from cocbot.upgrade_menu_vision import MenuRow, read_page, read_row

BEFORE, AFTER = "menu_gap_0", "menu_gap_1"
CUT, HEADER = rig.CUT, rig.HEADER
CRAFTING = ("new", "crafting_station", 1, None, None, "free", False)
MIDDLE = [
    HEADER,
    ("hero", "barbarian_king", 1, 41, 29000, "dark", True),
    ("new", "squad_barracks", 1, None, 850000, "elixir", True),
    CRAFTING,
    HEADER,
    ("hero", "minion_prince", 1, 37, 21000, "dark", True),
    ("hero", "grand_warden", 1, 34, 3700000, "elixir", True),
]
ROWS = {
    BEFORE: [CUT, CANNON, CANNON, CANNON, rig.QUEEN, *MIDDLE, CUT],
    AFTER: [
        CUT,
        rig.QUEEN,
        *MIDDLE,
        ("building", "archer_tower", 7, 15, 650000, "coin", True),
        ("building", "cannon", 1, 16, 650000, "coin", True),
        CUT,
    ],
}
JOINED = [row[:6] for row in ROWS[BEFORE] if row not in (CUT, HEADER)] + [
    row[:6] for row in ROWS[AFTER][-3:-1]
]
# Where each frame of ``menu_call_new`` shows the row (top, bottom): 16 frames before the
# swipe (one of them while it starts), 34 after it.
BAND_ABOVE, BAND_HEIGHT = 10, 70
CALL_BOXES = (
    [(399, 456)] * 2 + [(398, 456)] + [(399, 456)] * 2 + [(398, 456)] + [(399, 456)] * 6
    + [(398, 456)] + [(399, 456)] * 2 + [(391, 448)]
    + [(297, 354)] * 2 + [(297, 355)] + [(297, 354)] * 6 + [(297, 355)] + [(297, 354)] * 2
    + [(297, 355)] + [(297, 354)] * 2 + [(297, 355)] + [(297, 354)] * 2 + [(297, 355)]
    + [(297, 354)] * 2 + [(297, 355)] + [(297, 354)] * 3 + [(297, 355)] + [(297, 354)] * 2
    + [(297, 355)] + [(297, 354)] * 2 + [(297, 355)] + [(297, 354)] * 2
)  # fmt: skip


def rows_of(name, shift=0):
    frame = rig.panel(name)
    return read_page(moved_up(frame, shift) if shift else frame).rows


def signatures(listing):
    return [
        (row.kind.value, row.name_id, row.count, row.badge, row.price, row.resource.value)
        for row in listing.rows
    ]


def unread_free(rows):
    """The page as the colour match read it: the Crafting Station's FREE not read."""
    return tuple(
        replace(row, resource=Resource.UNKNOWN) if row.name_id == "crafting_station" else row
        for row in rows
    )


def test_both_pages_read_the_crafting_station_free():
    for name, expected in ROWS.items():
        assert [rig.as_expected(row) for row in rows_of(name)] == expected


def test_the_two_pages_join_into_one_list_with_every_row_once():
    listing = union_pages([rows_of(BEFORE), rows_of(AFTER)])
    assert (listing.moved, listing.reason) == (True, NO_END_PROOF)
    assert signatures(listing) == JOINED


@pytest.mark.parametrize("which", [0, 1])
def test_free_read_on_one_page_only_still_joins_and_keeps_free(which):
    pages = [rows_of(BEFORE), rows_of(AFTER)]
    pages[which] = unread_free(pages[which])
    listing = union_pages(pages)
    assert (listing.moved, listing.reason) == (True, NO_END_PROOF)
    assert signatures(listing) == JOINED


def test_a_move_beyond_the_overlap_is_still_a_gap():
    far = unread_free(rows_of(AFTER, 400))
    assert [row.name_id for row in far if not row.partial] == ["archer_tower", "cannon"]
    listing = union_pages([rows_of(BEFORE), far])
    assert listing.reason == GAP


def test_a_field_read_differently_on_both_pages_is_still_a_gap():
    after = tuple(
        replace(row, resource=Resource.ELIXIR) if row.name_id == "crafting_station" else row
        for row in rows_of(AFTER)
    )
    assert union_pages([rows_of(BEFORE), after]).reason == GAP


def test_rows_that_moved_by_different_distances_are_still_a_gap():
    after = unread_free(rows_of(AFTER))
    after = tuple(replace(row, top=row.top + 40) if row.top > 400 else row for row in after)
    assert union_pages([rows_of(BEFORE), after]).reason == GAP


def test_open_fields_alone_never_join():
    # Without the busy queen, every shared row has a field read on one page only: no row
    # agrees in every field, so nothing proves the pages share these rows.
    before = tuple(replace(row, badge=None, price=None) for row in rows_of(BEFORE))
    after = tuple(
        replace(row, resource=Resource.UNKNOWN) for row in rows_of(AFTER) if not row.in_progress
    )
    assert union_pages([before, after]).reason == GAP


def cannon(top, badge, price, resource=Resource.COIN, tag=""):
    return MenuRow(
        top,
        top + 57,
        RowKind.BUILDING,
        "cannon",
        count=1,
        badge=badge,
        price=price,
        resource=resource,
        reason=tag,
    )


def test_an_anchor_with_badge_and_price_unread_never_joins():
    # Five cannons 66 px apart (T0..T4); the swipe skipped T2. T1 and T4 read alike with
    # badge and price unread, T3 also with its resource unread: every field read agrees,
    # but nothing read proves a shared row.
    first = [cannon(450, 16, 650_000, tag="T0"), cannon(516, None, None, tag="T1")]
    second = [cannon(450, None, None, Resource.UNKNOWN, "T3"), cannon(516, None, None, tag="T4")]
    assert union_pages([first, second]).reason == GAP


def test_an_anchor_with_its_badge_read_on_both_pages_joins():
    # T1 agrees in every field with its badge read; T2's price is read on one page only.
    first = [cannon(384, 16, 650_000, tag="T0"), cannon(450, 15, None, tag="T1")]
    first.append(cannon(516, 14, None, tag="T2"))
    second = [cannon(384, 15, None, tag="T1"), cannon(450, 14, 550_000, tag="T2")]
    second.append(cannon(516, 13, 500_000, tag="T3"))
    listing = union_pages([first, second])
    assert listing.reason != GAP
    assert [row.reason for row in listing.rows] == ["T0", "T1", "T2", "T3"]
    assert listing.rows[2].price == 550_000


def call_frame(index):
    """Frame ``index`` of ``menu_call_new``: the row at its place in a black frame."""
    top, _ = CALL_BOXES[index]
    band = frames.data("menu/menu_call_new.png")
    frame = np.zeros((750, 1200, 3), np.uint8)
    start = index * BAND_HEIGHT
    frame[top - BAND_ABOVE : top - BAND_ABOVE + BAND_HEIGHT, 808:] = band[
        start : start + BAND_HEIGHT
    ]
    return frame


def test_the_band_holds_one_row_per_frame():
    assert frames.data("menu/menu_call_new.png").shape[0] == len(CALL_BOXES) * BAND_HEIGHT


@pytest.mark.parametrize("index", range(len(CALL_BOXES)))
def test_the_new_row_reads_alike_on_every_frame_of_the_menu_call(index):
    top, bottom = CALL_BOXES[index]
    row = read_row(call_frame(index), RowBox(top, bottom))
    assert rig.as_expected(row) == CRAFTING


# Live 30.12. 22:46 (town hall 19): the list ended on "gap" ten times until 31.12. The name
# "Squad Barracks" was read at some places of the scroll only (0.82..0.87, the limit 0.85),
# the red price of "Spiky Tower x 2" on one of the two pages. Checked by eye: no player name.
SQUAD = ("menu_gap_squad_0", "menu_gap_squad_1")
SQUAD_LIST = [
    "revenge_tower", "barbarian_king", "royal_champion", "spiky_tower", "pet_house",
    "grand_warden", "spell_factory", "squad_barracks", "dark_elixir_drill",
    "dark_elixir_storage", "gold_mine",
]  # fmt: skip


def squad_pages(warden=36, **barracks):
    """Both pages; on the first the Warden's badge is ``warden`` (live unread) and the row
    of the Squad Barracks is changed by ``barracks``."""
    first, second = (rows_of(name) for name in SQUAD)
    changed = {"grand_warden": {"badge": warden}, "squad_barracks": barracks}
    return [tuple(replace(r, **changed.get(r.name_id, {})) for r in first), second]


NAMELESS = {"kind": RowKind.UNKNOWN, "name_id": None, "count": None}


def test_the_live_pages_with_the_squad_barracks_join():
    listing = union_pages([rows_of(name) for name in SQUAD])
    assert [row.name_id for row in listing.rows] == SQUAD_LIST
    assert (listing.moved, listing.reason) == (True, NO_END_PROOF)


def test_a_nameless_row_joins_beside_a_row_with_an_open_price():
    first, second = squad_pages(**NAMELESS)
    prices = [[r.price for r in page if r.name_id == "spiky_tower"] for page in (first, second)]
    assert sorted(prices, key=str) == [[500000], [None]]
    listing = union_pages([first, second])
    assert [row.name_id for row in listing.rows] == SQUAD_LIST


@pytest.mark.parametrize(
    ("warden", "other"),
    [(None, {}), (35, {}), (36, {"price": 3900000}), (36, {"badge": 4}), (36, {"badge": None})],
)
def test_a_nameless_row_needs_three_equal_rows_and_no_field_that_differs(warden, other):
    assert union_pages(squad_pages(warden, **NAMELESS, **other)).reason == GAP
