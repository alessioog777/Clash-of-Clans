"""One call of the apprentice against the offline game (``apprentice_game``)."""

import apprentice_game as ag
import frames
import pytest
from fakes import FakeClock

from cocbot.apprentice_flow import BANDS, ApprenticeFlow, Status, check_point
from cocbot.apprentice_vision import GEM_BUTTON
from cocbot.errors import UpgradeError
from cocbot.geometry import Point
from cocbot.upgrade_menu_points import MENU_X_POINT, OPEN_POINT

GEM_PRICE = Point(765, 650)


def call(game: ag.ApprenticeGame):
    clock = FakeClock()
    saved: list[str] = []
    flow = ApprenticeFlow(
        game,  # type: ignore[arg-type]
        frames.shipped_classifier(),
        sleep=clock.sleep,
        clock=clock,
        save=lambda frame, label: saved.append(label),
        wait_s=6.0,
    )
    return flow.run(), saved


def no_gem(game: ag.ApprenticeGame) -> bool:
    gem = GEM_BUTTON
    return not any(gem.x <= p.x < gem.x + gem.w and gem.y <= p.y < gem.y + gem.h for p in game.taps)


def test_he_is_assigned_to_the_row_that_ends_first():
    game = ag.ApprenticeGame()
    result, saved = call(game)
    assert result.status is Status.ASSIGNED, result.reason
    assert result.minutes == 341 and game.assigned_y == 523
    assert result.taps == ["menu_open", "face", "assign", "confirm", "dialog_x", "menu_x"]
    assert game.taps[0] == OPEN_POINT and game.taps[2].y == 523
    assert game.state == "home" and game.strays == [] and saved == []
    assert no_gem(game)


def test_the_label_unlock_only_opens_and_closes_the_menu():
    game = ag.ApprenticeGame(label="unlock")
    result, _ = call(game)
    assert result.status is Status.NOT_READY
    assert result.taps == ["menu_open", "menu_x"]
    assert game.taps[-1].y == MENU_X_POINT.y and game.state == "home"


def test_time_left_closes_his_dialog_without_an_assign():
    game = ag.ApprenticeGame(busy=True)
    result, _ = call(game)
    assert result.status is Status.NOT_READY
    assert result.taps == ["menu_open", "face", "dialog_x", "menu_x"]
    assert game.assigned_y is None and game.state == "home" and game.strays == []


def test_no_popup_after_assign_is_refused_and_closed():
    game = ag.ApprenticeGame(popup_opens=False)
    result, saved = call(game)
    assert result.status is Status.REFUSED
    assert saved == ["apprentice_no_popup"]
    assert result.taps == ["menu_open", "face", "assign", "dialog_x", "menu_x"]
    assert game.state == "home" and no_gem(game)


def test_a_confirm_without_a_job_is_danger():
    game = ag.ApprenticeGame(confirm_works=False)
    result, saved = call(game)
    assert result.status is Status.DANGER
    assert "apprentice_unproven" in saved
    # Everything is still closed by its X: the popup, his dialog, the menu.
    assert result.taps == [
        "menu_open",
        "face",
        "assign",
        "confirm",
        "popup_x",
        "dialog_x",
        "menu_x",
    ]
    assert game.state == "home" and no_gem(game)


def test_a_dry_run_logs_the_first_input_and_ends():
    game = ag.ApprenticeGame(dry_run=True)
    result, _ = call(game)
    assert result.status is Status.DRY_RUN
    assert result.taps == ["menu_open"] and game.state == "home"


def test_a_dry_run_from_his_open_dialog_names_the_row():
    game = ag.ApprenticeGame(state="dialog", dry_run=True)
    result, _ = call(game)
    assert result.status is Status.DRY_RUN
    assert result.taps == ["assign"] and game.taps[0].y == 523
    assert "(1055, 523)" in result.reason


def test_his_open_dialog_is_used_as_it_is():
    game = ag.ApprenticeGame(state="dialog")
    result, _ = call(game)
    assert result.status is Status.ASSIGNED
    assert result.taps == ["assign", "confirm", "dialog_x", "menu_x"]
    assert game.state == "home"


def test_an_unknown_screen_sends_nothing():
    game = ag.ApprenticeGame(state="popup")
    result, _ = call(game)
    assert result.status is Status.SKIPPED
    assert game.taps == []


def test_no_kind_may_land_on_the_gem_button():
    for kind in BANDS:
        with pytest.raises(UpgradeError, match="gem button"):
            check_point(kind, GEM_PRICE)


def test_a_point_outside_its_band_is_refused():
    with pytest.raises(UpgradeError, match="outside its band"):
        check_point("assign", Point(700, 310))
    with pytest.raises(UpgradeError, match="no input kind"):
        check_point("upgrade", Point(1055, 310))
