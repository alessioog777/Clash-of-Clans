"""Windows of the home village on a 16:9 screen: the Builder's Apprentice, the season pass,
the profile and the hero equipment. Real pictures of 27.12.2026, shown by a fake window; every
tap is checked against the button on the picture."""

import numpy as np
import pytest
from wide_game import SMALL, TAKEN, WideGame, lands, wide_picture

from cocbot import apprentice_vision as helper
from cocbot import equipment_layout as el
from cocbot import equipment_vision as ev
from cocbot import rewards_layout as rl
from cocbot import rewards_vision as rv
from cocbot.apprentice_flow import BANDS
from cocbot.geometry import Point, Size
from cocbot.rewards_pass import _first_claim, _first_more
from cocbot.rewards_tap import RewardsError, check_point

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


# -- the season pass and the achievements ---------------------------------------------------------


@SIZES
def test_the_season_pass(look, size):
    game, frame = look("season_pass", size)
    assert game.layout == "season_pass" and rv.pass_shown(frame)
    claim = _first_claim(frame)
    assert claim is not None and lands(game, claim, 443, 441)
    check_point("pass_claim", claim)
    assert rv.pass_claims(frame) == [claim] and _first_more(frame) is None
    assert lands(game, rl.PASS_X_POINT, 1291, 45)


@SIZES
def test_the_card_at_the_right_edge_of_the_pass(look, size):
    """The row turned by three cards: the green one stands where the frame ends."""
    game, _ = look("season_pass", size)
    unit = game.picture.shape[0] / 750
    row = game.picture[round(355 * unit) : round(520 * unit), round(285 * unit) :]
    row[:] = np.roll(row.copy(), round(771 * unit), axis=1)
    game.show(game.picture)
    frame = game.device.screenshot()
    claim = _first_more(frame)
    assert _first_claim(frame) is None and claim is not None
    check_point("pass_claim_more", claim)
    assert lands(game, claim, 1214, 441)


@SIZES
def test_a_card_of_the_pass_is_claimed_wherever_the_row_stands(look, size):
    """Around the place where the frame ends no card is lost, counted twice or tapped beside."""
    game, _ = look("season_pass", size)
    taken, unit = game.picture.copy(), game.picture.shape[0] / 750
    top, bottom, left = (round(at * unit) for at in (355, 520, 285))
    kinds = []
    for middle in range(1085, 1296, 6):
        turned = np.roll(taken[top:bottom, left:], round((middle - 443) * unit), axis=1)
        game.picture[top:bottom, left:] = turned
        game.show(game.picture)
        frame = game.device.screenshot()
        base, more = _first_claim(frame), _first_more(frame)
        assert (base is None) != (more is None), middle
        assert rv.pass_claims(frame) == [base or more], middle
        kinds.append("pass_claim" if base else "pass_claim_more")
        check_point(kinds[-1], base or more)
        assert lands(game, base or more, middle, 441), middle
    assert kinds == sorted(kinds) and len(set(kinds)) == 2


def test_the_price_of_the_pass_is_never_tapped(look):
    """By hand on the picture: the panel with "3,49 $" ends at 281, the golden row at 345."""
    game, _ = look("season_pass")
    unit = game.picture.shape[0] / 750
    for x in range(0, 1200, 7):
        for y in range(0, 750, 7):
            for kind in ("pass_claim", "pass_claim_more", "chest", "continue", "pass_x"):
                try:
                    check_point(kind, Point(x, y))
                except RewardsError:
                    continue
                at = game.tapped(Point(x, y))
                assert at is None or at.x / unit > 281
                assert at is None or at.y / unit > 345 or "claim" not in kind


@SIZES
def test_the_achievements(look, size):
    game, frame = look("profile", size)
    assert game.layout == "window" and rv.profile_shown(frame)
    assert rv.tab_badge(frame) is not None
    claims = rv.achievement_claims(frame)
    assert len(claims) == 2
    for claim, y in zip(claims, (475, 555), strict=True):
        check_point("achievement", claim)
        assert lands(game, claim, 1036, y)
    assert lands(game, rl.PROFILE_X_POINT, 1125, 85)


# -- the hero equipment ---------------------------------------------------------------------------


@SIZES
def test_the_list_of_the_equipment(look, size):
    game, frame = look("equipment_list", size)
    assert game.layout == "menu" and ev.forge_shown(frame)
    ore = ev.read_ore(frame)
    assert (ore["shiny"], ore["starry"]) == (50000, 153)
    assert ore["glowy"] == 2632 or (size != TAKEN and ore["glowy"] is None)
    # The one equipped item has no template of its name; "Giant Arrow" is not equipped.
    assert ev.read_rows(frame) == []
    arrow = ev.found(frame, "name_giant_arrow", el.LIST, ev.NAME_SCORE, ev.NAME_DIFF)
    assert arrow is not None and lands(game, Point(el.ROW_TAP_X, arrow.y + 7), 1132, 358)
    assert ev.found(frame, "equipped_en", el.LIST) is not None
    assert lands(game, el.ANVIL_TAB_POINT, 1197, 704)
    assert lands(game, el.BUILDERS_TAB_POINT, 1018, 704)


@SIZES
def test_the_window_of_an_equipment(look, size):
    game, frame = look("equipment_dialog", size)
    assert game.layout == "window" and ev.dialog_shown(frame) and ev.title_question(frame)
    assert ev.read_dialog_ore(frame) == {"shiny": 50000, "glowy": 2632, "starry": 153}
    assert ev.confirm_label(frame) and ev.read_price_line(frame) == {"shiny": 840, "glowy": 100}
    assert ev.title_item(frame) is None  # "Vampstache" is none the bot upgrades
    assert lands(game, el.CONFIRM_POINT, 1042, 655) and lands(game, el.DIALOG_X_POINT, 1177, 57)
