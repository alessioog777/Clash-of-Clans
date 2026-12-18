"""The builder-menu reader on the captured panels: the screen, every row, the guards."""

from dataclasses import replace

import cv2
import frames
import menu_rig as rig
import numpy as np
import pytest

from cocbot import upgrade_menu_names as menu_names
from cocbot import upgrade_menu_vision as menu
from cocbot.state import Screen
from cocbot.upgrade_menu_layout import LIST_TOP, Resource, RowKind
from cocbot.upgrade_menu_vision import (
    RowBox,
    is_builder_menu,
    read_builders_tab,
    read_page,
    read_row,
    segment_rows,
)


@pytest.mark.parametrize("name", rig.POSITIVES)
def test_an_open_menu_is_recognised_by_the_reader_and_the_classifier(name):
    frame = rig.panel(name)
    assert is_builder_menu(frame)
    assert frames.shipped_classifier().classify(frame).screen is Screen.BUILDER_MENU


@pytest.mark.parametrize("name", rig.NEGATIVES)
def test_a_dialog_popup_placement_or_village_is_no_menu(name):
    frame = rig.panel(name)
    assert not is_builder_menu(frame)
    assert read_page(frame) is None
    assert frames.shipped_classifier().classify(frame).screen is not Screen.BUILDER_MENU


@pytest.mark.parametrize(
    "frame",
    [
        frames.village_frame(),
        frames.dialog_frame(),
        frames.popup_frame(),
        frames.loading_frame(),
        frames.army_window_frame(),
    ],
    ids=["village", "dialog", "popup", "loading", "army_window"],
)
def test_the_synthetic_screens_of_the_other_tests_are_no_menu(frame):
    assert frames.shipped_classifier().classify(frame).screen is not Screen.BUILDER_MENU
    assert not is_builder_menu(frame)


def test_a_dimmed_menu_fails_the_lit_check_and_only_because_of_it(monkeypatch):
    # A popup over the menu dims the panel: the correlation of every anchor stays near
    # 1.0, only the pixel difference gives it away.
    dimmed = (rig.panel("menu_e01_p1").astype(np.float32) * 0.5).astype(np.uint8)
    assert not is_builder_menu(dimmed)
    assert frames.shipped_classifier().classify(dimmed).screen is not Screen.BUILDER_MENU
    monkeypatch.setattr(menu, "ANCHOR_MAX_DIFF", 255.0)
    assert is_builder_menu(dimmed)


def test_another_active_tab_is_no_builders_menu(monkeypatch):
    # Measured on the captures: the lit tab's background ~120, the others ~100. Swap the
    # builders tab's background with the apprentice tab's: same anchors, other tab active.
    frame = rig.panel("menu_e01_p1").copy()
    builders, apprentice, _ = menu.TAB_BACKGROUNDS
    lit, dark = builders.crop(frame).copy(), apprentice.crop(frame).copy()
    frame[builders.y : builders.y + builders.h, builders.x : builders.x + builders.w] = dark
    frame[
        apprentice.y : apprentice.y + apprentice.h, apprentice.x : apprentice.x + apprentice.w
    ] = lit
    assert all(menu.menu_anchors(frame).values())
    assert not is_builder_menu(frame)
    monkeypatch.setattr(menu, "ACTIVE_TAB_MIN_RATIO", 0.0)
    assert is_builder_menu(frame)


def test_each_anchor_is_needed(monkeypatch):
    frame = rig.panel("menu_e01_p1").copy()
    frame[660:710, 830:877] = 0  # the builders tab
    assert menu.menu_anchors(frame)["menu/tab_builders.png"] is False
    assert not is_builder_menu(frame)


@pytest.mark.parametrize("name", rig.POSITIVES)
def test_every_row_of_every_captured_page(name):
    page = read_page(rig.panel(name))
    assert page is not None
    assert [rig.as_expected(row) for row in page.rows] == rig.EXPECTED[name]
    assert page.builders == (4, 5)


@pytest.mark.parametrize("name", rig.POSITIVES)
def test_every_page_reads_the_same_twice(name):
    first, second = read_page(rig.panel(name)), read_page(rig.panel(name))
    assert [row.signature() for row in first.rows] == [row.signature() for row in second.rows]
    assert first.rows == second.rows


@pytest.mark.parametrize("name", rig.POSITIVES)
def test_only_the_tapped_row_is_selected(name):
    rows = read_page(rig.panel(name)).rows
    selected = [index for index, row in enumerate(rows) if row.selected]
    assert selected == ([rig.SELECTED[name]] if name in rig.SELECTED else [])


@pytest.mark.parametrize("name", rig.POSITIVES)
def test_every_full_row_shows_the_idle_layout_except_the_free_one(name):
    for row in read_page(rig.panel(name)).rows:
        if row.partial or row.kind is RowKind.HEADER:
            continue
        assert row.has_gem is False
        if row.in_progress:
            # The queen's upgrade in progress: busy, nothing else known.
            assert (row.name_id, row.busy, row.locked) == ("archer_queen", True, None)
            continue
        # FREE shows no time: its layout is not the proven idle one. The town hall of p4
        # (the list still moving) is stretched: its coin and level are not seen.
        moving = name == "menu_e01_p4" and row.kind is RowKind.TOWN_HALL
        unproven = row.resource is Resource.FREE or moving
        expected = None if unproven else False
        assert (row.busy, row.locked) == (expected, expected), row


def test_the_town_hall_row_and_its_level():
    rows = read_page(rig.panel("menu_e01_p5")).rows
    town_hall = rows[-2]
    assert rows[-1].partial  # the empty end of the list below it
    assert (town_hall.kind, town_hall.th_level, town_hall.top) == (RowKind.TOWN_HALL, 13, 544)
    assert town_hall.reason == ""


def test_rows_are_cut_at_both_edges_of_the_list():
    boxes = segment_rows(rig.panel("menu_e01_p3"))
    assert boxes[0].top == LIST_TOP and boxes[0].partial
    assert boxes[-1].partial and not any(box.partial for box in boxes[1:-1])
    assert [box.top for box in boxes[1:-1]] == [91, 156, 222, 287, 353, 418, 483, 549]


def test_a_cut_row_is_never_read():
    frame = rig.panel("menu_e01_p5")
    box = segment_rows(frame)[0]
    assert box.partial
    row = read_row(frame, box)
    assert (row.kind, row.name_id, row.price, row.partial) == (RowKind.UNKNOWN, None, None, True)


def test_the_builders_tab_needs_its_own_scale(monkeypatch):
    frame = rig.panel("menu_e01_p1")
    assert read_builders_tab(frame) == (4, 5)
    # At the scale of the village counter (0.9) the tab is not read at all.
    monkeypatch.setattr(menu, "BUILDERS_TAB_SCALE", 0.9)
    assert read_builders_tab(frame) is None


def _row(frame, index):
    box = segment_rows(frame)[index]
    return box, read_row(frame, box)


def test_a_hero_paid_with_gold_is_unknown_and_only_the_check_says_so(monkeypatch):
    frame = rig.panel("menu_e01_p1").copy()
    box, row = _row(frame, 3)
    assert (row.kind, row.resource) == (RowKind.HERO, Resource.DARK)
    frame[box.top + 30 : box.top + 48, 1172:1190] = (16, 200, 255)  # a gold coin colour
    row = read_row(frame, box)
    assert (row.kind, row.name_id, row.reason) == (
        RowKind.UNKNOWN,
        "barbarian_king",
        "hero paid with coin",
    )
    monkeypatch.setattr(menu, "_check", lambda *args: "")
    assert read_row(frame, box).kind is RowKind.HERO


def test_a_new_label_without_the_blue_body_is_unknown(monkeypatch):
    frame = rig.panel("menu_e01_p1").copy()
    box, row = _row(frame, 4)
    assert row.kind is RowKind.NEW
    frame[box.top + 40 : box.top + 54, 960:1060] = (90, 120, 160)  # the brown of a row
    assert read_row(frame, box).reason == "New label and blue body disagree"
    monkeypatch.setattr(menu, "_check", lambda *args: "")
    assert read_row(frame, box).kind is RowKind.NEW


def test_a_wall_with_a_time_is_unknown():
    frame = rig.panel("menu_e01_p5").copy()
    box, row = _row(frame, 5)
    assert row.kind is RowKind.WALL
    clock = frames.template("menu/clock.png")
    frame[box.top + 11 : box.top + 21, 1175:1185] = clock
    row = read_row(frame, box)
    assert (row.kind, row.reason) == (RowKind.UNKNOWN, "wall with a time")


def test_green_on_the_right_of_a_row_is_a_gem_and_the_row_is_not_idle():
    frame = rig.panel("menu_e01_p5").copy()
    box, row = _row(frame, 1)
    assert (row.has_gem, row.busy) == (False, False)
    frame[box.top + 6 : box.top + 12, 1100:1106] = (60, 220, 40)
    row = read_row(frame, box)
    assert (row.has_gem, row.busy, row.locked) == (True, None, None)


def test_a_row_without_its_clock_is_not_proven_idle():
    frame = rig.panel("menu_e01_p5").copy()
    box, row = _row(frame, 1)
    frame[box.top : box.top + 28, 1166:1196] = (90, 120, 160)
    row = read_row(frame, box)
    assert (row.kind, row.busy) == (RowKind.BUILDING, None)


def test_an_unknown_name_stays_unknown_and_is_never_guessed(monkeypatch):
    frame = rig.panel("menu_e01_p3")
    box, row = _row(frame, 1)
    assert row.name_id == "cannon"
    names = dict(menu_names.NAMES)
    del names["cannon"]
    monkeypatch.setattr(menu_names, "NAMES", names)
    row = read_row(frame, box)
    assert (row.kind, row.name_id) == (RowKind.UNKNOWN, None)
    assert row.price == 500000  # the rest of the row is still read
    # Without the score and margin rules the closest other name ("Wall", 0.54) is
    # still refused: its mask does not end where the letters do.
    monkeypatch.setattr(menu_names, "MIN_SCORE", 0.0)
    monkeypatch.setattr(menu_names, "MIN_MARGIN", 0.0)
    row = read_row(frame, box)
    assert (row.name_id, row.reason) == (None, "wall does not end there")


def test_a_header_box_is_reported_not_read():
    frame = rig.panel("menu_e01_p1")
    boxes = segment_rows(frame)
    assert [box.header for box in boxes].count(True) == 2
    assert read_row(frame, boxes[2]).kind is RowKind.HEADER


def test_a_frame_of_another_size_is_refused():
    with pytest.raises(Exception, match="1200x750"):
        is_builder_menu(np.zeros((720, 1280, 3), np.uint8))


def test_a_signature_tells_rows_apart_by_their_badge():
    rows = read_page(rig.panel("menu_e01_p2")).rows
    cannon_15, cannon_14 = rows[4], rows[5]
    assert cannon_15.name_id == cannon_14.name_id == "cannon"
    assert cannon_15.signature() != cannon_14.signature()
    assert replace(cannon_14, top=0).signature() == cannon_14.signature()


def test_a_selected_box_starts_below_its_white_border():
    boxes = segment_rows(rig.panel("menu_e07_wall_sel"))
    selected = [box for box in boxes if box.selected]
    assert selected == [RowBox(427, 485, selected=True)]


def test_the_menu_reads_the_same_from_a_png_round_trip(tmp_path):
    path = tmp_path / "page.png"
    cv2.imwrite(str(path), rig.panel("menu_e01_p3"))
    frame = cv2.imread(str(path))
    assert [rig.as_expected(row) for row in read_page(frame).rows] == rig.EXPECTED["menu_e01_p3"]
