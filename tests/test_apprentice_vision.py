"""The apprentice readers on frames built from the crops of 22.12. (``apprentice_game``)."""

import apprentice_game as ag
import numpy as np
import pytest

from cocbot.apprentice_vision import (
    AREAS,
    ASSIGN_AREA,
    GEM_BUTTON,
    AssignRow,
    assign_rows,
    available_face,
    confirm_button,
    dialog_shown,
    read_timer,
    ready,
    soonest,
    working,
)
from cocbot.errors import VisionError
from cocbot.geometry import Point

GEM_PRICE = Point(765, 650)


def inside(point, region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def test_the_label_available_shows_his_face():
    face = available_face(ag.menu("available"))
    assert face is not None and inside(face, AREAS["face"])


def test_the_label_unlock_is_not_available():
    assert available_face(ag.menu("unlock")) is None
    assert available_face(ag.home()) is None


def test_ready_to_work_against_time_left():
    frame = ag.dialog()
    assert dialog_shown(frame) and ready(frame) and not working(frame)
    busy = ag.dialog(job=True)
    assert dialog_shown(busy) and not ready(busy) and working(busy)


def test_the_assign_rows_and_their_timers():
    rows = assign_rows(ag.dialog())
    assert [(row.button.y, row.minutes) for row in rows] == list(ag.ROWS)
    assert all(row.button.x == 1055 for row in rows)
    assert all(
        inside(row.button, ASSIGN_AREA) and not inside(row.button, GEM_BUTTON) for row in rows
    )
    choice = soonest(rows)
    assert choice is not None and choice.button.y == 523 and choice.minutes == 341


def test_no_assign_row_on_a_job_in_progress_or_under_the_popup():
    assert assign_rows(ag.dialog(job=True)) == []
    assert assign_rows(ag.popup()) == []


def test_a_row_without_a_timer_is_not_read():
    frame = ag.dialog()
    frame[290:335, 830:990] = 60  # the timer of the first row wiped
    rows = assign_rows(frame)
    assert rows[0].minutes is None and rows[1].minutes == 735
    assert read_timer(np.full((750, 1200, 3), 60, np.uint8), 310) is None


def test_soonest_takes_read_timers_only():
    rows = [AssignRow(Point(1055, 310), None), AssignRow(Point(1055, 381), 90)]
    assert soonest(rows) == rows[1]
    assert soonest([AssignRow(Point(1055, 310), None)]) is None
    tie = [AssignRow(Point(1055, 310), 60), AssignRow(Point(1055, 381), 60)]
    assert soonest(tie) == tie[0]


def test_the_confirm_of_the_popup():
    point = confirm_button(ag.popup())
    assert point is not None and inside(point, AREAS["confirm"])
    assert not inside(point, GEM_BUTTON)
    assert not dialog_shown(ag.popup())
    assert confirm_button(ag.dialog()) is None


def test_the_gem_button_is_never_a_target():
    for frame in (ag.dialog(), ag.dialog(job=True), ag.popup()):
        targets = [row.button for row in assign_rows(frame)]
        confirm = confirm_button(frame)
        targets += [] if confirm is None else [confirm]
        assert not any(inside(p, GEM_BUTTON) for p in targets)
    assert inside(GEM_PRICE, GEM_BUTTON)


def test_a_frame_of_another_size_is_refused():
    with pytest.raises(VisionError):
        assign_rows(np.zeros((720, 1280, 3), np.uint8))
