"""What a menu call counts as a free abort (``MenuResult.free_abort``: the scheduler backs
off instead of stopping) and what a page read twice must agree in.

Only an abort before any confirm, without an ``UpgradeError``, that got back home is
free; a page whose rows differ in busy, locked or the town hall's level is not one page.
"""

from dataclasses import replace

import menu_game as mg
import menu_rig as rig
import pytest
from test_upgrade_menu_flow import flow, king_config, menu_config

from cocbot import upgrade_menu_home, upgrade_menu_tap
from cocbot.errors import UpgradeError
from cocbot.upgrade_layout import CONFIRM_POINT
from cocbot.upgrade_menu_listing import full_rows, same_page
from cocbot.upgrade_menu_vision import MenuPage, read_page
from cocbot.upgrade_result import UpgradeStatus

# -- the flow --------------------------------------------------------------------------


def spec_refused(window_config):
    """The king's dialog refused by its spec: an abort before any confirm."""
    config = king_config(window_config, reserve_dark=0)
    game = mg.MenuGame()
    upgrade = flow(config, game)
    upgrade._cfg = replace(config.upgrade.menu, reserve_dark=mg.DARK)
    return game, upgrade


def test_an_abort_before_any_confirm_at_home_is_free(window_config):
    game, upgrade = spec_refused(window_config)
    result = upgrade.run()
    assert result.status is UpgradeStatus.ABORTED and result.free_abort
    assert (game.state, CONFIRM_POINT in game.taps) == ("home", False)


def test_an_abort_that_did_not_get_home_is_not_free(window_config):
    game, upgrade = spec_refused(window_config)
    upgrade.home.leave = lambda menu, wait_s: "the menu stayed open"
    result = upgrade.run()
    assert result.status is UpgradeStatus.NOT_HOME and not result.free_abort


def test_a_spent_input_budget_is_not_free(window_config, monkeypatch):
    # The UpgradeError of the budget: the call stops the menu as before.
    monkeypatch.setattr(upgrade_menu_tap, "MENU_MAX_INPUTS", 6)
    result = flow(menu_config(window_config), mg.MenuGame()).run()
    assert result.status in (UpgradeStatus.ABORTED, UpgradeStatus.NOT_HOME)
    assert not result.free_abort


def test_an_upgrade_error_after_the_confirm_is_not_free(window_config, monkeypatch):
    def refused(*args, **kwargs):
        raise UpgradeError("a forbidden point after the confirm")

    monkeypatch.setattr(upgrade_menu_home, "verify_payment", refused)
    game = mg.MenuGame()
    result = flow(king_config(window_config), game).run()
    assert result.status is UpgradeStatus.ABORTED and "menu_confirm" in result.taps
    assert game.taps.count(CONFIRM_POINT) == 1 and not result.free_abort


def test_an_abort_after_the_confirm_is_never_free(window_config, monkeypatch):
    # Even an abort without an error: a sent confirm is never tried again for free.
    monkeypatch.setattr(
        upgrade_menu_home, "verify_payment", lambda *a, **k: (UpgradeStatus.ABORTED, "x", None)
    )
    result = flow(king_config(window_config), mg.MenuGame()).run()
    assert result.status is UpgradeStatus.ABORTED and result.spent == 0
    assert "menu_confirm" in result.taps and not result.free_abort


# -- one page read twice ---------------------------------------------------------------


@pytest.fixture(scope="module")
def page() -> MenuPage:
    read = read_page(rig.panel("menu_twice_p5_1"))
    assert read is not None
    return read


def changed(page: MenuPage, index: int, **fields) -> MenuPage:
    rows = list(page.rows)
    rows[index] = replace(rows[index], **fields)
    return MenuPage(tuple(rows), page.builders)


def full_indexes(page: MenuPage) -> list[int]:
    full = {id(row) for row in full_rows(page.rows)}
    return [i for i, row in enumerate(page.rows) if id(row) in full]


@pytest.mark.parametrize(
    "fields",
    [{"busy": True}, {"busy": None}, {"locked": True}, {"locked": None}],
    ids=["busy", "busy_unread", "locked", "locked_unread"],
)
def test_a_changed_busy_or_locked_on_any_full_row_refuses(page, fields):
    assert same_page(page, page)
    for index in full_indexes(page):
        assert not same_page(page, changed(page, index, **fields)), (index, fields)
        assert not same_page(changed(page, index, **fields), page), (index, fields)


def test_a_town_hall_level_read_on_one_look_only_refuses(page):
    town_hall = page.rows[-1]
    assert (town_hall.name_id, town_hall.th_level) == ("town_hall", 13)
    index = len(page.rows) - 1
    assert not same_page(page, changed(page, index, th_level=None))
    assert not same_page(page, changed(page, index, th_level=12))
