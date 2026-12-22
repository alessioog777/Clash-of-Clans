"""A "New" row on every fixed swipe path (live 22.12. run 75): four rows in progress on
top, the unknown Archer Queen row, the blue "New" Squad Barracks at 333..390 and the
unknown Crafting Station row at 556..613 crossed all five paths; every page was refused
("the swipe crosses a row that is new at y 333..390"), the listing "never moved" and with
a free builder and full gold nothing was bought for hours. The plain rows 399..547 below
the "New" row (Archer Tower x 4, the header, Minion Prince) now carry a shorter swipe
(``upgrade_menu_swipe.free_path``) that keeps off every row not plain.

``menu_newrow_0`` / ``_1`` are the panel strips (x 808..1199) of
``captures/en/more/20261222-080731-591_newrow.png`` and ``...080807-909_at2.png`` (the
same list after a purchase, the "New" row at 378..435). Checked by eye: no player name
in either.

The reader now reads the queen's row and the Crafting Station with its subtitle line as
plain rows (``test_upgrade_menu_rows_live``); then a fixed path keeps off the "New" row
on ``menu_newrow_0``. To keep the free span tested on the list as it was read live, the
name of that Crafting Station is painted over with its row's brown (``as_read_live``):
the row is unknown again, as it was in run 75.
"""

from dataclasses import dataclass, field

import frames
import menu_frames as mf
import menu_game as mg
import menu_rig as rig
import numpy as np
import pytest
from test_upgrade_menu_busy import moved_up
from test_upgrade_menu_flow import flow, menu_config, swipes
from test_upgrade_menu_tap import sent, tapper

from cocbot.geometry import Frame, Point
from cocbot.upgrade_layout import CONFIRM_POINT
from cocbot.upgrade_menu_layout import PANEL, RowKind
from cocbot.upgrade_menu_listing import NEVER_MOVED, union_pages
from cocbot.upgrade_menu_points import SWIPE_MARGIN, SWIPE_X
from cocbot.upgrade_menu_swipe import (
    SWIPE_SPAN_MIN,
    SWIPES,
    free_path,
    span_problem,
    swipe_problem,
    untouchable,
)
from cocbot.upgrade_menu_vision import MenuRow, read_page

FRAMES = ("menu_newrow_0", "menu_newrow_1")
# The Crafting Station with a subtitle line on menu_newrow_0 (its whole row; on _1 it is
# cut by the list's lower edge).
CRAFTING_ROW = {"menu_newrow_0": (556, 613)}
NEW_AT = {"menu_newrow_0": (333, 390), "menu_newrow_1": (378, 435)}
# The free span of each page: Archer Tower top .. Minion Prince bottom.
SPAN = {"menu_newrow_0": (399, 547), "menu_newrow_1": (443, 592)}


def as_read_live(name: str, frame: Frame) -> Frame:
    """``frame`` with the name of the Crafting Station row painted over (see above)."""
    if name in CRAFTING_ROW:
        top = CRAFTING_ROW[name][0]
        line = frame[top + 3 : top + 30]
        line[:, 866:1100] = np.median(line[:, 1040:1100].reshape(-1, 3), axis=0)
    return frame


def panel(name: str) -> Frame:
    return as_read_live(name, rig.panel(name))


def menu_frame(name: str) -> Frame:
    return as_read_live(name, mf.menu_frame(name))


def rows_of(frame: Frame) -> list[MenuRow]:
    page = read_page(frame)
    assert page is not None
    return list(page.rows)


def crosses(start: Point, end: Point, row: MenuRow) -> bool:
    low, high = sorted((start.y, end.y))
    return row.top - SWIPE_MARGIN <= high and low <= row.bottom + SWIPE_MARGIN


@pytest.mark.parametrize("name", FRAMES)
def test_every_fixed_path_is_refused_and_the_free_span_keeps_off_the_new_row(name):
    rows = rows_of(panel(name))
    new = [row for row in rows if row.kind is RowKind.NEW]
    assert [(row.name_id, row.top, row.bottom) for row in new] == [
        ("squad_barracks", *NEW_AT[name])
    ]
    for forward in (True, False):
        assert all(swipe_problem(*path, rows) for path in SWIPES[forward])
    low, high = SPAN[name]
    assert free_path(rows, forward=True) == (Point(SWIPE_X, high), Point(SWIPE_X, low))
    assert free_path(rows, forward=False) == (Point(SWIPE_X, low), Point(SWIPE_X, high))
    path = free_path(rows, forward=True)
    assert swipe_problem(*path, rows) == span_problem(*path, rows) == ""
    # Start, end and the whole path keep the margin off every row not plain; what the
    # path touches is plain (the Archer Tower, the header, the Minion Prince).
    assert not any(crosses(*path, row) for row in rows if untouchable(row))
    touched = [row for row in rows if crosses(*path, row)]
    assert {row.name_id for row in touched} >= {"archer_tower", "minion_prince"}
    assert all(untouchable(row) == "" for row in touched)


@pytest.mark.parametrize("name", FRAMES)
def test_the_page_is_swiped_on_the_free_span_both_ways(name):
    t, device = tapper([menu_frame(name)])
    assert t.page(forward=True).sent and t.page(forward=False).sent
    low, high = SPAN[name]
    assert sent(device) == [
        ("swipe", Point(SWIPE_X, high), Point(SWIPE_X, low), 300),
        ("swipe", Point(SWIPE_X, low), Point(SWIPE_X, high), 300),
    ]


@pytest.mark.parametrize("name", FRAMES)
def test_the_listing_moves_past_the_new_row(name):
    # Moved up by the free span's length (black below) the pages share their rows from the
    # queen down: the union moved, the "New" row and the rows after it are listed once.
    frame = panel(name)
    path = free_path(rows_of(frame), forward=True)
    moved = moved_up(frame, path[0].y - path[1].y)
    listing = union_pages([rows_of(frame), rows_of(moved)])
    assert listing.moved and listing.reason != NEVER_MOVED
    names = [row.name_id for row in listing.rows]
    assert names.count("squad_barracks") == names.count("minion_prince") == 1
    assert names.index("squad_barracks") < names.index("minion_prince")
    # On the moved page the "New" row lies above the next free span, which pages on.
    after = rows_of(moved)
    new = next(row for row in after if row.kind is RowKind.NEW)
    nxt = free_path(after, forward=True)
    assert nxt is not None and new.bottom + SWIPE_MARGIN < nxt[1].y
    assert not any(crosses(*nxt, row) for row in after if untouchable(row))


def test_no_free_span_long_enough_keeps_the_refusal():
    # The Minion Prince blanked out: the plain rows below the "New" row span only the
    # Archer Tower and the header (399..488, under SWIPE_SPAN_MIN): nothing is sent.
    frame = menu_frame(FRAMES[0])
    frame[489:549, PANEL.x :] = 0
    rows = rows_of(frame)
    assert free_path(rows, forward=True) is None and free_path(rows, forward=False) is None
    plain = [row for row in rows if row.top >= 399 and untouchable(row) == ""]
    assert plain[-1].bottom - plain[0].top < SWIPE_SPAN_MIN
    t, device = tapper([frame])
    outcome = t.page(forward=True)
    assert not outcome.sent and outcome.why == "the swipe crosses a row that is new at y 333..390"
    assert sent(device) == []


def test_a_free_span_is_checked_again_on_frame_b():
    # Frame B shows the free span gone (the Minion Prince blanked): withheld, nothing sent.
    second = menu_frame(FRAMES[0])
    second[489:549, PANEL.x :] = 0
    t, device = tapper([menu_frame(FRAMES[0]), second])
    outcome = t.page(forward=True)
    assert not outcome.sent and outcome.withheld
    assert sent(device) == []


@dataclass
class ScrollGame(mg.MenuGame):
    """The menu game over frames instead of crops: any swipe in the menu moves one."""

    shown: list[Frame] = field(default_factory=list)
    # Per swipe in the menu: swipe_problem on the page it was sent over.
    problems: list[str] = field(default_factory=list)

    def frame(self) -> Frame:
        if self.state != "menu" or self.once:
            return super().frame()
        frame = self.shown[self.page].copy()
        frames.put(frame, frames.data("menu/hud_c1.png"), mf.HUD_AT)
        return self.stamp(frame)

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.actions.append(("swipe", start, end, duration_ms))
        if self.state != "menu":
            self.strays.append(("swipe", start))
            return
        self.problems.append(swipe_problem(start, end, rows_of(self.shown[self.page])))
        if start.y > end.y:
            self.page = min(self.page + 1, len(self.shown) - 1)
        else:
            self.page = max(self.page - 1, 0)


def test_the_flow_reads_past_the_new_row(window_config, caplog):
    first = panel(FRAMES[0])
    low, high = SPAN[FRAMES[0]]
    game = ScrollGame(shown=[first, moved_up(first, high - low)])
    with caplog.at_level("INFO", logger="cocbot.upgrade"):
        flow(menu_config(window_config), game, decide_only=True).run()
    assert swipes(game)[0] == (Point(SWIPE_X, high), Point(SWIPE_X, low))
    assert "menu_page_refused" not in caplog.text
    assert 'end="never moved"' not in caplog.text and "pages=1 " not in caplog.text
    assert CONFIRM_POINT not in game.taps and game.strays == []
    assert game.problems and set(game.problems) == {""}
