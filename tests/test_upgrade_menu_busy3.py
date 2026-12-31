"""A busy row whose upgrade has just started (live 19.12.): its bar is almost empty, so its
lower half is the dark grey of the unfilled bar, which may read as a border. After the
bot had bought a cannon, the next look read the new cannon's row 110..143 as a cut box
110..129 and the page as "not at the top".

``menu_busy3top_0`` .. ``_5`` are the panel strips (x 808..1199) of the six frames
``captures/en/busy3/*_busy3top_00001..6.png`` of the menu's top page standing still: the
cannon 4h 38m (bar half full), the cannon 9h 57m (just started) and the queen 2d 8h busy.
Frames 0..2 broke the new cannon's row. Checked by eye: no player name in any of them.

The synthetic rows are pieced from real pixel rows of frame 0: the just started cannon's
row (110..143) with the green fill of the half full one (65..98, the same name) up to any
progress, its lit edge after the fill.
"""

import itertools

import menu_rig as rig
import numpy as np
import pytest
from test_upgrade_menu_busy import CANNON

from cocbot import upgrade_menu_names as names
from cocbot import upgrade_menu_vision as vision
from cocbot.upgrade_menu_layout import PANEL, RowKind
from cocbot.upgrade_menu_listing import at_top, same_page
from cocbot.upgrade_menu_vision import SUGGESTED, MenuPage, read_page

FRAMES = [f"menu_busy3top_{index}" for index in range(6)]
CUT, HEADER = rig.CUT, rig.HEADER
TOP_ROWS = [CUT, CANNON, CANNON, rig.QUEEN, HEADER]
BOXES = [(55, 62), (64, 98), (110, 143), (153, 188), (189, 221)]
# The just started cannon's row and the half full one's (both 34 px, bottoms aligned).
NEW_ROW, HALF_ROW = (110, 144), (65, 99)
# The bar: from x 814 to the panel's right part; the half full fill ends at 1014, its lit
# edge 1014..1019; x 1000 is plain green, x 1050 plain unfilled bar.
BAR_LEFT, BAR_RIGHT, FILL_END, EDGE, GREEN_X, DARK_X = 814, 1190, 1014, 6, 1000, 1050


def page_of(frame) -> MenuPage:
    page = read_page(frame)
    assert page is not None
    return page


def with_progress(share: float):
    """Frame 0 with the just started cannon's bar filled to ``share`` (0..1)."""
    frame = rig.panel(FRAMES[0])
    row = frame[NEW_ROW[0] : NEW_ROW[1]].copy()
    half = frame[HALF_ROW[0] : HALF_ROW[1]]
    row[:, BAR_LEFT : BAR_LEFT + 8] = row[:, DARK_X : DARK_X + 1]  # no sliver
    end = BAR_LEFT + round(share * (BAR_RIGHT - BAR_LEFT))
    real = min(end, FILL_END)
    row[:, BAR_LEFT:real] = half[:, BAR_LEFT:real]
    row[:, FILL_END:end] = half[:, GREEN_X : GREEN_X + 1]
    edge = min(EDGE, BAR_RIGHT - end)
    if share > 0 and edge > 0:
        # The edge lies under the name: its letters (far from the plain green) stay.
        cols = half[:, end : end + edge].astype(int)
        letters = np.abs(cols - half[:, GREEN_X : GREEN_X + 1]).max(axis=2) > 40
        lit = half[:, FILL_END : FILL_END + edge]
        row[:, end : end + edge] = np.where(letters[..., None], half[:, end : end + edge], lit)
    frame[NEW_ROW[0] : NEW_ROW[1]] = row
    return frame


def assert_top(page: MenuPage) -> None:
    assert [rig.as_expected(row) for row in page.rows[:5]] == TOP_ROWS
    assert [(row.top, row.bottom) for row in page.rows[:5]] == BOXES
    assert page.rows[4].name_id == SUGGESTED
    assert all(row.busy and row.in_progress for row in page.rows[1:4])
    assert at_top(page.rows)


@pytest.mark.parametrize("name", FRAMES)
def test_every_frame_reads_three_whole_busy_rows_on_top(name):
    assert_top(page_of(rig.panel(name)))


def test_every_two_frames_are_the_same_page():
    pages = [page_of(rig.panel(name)) for name in FRAMES]
    assert all(same_page(a, b) for a, b in itertools.combinations(pages, 2))


@pytest.mark.parametrize("share", [0.0, 0.05, 0.5, 1.0])
def test_a_busy_row_reads_whole_at_any_progress(share):
    assert_top(page_of(with_progress(share)))


@pytest.mark.parametrize("factor", [0.9, 0.95, 1.05])
def test_a_darker_or_lighter_empty_bar_is_no_border(factor):
    # The dark rows of the bar shift with the light: darkened, all of them may read as a
    # border down to the row's lower edge; the row is whole either way.
    frame = with_progress(0.0)
    lower = slice(NEW_ROW[0] + 18, NEW_ROW[1] - 1)
    frame[lower, PANEL.x :] = np.clip(frame[lower, PANEL.x :] * factor, 0, 255).astype(np.uint8)
    assert_top(page_of(frame))


def test_a_bar_dark_down_to_its_border_is_taken_in():
    # Every row of the lower half as dark as the bar's darkest: the span 110..129 meets
    # the dark rows straight down to the black border at 144.
    frame = with_progress(0.0)
    dark = frame[NEW_ROW[0] + 21 : NEW_ROW[0] + 22, PANEL.x :]
    frame[NEW_ROW[0] + 20 : NEW_ROW[1], PANEL.x :] = dark
    assert_top(page_of(frame))


def test_an_unknown_name_on_a_new_busy_row_stays_busy(monkeypatch):
    real = vision.match_name

    def no_name(frame, top, anchor, *, busy=False):
        found = real(frame, top, anchor, busy=busy)
        if top == NEW_ROW[0]:
            return names.NameMatch(None, 0.4, reason="no name fits")
        return found

    monkeypatch.setattr(vision, "match_name", no_name)
    for frame in (rig.panel(FRAMES[0]), with_progress(0.05)):
        row = page_of(frame).rows[2]
        assert (row.kind, row.busy, row.in_progress) == (RowKind.UNKNOWN, True, True)
        assert row.price is None and not row.partial


def test_the_feet_of_the_letters_do_not_cut_the_sixth_row():
    """Live 31.12. (town hall 19, ``menu_busy6_feet``, no player name): y 310..312 of the
    row 289..321 were not dark, the row ended at 308 and the list was never at its top."""
    rows = page_of(rig.panel("menu_busy6_feet")).rows
    busy = [row for row in rows if row.in_progress]
    assert at_top(rows) and [row.name_id for row in busy] == [
        "scattershot", "archer_queen", *["army_camp"] * 4,
    ]  # fmt: skip
    assert (busy[-1].top, busy[-1].bottom) == (289, 321)
