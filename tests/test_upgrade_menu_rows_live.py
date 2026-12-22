"""The rows the reader left unknown on live 22.12. (run 75..77), read now.

``menu_newrow_0`` / ``_1`` are the panel strips (x 808..1199) of
``captures/en/more/20261222-080731-591_newrow.png`` and ``...080807-909_at2.png``,
``menu_rows_sq0`` the one of ``...082829-496_sq0.png`` (the same list, the king's row in
progress second from the bottom of the stack). Checked by eye: no player name in any.

Before: the queen's plain row "Archer Queen" (badge 50, 42 500 dark elixir, 3d) had no
idle mask ("no name fits", 0.70); the "Crafting Station" with the subtitle line "Hero
Hunter Hitpoints" (40 000 dark elixir, 8h) scored 0.83 on the mask cut from the blue
"New" row; the rows in progress ("Archer Tower 19m 32s", "Barbarian King 13h 7m") had no
busy mask. All were UNKNOWN; the rows in progress were busy all the same (in_progress,
busy True), so busy is no kind of its own: those rows stay untouchable ("not proven
idle", or "gem" first where the green bar reaches GEM_AREA). Now the queen's idle mask,
the busy masks of the archer tower and the king, and a second cut of the Crafting
Station (``name_crafting_station@2``) read them.

``menu_rows_m1`` / ``_gw2`` are the strips of ``...094547-551_m1.png`` and
``...094632-680_gw2.png`` of the same day (no player name in them): the Squad Barracks and
the Grand Warden in progress (no busy masks before), the warden's just started row 243..277
cut at 264 before, and a module of the Crafting Station for elixir.
"""

from dataclasses import replace

import menu_rig as rig
import pytest
from test_upgrade_priority import CAPS, DEFAULTS, FULL, table

from cocbot.geometry import Frame
from cocbot.upgrade_dialog_title import title_known
from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_menu_layout import RowKind
from cocbot.upgrade_menu_listing import at_top, union_pages
from cocbot.upgrade_menu_run import make_chooser
from cocbot.upgrade_menu_snapshot import MenuSnapshot, event_discount, plan_row
from cocbot.upgrade_menu_swipe import SWIPES, swipe_problem, untouchable
from cocbot.upgrade_menu_vision import MenuRow, read_page
from cocbot.upgrade_priority import PriorityChooser

BUSY_TOWER = ("building", "archer_tower", None, None, None, "unknown", True)
BUSY_KING = ("hero", "barbarian_king", None, None, None, "unknown", True)
QUEEN = ("hero", "archer_queen", 1, 50, 42500, "dark", False)
SQUAD = ("new", "squad_barracks", 1, None, 850000, "elixir", False)
CRAFTING = ("building", "crafting_station", 1, 2, 40000, "dark", False)
PRINCE = ("hero", "minion_prince", 1, 37, 21000, "dark", False)
BUSY_SQUAD = ("building", "squad_barracks", None, None, None, "unknown", True)
BUSY_WARDEN = ("hero", "grand_warden", None, None, None, "unknown", True)
HEADER, CUT = "header", "cut"
# (kind, name, count, badge, price, resource, in progress) per box, top to bottom.
EXPECTED = {
    "menu_newrow_0": [
        CUT,
        BUSY_TOWER,
        BUSY_TOWER,
        BUSY_TOWER,
        BUSY_KING,
        HEADER,
        QUEEN,
        SQUAD,
        ("building", "archer_tower", 4, None, 800000, "coin", False),
        HEADER,
        PRINCE,
        CRAFTING,
        CUT,
    ],
    "menu_newrow_1": [
        CUT,
        BUSY_TOWER,
        BUSY_TOWER,
        BUSY_TOWER,
        BUSY_KING,
        BUSY_TOWER,
        HEADER,
        QUEEN,
        SQUAD,
        ("building", "archer_tower", 3, 16, 800000, "coin", False),
        HEADER,
        PRINCE,
        CUT,
    ],
    "menu_rows_sq0": [
        CUT,
        BUSY_TOWER,
        BUSY_TOWER,
        BUSY_KING,
        BUSY_TOWER,
        HEADER,
        QUEEN,
        SQUAD,
        ("building", "archer_tower", 4, None, 800000, "coin", False),
        HEADER,
        PRINCE,
        CRAFTING,
        CUT,
    ],
    "menu_rows_m1": [
        CUT,
        BUSY_TOWER,
        BUSY_KING,
        BUSY_TOWER,
        BUSY_SQUAD,
        HEADER,
        QUEEN,
        ("hero", "grand_warden", 1, 34, 3700000, "elixir", False),
        ("building", "archer_tower", 5, None, 800000, "coin", False),
        HEADER,
        PRINCE,
        CRAFTING,
        CUT,
    ],
    "menu_rows_gw2": [
        CUT,
        BUSY_TOWER,
        BUSY_KING,
        BUSY_TOWER,
        BUSY_SQUAD,
        BUSY_WARDEN,
        HEADER,
        QUEEN,
        ("building", "crafting_station", 1, 2, 4000000, "elixir", False),
        ("building", "archer_tower", 5, 16, 800000, "coin", False),
        HEADER,
        PRINCE,
        CUT,
    ],
}
QUEEN_TOP = {
    "menu_newrow_0": 268,
    "menu_newrow_1": 313,
    "menu_rows_sq0": 268,
    "menu_rows_m1": 268,
    "menu_rows_gw2": 313,
}


def rows_of(frame: Frame) -> list[MenuRow]:
    page = read_page(frame)
    assert page is not None
    return list(page.rows)


def shown(row: MenuRow) -> object:
    if row.kind is RowKind.HEADER:
        return HEADER
    if row.partial:
        return CUT
    count = None if row.in_progress else row.count
    return (
        row.kind.value,
        row.name_id,
        count,
        row.badge,
        row.price,
        row.resource.value,
        row.in_progress,
    )


def queen_of(frame: Frame) -> MenuRow:
    return next(row for row in rows_of(frame) if row.name_id == "archer_queen")


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_every_row_of_the_live_list_is_read(name):
    rows = rows_of(rig.panel(name))
    assert [shown(row) for row in rows] == EXPECTED[name]
    assert not [row for row in rows if row.kind is RowKind.UNKNOWN and not row.partial]


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_the_queen_and_the_crafting_station_are_plain_the_rest_is_not(name):
    rows = rows_of(rig.panel(name))
    whys = {(row.name_id, row.in_progress): untouchable(row) for row in rows if row.name_id}
    assert whys[("archer_queen", False)] == ""
    assert whys[("minion_prince", False)] == ""
    assert whys.get(("crafting_station", False), "") == ""
    assert whys.get(("squad_barracks", False), "new") == "new"
    # A row in progress is busy whatever its name: never plain, never priced (its green
    # bar reaching GEM_AREA makes most of them gem rows first).
    for row in rows:
        if row.in_progress:
            assert row.busy is True and row.price is None
            assert untouchable(row) in ("gem", "not proven idle")
    queen = queen_of(rig.panel(name))
    assert (queen.busy, queen.locked, queen.has_gem, queen.sale) == (False, False, False, True)
    assert queen.top == QUEEN_TOP[name]


def test_the_crafting_station_with_a_subtitle_is_read_by_its_second_cut():
    row = next(row for row in rows_of(rig.panel("menu_newrow_0")) if row.top == 556)
    assert (row.name_id, row.name_score) == ("crafting_station", 1.0)
    assert (row.busy, row.sale) == (False, False)


def test_a_fixed_path_keeps_off_the_new_row_again():
    # Live: every fixed path crossed the unknown Crafting Station or the "New" row.
    rows = rows_of(rig.panel("menu_newrow_0"))
    assert any(swipe_problem(*path, rows) == "" for path in SWIPES[True])
    assert any(swipe_problem(*path, rows) == "" for path in SWIPES[False])


# -- the safety of the queen's row ------------------------------------------------------


def painted(name: str, x0: int, x1: int, dy0: int, dy1: int, bgr: tuple[int, int, int]) -> Frame:
    frame = rig.panel(name)
    top = QUEEN_TOP[name]
    frame[top + dy0 : top + dy1, x0:x1] = bgr
    return frame


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_green_on_the_queens_row_makes_it_a_gem_row(name):
    queen = queen_of(painted(name, 1060, 1066, 8, 14, (0, 200, 0)))
    assert queen.has_gem and queen.busy is None
    assert untouchable(queen) == "gem"


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_a_queen_paid_with_elixir_is_unknown(name):
    rows = rows_of(painted(name, 1174, 1190, 32, 46, (200, 40, 200)))
    row = next(row for row in rows if row.top == QUEEN_TOP[name])
    assert (row.kind, row.reason) == (RowKind.UNKNOWN, "hero paid with elixir")


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_a_queen_without_a_price_is_not_idle(name):
    queen = queen_of(painted(name, 1040, 1168, 27, 50, (40, 70, 110)))
    assert queen.price is None and queen.busy is None
    assert untouchable(queen) == "not proven idle"


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_a_queen_without_her_name_is_unknown(name):
    rows = rows_of(painted(name, 866, 1100, 3, 30, (40, 70, 110)))
    row = next(row for row in rows if row.top == QUEEN_TOP[name])
    assert row.kind is RowKind.UNKNOWN and untouchable(row) == "unknown"


# -- what the chooser does with the queen ------------------------------------------------


def decide(rows: list[MenuRow], *, dialog_known=lambda item: True, **changes):
    """The chooser on ``rows`` as one complete list, full storages, one free builder."""
    snap = MenuSnapshot(
        tuple(plan_row(row) for row in rows),
        True,
        FULL,
        CAPS,
        1,
        5,
        12,
        event_discount(tuple(rows)),
    )
    cfg = replace(DEFAULTS, **changes)
    decision = PriorityChooser(table(), cfg, game_caps(), dialog_known=dialog_known).choose(snap)
    why = {snap.rows[index].name: reason for index, reason in decision.rejected}
    return decision, why


def listed(*leave_out: str) -> list[MenuRow]:
    return [
        row
        for row in rows_of(rig.panel("menu_newrow_0"))
        if row.kind is not RowKind.HEADER and not row.partial and row.name_id not in leave_out
    ]


def test_the_busy_king_keeps_the_queen_waiting():
    # heroes_max_busy 1: the king's upgrade in progress is the one hero away from attacks.
    decision, why = decide(listed())
    assert decision.index is None
    assert why["Archer Queen"] == why["Minion Prince"] == "heroes_busy"
    assert why["Crafting Station"] == "not_in_priority"
    # Before, each of the four unread rows in progress counted as a busy hero.
    assert sum(1 for row in listed() if row.in_progress and row.kind is RowKind.HERO) == 1


def test_with_no_hero_busy_the_queen_is_chosen_at_half_her_price():
    # 42 500 dark elixir is the game data's 85 000 of level 50 at the event's half price.
    decision, _ = decide(listed("barbarian_king", "crafting_station"))
    assert (decision.item, decision.reason) == ("archer_queen", "priority heroes/archer_queen")
    # A second busy hero allowed: the same, with the king still upgrading.
    decision, _ = decide(listed("crafting_station"), heroes_max_busy=2)
    assert decision.item == "archer_queen"


def test_an_untagged_crafting_station_does_not_hide_the_event():
    # Its modules are not on sale: counted, no price of the list would be proven.
    rows = listed("barbarian_king")
    assert [row.sale for row in rows if row.name_id == "crafting_station"] == [False]
    assert event_discount(tuple(rows)) == 0.5
    decision, why = decide(rows)
    assert decision.item == "archer_queen"
    assert why["Crafting Station"] == "not_in_priority"
    # Any other untagged row, also one whose name is not read, still leaves it unknown.
    for name_id, changes in (
        ("minion_prince", {}),
        ("crafting_station", {"kind": RowKind.UNKNOWN, "name_id": None}),
    ):
        odd = [
            replace(row, sale=False, **changes) if row.name_id == name_id else row for row in rows
        ]
        assert event_discount(tuple(odd)) is None
        decision, why = decide(odd)
        assert decision.index is None and why["Archer Queen"] == "discount_unknown"
    # Module rows alone prove no event either way.
    assert event_discount(tuple(row for row in rows if row.name_id == "crafting_station")) is None


def test_a_hero_whose_dialog_title_was_never_cut_is_left_to_the_next_row():
    # Chosen, every call would abort at her dialog and the third stop the menu.
    def without_queen(name_id: str) -> bool:
        return name_id != "archer_queen" and title_known(name_id)

    decision, why = decide(listed("barbarian_king"), dialog_known=without_queen)
    assert decision.item == "minion_prince"
    assert why["Archer Queen"] == "no_dialog_title"
    # The chooser of a run asks the title masks.
    assert make_chooser(DEFAULTS)._dialog_known is title_known


def test_the_queen_is_first_once_no_hero_is_in_progress():
    # Her title was captured on 22.12.; with the king still in progress no hero is taken.
    assert title_known("archer_queen")
    decision, _ = decide(listed("barbarian_king"), dialog_known=title_known)
    assert decision.item == "archer_queen"
    decision, why = decide(listed(), dialog_known=title_known)
    assert decision.item != "archer_queen" and why["Archer Queen"] == "heroes_busy"


def test_the_bots_own_swipe_joins_the_two_live_pages():
    # Runs 79..83 ended "list gap": the old reader lost rows by their place on the page.
    pages = [rows_of(rig.panel(name)) for name in ("menu_swipe300_0", "menu_swipe300_1")]
    listing = union_pages(pages)
    assert listing.moved and listing.reason != "gap"
    names = [row.name_id for row in listing.rows if row.name_id == "archer_queen"]
    assert names == ["archer_queen"]


def test_a_queen_at_any_other_price_is_not_bought():
    rows = [
        replace(row, price=42600) if row.name_id == "archer_queen" else row
        for row in listed("barbarian_king", "minion_prince")
    ]
    decision, _ = decide(rows)
    assert decision.item != "archer_queen"


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_five_rows_in_progress_are_still_the_top_of_the_list(name):
    # The fifth row, just started, was cut before: the list was never proven complete.
    rows = rows_of(rig.panel(name))
    busy = [row for row in rows if row.in_progress]
    if name in ("menu_newrow_1", "menu_rows_gw2"):
        assert [(row.top, row.bottom) for row in busy][-1] == (243, 277)
    assert at_top(rows)
