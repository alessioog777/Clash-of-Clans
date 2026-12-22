"""R8 of ``ResearchCall`` (``research_confirm``) on the offline game of ``research_game``
with the research dialog of the captures r02 / r03: the one confirm and its proof, a
price that is not the row's, the gem button where the confirm was, a dialog that stays
after the confirm, the dry run. The green button is tapped at most once in every call;
"Finish Now" (gems) never."""

import logging
from dataclasses import replace

import menu_game as mg
import pytest
import research_game as rg
from test_research_flow import CFG, LIGHTNING_ENTRY, MENU_X, call, labels

from cocbot.errors import UpgradeError
from cocbot.research_layout import BUILDERS_TAB_POINT, LAB_TAB_POINT
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_X_POINT
from cocbot.upgrade_menu_points import OPEN_POINT
from cocbot.upgrade_result import UpgradeStatus

LIVE = replace(CFG, dry_run=False)
UP_TO_THE_DIALOG = [OPEN_POINT, LAB_TAB_POINT, LIGHTNING_ENTRY]
# The dialog's X, then home through the builders tab and the menu's X.
HOME = [DIALOG_X_POINT, BUILDERS_TAB_POINT, MENU_X]


def confirms(game):
    return game.taps.count(CONFIRM_POINT)


def test_the_research_is_confirmed_once_proven_paid_and_closed(window_config, caplog):
    game = rg.ResearchGame(after_entry="dialog")
    research = call(window_config, game, cfg=LIVE)
    with caplog.at_level(logging.INFO, logger="cocbot.research"):
        result = research.run()
    assert result.status is UpgradeStatus.DONE, result.reason
    assert game.taps == [*UP_TO_THE_DIALOG, CONFIRM_POINT, *HOME]
    assert result.taps == (
        "menu_open", "lab_tab", "lab_page", "lab_entry", "menu_confirm", "research_x",
        "builders_tab", "menu_x",
    )  # fmt: skip
    assert result.confirmed and result.paid and result.next_screen == "research_dialog"
    assert (result.item, result.pay, result.price) == ("lightning_spell", "elixir", 3_150_000)
    # Paid with elixir; the "Finish Now" shown after the confirm was never tapped.
    assert game.elixir == mg.ELIXIR - rg.LIGHTNING_PRICE and game.gems == 0
    assert game.state == "home" and game.strays == []
    paid = [r.getMessage() for r in caplog.records if "research_paid" in r.getMessage()]
    assert len(paid) == 1
    assert all(f in paid[0] for f in ("unit=lightning_spell", "price=3150000", "resource=elixir"))
    assert "started=True" in paid[0] and "counter=True" in paid[0]
    # The confirm is latched: a second one raises, nothing is sent.
    with pytest.raises(UpgradeError, match="never twice"):
        research.menu.confirm(lambda frame: "")
    assert confirms(game) == 1


def test_a_price_other_than_the_rows_is_never_confirmed(window_config):
    game = rg.ResearchGame(after_entry="dialog", mismatch=True)
    result = call(window_config, game, cfg=LIVE).run()
    assert result.status is UpgradeStatus.ABORTED and not result.free_abort
    assert result.reason == "dialog check price_mismatch"
    assert game.taps == [*UP_TO_THE_DIALOG, *HOME] and confirms(game) == 0
    assert "research_dialog_price_mismatch" in labels(game, "capture")
    assert not result.confirmed and game.elixir == mg.ELIXIR and game.state == "home"


def test_finish_now_with_a_gem_where_the_confirm_is_is_never_tapped(window_config):
    # The row opens a dialog that is already "Upgrading ...": its green button spends gems.
    game = rg.ResearchGame(after_entry="upgrading")
    result = call(window_config, game, cfg=LIVE).run()
    assert result.status is UpgradeStatus.ABORTED and result.reason == "dialog check title"
    assert confirms(game) == 0 and game.gems == 0
    assert game.taps == [*UP_TO_THE_DIALOG, *HOME] and game.strays == []
    assert "research_dialog_title" in labels(game, "capture")


def test_a_dialog_that_stays_after_the_confirm_is_not_confirmed_again(window_config):
    game = rg.ResearchGame(after_entry="dialog", on_confirm="stay")
    result = call(window_config, game, cfg=LIVE).run()
    assert result.status is UpgradeStatus.ABORTED and result.confirmed and not result.paid
    assert result.reason.startswith("the dialog stayed after the confirm (never tapped again)")
    assert "elixir dropped by 0, not 3150000" in result.reason
    assert game.taps == [*UP_TO_THE_DIALOG, CONFIRM_POINT, *HOME] and confirms(game) == 1
    assert game.elixir == mg.ELIXIR and game.state == "home" and game.strays == []
    # The looks after the confirm are dumped.
    dumped = [looks for looks in labels(game, "dump") if looks[0].startswith("research_after")]
    assert dumped and len(dumped[0]) == 3


def test_the_dry_run_verifies_the_dialog_and_logs_would_confirm(window_config, caplog):
    game = rg.ResearchGame(after_entry="dialog")
    with caplog.at_level(logging.INFO, logger="cocbot.research"):
        result = call(window_config, game).run()
    assert result.status is UpgradeStatus.DRY_RUN
    assert result.reason == "dry_run: the dialog was verified"
    assert game.taps == [*UP_TO_THE_DIALOG, *HOME] and confirms(game) == 0
    assert not result.confirmed and game.elixir == mg.ELIXIR and game.state == "home"
    would = [r.getMessage() for r in caplog.records if "research_would_confirm" in r.getMessage()]
    assert len(would) == 1 and "price=3150000" in would[0] and "resource=elixir" in would[0]
