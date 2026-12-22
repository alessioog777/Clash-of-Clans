"""The research dialog on crops of the English captures of 21.12. (no names).

``research/title_r02`` + ``dialog_lower_r02``: "Upgrade Lightning Spell to Level 9?", the
green "Confirm" 3 150 000 (over the struck-through 6 300 000) with the elixir drop, the
grey "Confirm Hammer of Spells", the gold-pass banner. ``title_r03`` +
``dialog_lower_r03``: right after the confirm, "Upgrading Lightning Spell to Level 9",
"Finish Now 753" with a gem where the confirm was. Composed by ``research_game.dialog``.
"""

from dataclasses import replace

import frames
import pytest
import research_game as rg

from cocbot.errors import UpgradeError
from cocbot.glyphs import read_green_number
from cocbot.research_dialog import (
    UPGRADE,
    UPGRADING,
    check_research_dialog,
    dialog_state,
    x_shown,
)
from cocbot.research_tap import check_lab_point
from cocbot.research_vision import read_research_page
from cocbot.state import Screen
from cocbot.upgrade_dialog import icon_at_coin_spot
from cocbot.upgrade_dialog_title import read_title
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_GEM_AREA, DIALOG_X_POINT, PRICE_STRIP
from cocbot.upgrade_vision import GEM_LIMIT, gem_anywhere

STORE = 14_000_000


@pytest.fixture(scope="module")
def lightning():
    rows = read_research_page(rg.panel("lab")).rows
    return next(row for row in rows if row.name_id == "lightning_spell")


def test_the_row_badge_is_the_level_the_title_names(lightning):
    # The Lightning Spell at level 8 shows the badge 9; its dialog asks for Level 9.
    assert (lightning.badge, lightning.price, lightning.sale) == (9, rg.LIGHTNING_PRICE, True)
    assert read_title(rg.dialog("ask")).level == 9


def test_the_asking_dialog_passes_with_the_rows_price_and_the_elixir_drop(lightning):
    frame = rg.dialog("ask")
    assert frames.shipped_classifier().classify(frame).screen is Screen.UPGRADE_DIALOG
    assert icon_at_coin_spot(frame) == "elixir"
    # The large green digits, not the struck-through 6 300 000 below them.
    assert read_green_number(frame, PRICE_STRIP) == rg.LIGHTNING_PRICE
    assert gem_anywhere(frame, DIALOG_GEM_AREA) < GEM_LIMIT
    verdict = check_research_dialog(frame, lightning, "elixir", STORE)
    assert verdict.ok and verdict.price == rg.LIGHTNING_PRICE
    assert dialog_state(frame, "lightning_spell", 9) == UPGRADE
    assert x_shown(frame)


@pytest.mark.parametrize(
    ("change", "resource", "storage", "reason"),
    [
        ({"badge": 8}, "elixir", STORE, "level"),
        ({"badge": 10}, "elixir", STORE, "level"),
        ({"price": 3_100_000}, "elixir", STORE, "price_mismatch"),
        ({}, "dark_elixir", STORE, "confirm_icon"),
        ({}, "gold", STORE, "resource"),
        ({}, "elixir", 3_000_000, "price_over_storage"),
        ({}, "elixir", None, "price_over_storage"),
        # Another unit of the lab (no title mask: never read) and a building's id.
        ({"name_id": "golem"}, "elixir", STORE, "title"),
        ({"name_id": "archer_tower"}, "elixir", STORE, "title"),
        ({"name_id": None}, "elixir", STORE, "title"),
    ],
)
def test_the_asking_dialog_fails_for_another_row_or_resource(
    lightning, change, resource, storage, reason
):
    verdict = check_research_dialog(
        rg.dialog("ask"), replace(lightning, **change), resource, storage
    )
    assert not verdict.ok and verdict.reason == reason


def test_a_price_other_than_the_rows_is_a_mismatch(lightning):
    frame = rg.dialog("ask", mismatch=True)
    assert read_green_number(frame, PRICE_STRIP) == 150_000
    verdict = check_research_dialog(frame, lightning, "elixir", STORE)
    assert (verdict.ok, verdict.reason) == (False, "price_mismatch")


def test_the_upgrading_dialog_with_finish_now_and_a_gem_is_never_a_confirm(lightning):
    frame = rg.dialog("upgrading")
    # Not an upgrade dialog for the classifier; a gem on the green button; no "?".
    assert frames.shipped_classifier().classify(frame).screen is not Screen.UPGRADE_DIALOG
    assert gem_anywhere(frame, DIALOG_GEM_AREA) >= GEM_LIMIT
    assert read_title(frame).reason == "no ? after the level"
    assert icon_at_coin_spot(frame) is None
    for resource in ("elixir", "dark_elixir"):
        assert not check_research_dialog(frame, lightning, resource, STORE).ok
    assert check_research_dialog(frame, lightning, "elixir", STORE).reason == "title"


def test_the_upgrading_title_names_the_unit_and_the_level():
    frame = rg.dialog("upgrading")
    assert dialog_state(frame, "lightning_spell", 9) == UPGRADING
    assert dialog_state(frame, "lightning_spell", 8) == ""
    assert dialog_state(frame, "earthquake_spell", 9) == ""
    assert dialog_state(frame, None, 9) == ""
    assert x_shown(frame)


def test_neither_title_is_read_on_the_lab_tab():
    frame = rg.panel("lab")
    assert dialog_state(frame, "lightning_spell", 9) == ""
    assert not x_shown(frame)


def test_the_research_x_goes_only_to_the_dialogs_x():
    assert check_lab_point("research_x", DIALOG_X_POINT) == DIALOG_X_POINT
    with pytest.raises(UpgradeError):
        check_lab_point("research_x", CONFIRM_POINT)
    with pytest.raises(UpgradeError):
        check_lab_point("lab_entry", DIALOG_X_POINT)
