from dataclasses import replace

import pytest
from equipment_game import Clock, FakeGame, is_village

from cocbot.equipment_config import EquipmentConfig
from cocbot.equipment_flow import EquipmentFlow, EquipmentStatus
from cocbot.equipment_layout import CONFIRM_POINT
from cocbot.equipment_tap import EquipmentError, check_point
from cocbot.errors import ScreenshotError, SessionLocked
from cocbot.geometry import Point

CFG = EquipmentConfig(
    enabled=True,
    dry_run=False,
    interval_s=1800,
    priority=(
        "eternal_tome",
        "giant_arrow",
        "healer_puppet",
        "rage_gem",
        "earthquake_boots",
        "barbarian_puppet",
        "dark_orb",
        "metal_pants",
    ),  # fmt: skip
    shiny_reserve=1500,
    glowy_reserve=100,
    starry_reserve=0,
    allow_starry=False,
    max_upgrades_per_call=2,
    max_upgrades_per_hour=4,
    refused_backoff_s=21600,
)


def run(game: FakeGame, cfg: EquipmentConfig = CFG, limit: int = 1, skip=frozenset()):
    dumps: list[str] = []
    clock = Clock()
    flow = EquipmentFlow(
        game,  # type: ignore[arg-type]
        is_village,
        cfg,
        dump=lambda frame, label: dumps.append(label),
        sleep=clock.sleep,
        clock=clock,
    )
    return flow.run(limit, skip), dumps


def test_the_first_item_of_the_priority_is_upgraded_and_proven():
    game = FakeGame()
    result, dumps = run(game)
    assert result.status is EquipmentStatus.UPGRADED
    assert result.upgraded == [("eternal_tome", {"shiny": 1440})]
    assert result.taps == ["menu_open", "row", "confirm", "dialog_x", "builders_tab", "menu_x"]
    assert game.screen == "village"
    assert dumps == []
    assert CONFIRM_POINT in game.taps
    assert Point(980, 497) in game.taps  # the tome's name


def test_a_menu_on_another_tab_gets_the_anvil_tab_first():
    game = FakeGame(menu_opens_on="lab")
    result, _ = run(game)
    assert result.status is EquipmentStatus.UPGRADED
    assert result.taps[:2] == ["menu_open", "anvil_tab"]


def test_skipped_items_are_passed_over():
    # The next pick is the giant arrow (its captured dialog has other counters than the
    # fake tab: refused, which shows it was the one tapped).
    result, _ = run(FakeGame(), skip=frozenset({"eternal_tome"}))
    assert result.upgraded == []
    assert result.refused == "giant_arrow"


def test_dry_run_checks_the_dialog_and_never_confirms():
    game = FakeGame()
    result, _ = run(game, replace(CFG, dry_run=True))
    assert result.status is EquipmentStatus.DRY_RUN
    assert "confirm" not in result.taps
    assert CONFIRM_POINT not in game.taps
    assert game.screen == "village"
    assert any("would confirm eternal_tome" in line for line in result.lines)


def test_a_dry_run_device_ends_the_call_at_its_first_tap():
    game = FakeGame(dry_run=True)
    result, _ = run(game)
    assert result.status is EquipmentStatus.DRY_RUN
    assert result.taps == ["menu_open"]


def test_a_dialog_that_does_not_match_the_tab_is_refused_and_closed():
    # The second pick (giant arrow) opens a dialog whose counters (6078) are not the tab's
    # (the fake tab keeps 9318): refused, closed, the first upgrade kept.
    game = FakeGame()
    result, dumps = run(game, limit=2)
    assert result.status is EquipmentStatus.REFUSED
    assert result.upgraded == [("eternal_tome", {"shiny": 1440})]
    assert result.refused == "giant_arrow"
    assert result.taps.count("confirm") == 1
    assert dumps == ["equipment_refused"]
    assert game.screen == "village"


def test_nothing_affordable_closes_without_a_row_tap():
    game = FakeGame()
    result, _ = run(game, replace(CFG, shiny_reserve=9300))
    assert result.status is EquipmentStatus.NOTHING
    assert "row" not in result.taps
    assert game.screen == "village"


def test_an_unproven_confirm_is_reported():
    game = FakeGame(confirm_works=False)
    result, dumps = run(game)
    assert result.status is EquipmentStatus.UNPROVEN
    assert result.upgraded == []
    assert "equipment_unproven" in dumps
    assert game.screen == "village"


def test_no_village_no_tap():
    game = FakeGame(screen="forge")
    result, _ = run(game)
    assert result.status is EquipmentStatus.NOT_READY
    assert game.taps == []


def test_the_tapper_keeps_off_equip_and_out_of_bands():
    with pytest.raises(EquipmentError):
        check_point("confirm", Point(680, 650))
    with pytest.raises(EquipmentError):
        check_point("row", Point(850, 300))
    with pytest.raises(EquipmentError):
        check_point("swipe", Point(980, 300))
    assert check_point("confirm", CONFIRM_POINT) == CONFIRM_POINT


class _FailingGame(FakeGame):
    """Raises ``error`` once, at the first screenshot (``on="shot"``) or tap (``"tap"``)
    taken while a dialog shows."""

    def __init__(self, error: Exception, on: str) -> None:
        super().__init__()
        self.error: Exception | None = error
        self.on = on

    def _maybe(self, kind: str) -> None:
        if self.error is not None and self.on == kind and self.screen.startswith("dialog:"):
            error, self.error = self.error, None
            raise error

    def screenshot(self):
        self._maybe("shot")
        return super().screenshot()

    def tap(self, point):
        self._maybe("tap")
        super().tap(point)


def test_a_device_error_in_the_dialog_ends_the_call_with_everything_closed():
    game = _FailingGame(ScreenshotError("capture failed"), "shot")
    result, _ = run(game)
    assert result.status is EquipmentStatus.ERROR
    assert "capture failed" in result.reason
    assert "confirm" not in result.taps
    assert result.taps[:2] == ["menu_open", "row"]
    assert result.taps[-1] == "menu_x"
    assert game.screen == "village"


def test_a_lock_is_raised_and_a_later_tidy_closes_what_it_left_open():
    # The lock comes with the Confirm tap (not sent): the dialog stays open.
    game = _FailingGame(SessionLocked("locked"), "tap")
    clock = Clock()
    flow = EquipmentFlow(
        game,  # type: ignore[arg-type]
        is_village,
        CFG,
        dump=lambda frame, label: None,
        sleep=clock.sleep,
        clock=clock,
    )
    with pytest.raises(SessionLocked):
        flow.run(1)
    assert game.screen.startswith("dialog:")
    assert CONFIRM_POINT not in game.taps
    assert flow.tidy() is True
    assert game.screen == "village"
    assert flow.tapper is not None and flow.tapper.taps == ["dialog_x", "builders_tab", "menu_x"]
    assert flow.tidy() is False  # the village: nothing to close
