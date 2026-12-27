"""Windows of the home village on a 16:9 screen: the Builder's Apprentice. Real pictures of
27.12.2026, shown by a fake window; every tap is checked against the button on the picture."""

import pytest
from wide_game import SMALL, TAKEN, WideGame, lands, wide_picture

from cocbot import apprentice_vision as helper
from cocbot.apprentice_flow import BANDS
from cocbot.geometry import Size

SIZES = pytest.mark.parametrize("size", [TAKEN, Size(1333, 750), SMALL], ids=str)


@pytest.fixture
def look(window_config):
    def look(name: str, size: Size = TAKEN):
        game = WideGame(window_config, wide_picture(name, size))
        return game, game.device.screenshot()

    return look


# -- the Builder's Apprentice ---------------------------------------------------------------------


@SIZES
def test_the_face_of_the_apprentice_beside_the_panel(look, size):
    game, frame = look("apprentice_face", size)
    face = helper.available_face(frame)
    assert game.layout == "menu"
    if size == SMALL and face is None:
        return  # too soft there: he is left alone
    assert face is not None
    band = BANDS["face"]
    assert band.x <= face.x < band.x + band.w and band.y <= face.y < band.y + band.h
    assert lands(game, face, 949, 267)
    # Without his label the face alone is not enough.
    frame[240:285, 660:745] = 0
    assert helper.available_face(frame) is None


@SIZES
def test_the_rows_of_the_apprentice(look, size):
    game, frame = look("apprentice", size)
    assert helper.dialog_shown(frame) and helper.ready(frame) and not helper.working(frame)
    rows = helper.assign_rows(frame)
    days = [(10, 13, 55), (8, 1, 56), (2, 13, 53), (2, 1, 27)]
    want = [(d * 24 + h) * 60 + m for d, h, m in days]
    if size == SMALL:  # "10d" on the green bar is too soft there, but not read wrongly
        assert rows[0].minutes in (None, want.pop(0))
    assert [row.minutes for row in rows][-len(want) :] == want
    for row, y in zip(rows, (309, 380, 451, 522), strict=True):
        assert lands(game, row.button, 1123, y)
    assert helper.soonest(rows) == rows[3]
    # The green "Upgrade 500" with a gem lies where the bot sends nothing.
    gem, wide = helper.GEM_BUTTON, 67
    assert gem.x + wide <= 630 and gem.x + gem.w + wide >= 1040
    assert gem.y <= 606 and gem.y + gem.h >= 698


@SIZES
def test_the_question_of_the_apprentice(look, size):
    game, frame = look("apprentice_ask", size)
    confirm = helper.confirm_button(frame)
    assert confirm is not None and lands(game, confirm, 668, 566)
    assert not helper.dialog_shown(frame) and helper.assign_rows(frame) == []
    game, frame = look("apprentice_busy", size)
    close = helper.found(frame, "dialog_x")
    assert helper.working(frame) and helper.assign_rows(frame) == []
    assert helper.confirm_button(frame) is None
    assert close is not None and lands(game, close, 1177, 57)
