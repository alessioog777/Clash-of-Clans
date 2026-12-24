"""``ResearchCall`` end to end on the offline game of ``research_game``: the dry run up to
the screen a row opens (no research dialog: ``test_research_confirm`` has the dialog),
the lab busy, storages below the threshold, the menu opened on another tab, and inputs
that must never be sent (the forge, a confirm, gems)."""

from dataclasses import replace

import frames
import menu_game as mg
import pytest
import research_game as rg
import upgrade_rig as ur
from fakes import FakeClock

from cocbot.handlers import DryRunDevice
from cocbot.research_config import ResearchConfig
from cocbot.research_flow import ResearchCall, lab_taken
from cocbot.research_layout import BUILDERS_TAB_POINT, FORGE_AND_LOCKED, LAB_TAB_POINT
from cocbot.research_tap import ResearchTapper
from cocbot.upgrade_layout import CONFIRM_POINT
from cocbot.upgrade_menu_home import MenuHome
from cocbot.upgrade_menu_points import OPEN_POINT, SWIPE_FORWARD
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_result import UpgradeStatus
from cocbot.upgrade_run import load_upgrade_files
from cocbot.upgrade_tap import UpgradeTapper

CFG = ResearchConfig(
    enabled=True,
    dry_run=True,
    priority=("dragon", "balloon", "lightning_spell", "rage_spell", "earthquake_spell"),
    suggested=True,
    min_fill=0.8,
    interval_s=1800,
    retry_s=3600,
    max_per_run=3,
    reserve_elixir=0,
    reserve_dark=0,
)
# Where the menu's X is found on the captured panels (MENU_X_POINT +-10).
MENU_X = rg.Point(1176, 27)
# The Lightning Spell's row on the lab page (155..212): its name is tapped at top + 18.
LIGHTNING_ENTRY = rg.Point(940, 173)


def call(window_config, game, *, cfg=CFG, device=None, clock=None):
    clock = clock or FakeClock()
    device = device or game
    classifier = frames.shipped_classifier()
    config = ur.upgrade_config(window_config)
    files = load_upgrade_files(config)
    home = MenuHome(
        UpgradeTapper(device, classifier, files.layout, files.village.collect, clock, cost_cap=0),
        files.layout.size,
        sleep=clock.sleep,
        clock=clock,
        after_tap_s=1.0,
    )
    return ResearchCall(
        cfg,
        MenuTapper(device, classifier, clock),
        ResearchTapper(device, classifier, clock),
        home,
        read_hud=mg.read_hud,
        storage_caps=rg.CAPS,
        live=not getattr(device, "dry_run", False),
        after_tap_s=1.0,
        sleep=clock.sleep,
        clock=clock,
        capture=lambda frame, label: game.actions.append(("capture", label)),
        dump=lambda looks: game.actions.append(("dump", [label for label, _ in looks])),
    )


def labels(game, kind):
    return [a[1] for a in game.actions if a[0] == kind]


def never_sent(game):
    """No input on the forge or the locked tab, no confirm, nothing stray."""
    for point in game.taps:
        inside = FORGE_AND_LOCKED.x <= point.x and FORGE_AND_LOCKED.y <= point.y
        assert not inside, point
        assert point != CONFIRM_POINT
    assert game.strays == []


# -- the dry run -------------------------------------------------------------------------


def test_the_dry_run_taps_the_lightning_spell_saves_the_unknown_screen_and_stops(window_config):
    game = rg.ResearchGame()
    result = call(window_config, game).run()
    # Open, the lab tab, one swipe that does not move the one-page list (its end), the
    # row's name; on the unknown screen nothing at all.
    assert game.taps == [OPEN_POINT, LAB_TAB_POINT, LIGHTNING_ENTRY]
    assert [(a[1], a[2]) for a in game.actions if a[0] == "swipe"] == [SWIPE_FORWARD]
    assert result.taps == ("menu_open", "lab_tab", "lab_page", "lab_entry")
    assert (result.item, result.pay, result.price) == ("lightning_spell", "elixir", 3_150_000)
    assert result.probed and result.next_screen == "unknown" and result.complete
    assert result.status is UpgradeStatus.NOT_HOME and not result.free_abort
    assert "dry_run: the tap opened unknown" in result.reason
    assert "the screen stayed unknown" in result.reason
    # The three looks at the new screen are dumped and its frame saved.
    assert ["research_next1", "research_next2", "research_next3"] in labels(game, "dump")
    assert "research_next_unknown" in labels(game, "capture")
    assert (game.state, game.elixir) == ("next", mg.ELIXIR)
    never_sent(game)


def test_a_row_that_opens_nothing_ends_the_dry_run_at_home(window_config):
    game = rg.ResearchGame(after_entry="nothing")
    result = call(window_config, game).run()
    assert result.status is UpgradeStatus.DRY_RUN and result.next_screen == "lab_tab"
    assert result.reason.startswith("dry_run: the tap opened nothing")
    # Back through the builders tab and the menu's X (found where it is drawn).
    assert game.taps == [OPEN_POINT, LAB_TAB_POINT, LIGHTNING_ENTRY, BUILDERS_TAB_POINT, MENU_X]
    assert result.taps[-2:] == ("builders_tab", "menu_x")
    assert game.state == "home"
    never_sent(game)


def test_without_dry_run_the_unverified_screen_is_not_confirmed_and_not_free(window_config):
    game = rg.ResearchGame(after_entry="nothing")
    result = call(window_config, game, cfg=replace(CFG, dry_run=False)).run()
    assert result.status is UpgradeStatus.ABORTED and not result.free_abort
    assert result.reason.startswith("no research dialog: the tap opened nothing")
    assert game.state == "home" and game.elixir == mg.ELIXIR
    never_sent(game)


def test_a_dry_run_device_logs_the_first_tap_and_sends_nothing(window_config):
    game = rg.ResearchGame()
    result = call(window_config, game, device=DryRunDevice(game)).run()
    assert result.status is UpgradeStatus.DRY_RUN and result.taps == ("menu_open",)
    assert game.inputs == [] and game.state == "home"


# -- nothing to do -----------------------------------------------------------------------


def test_a_busy_lab_closes_the_menu_without_touching_the_lab_tab(window_config):
    game = rg.ResearchGame(busy=True)
    result = call(window_config, game).run()
    assert result.status is UpgradeStatus.SKIPPED and result.lab_busy
    assert result.lab == (0, 5) and result.reason.startswith("lab_busy")
    assert result.taps == ("menu_open", "menu_x") and game.state == "home"
    assert LAB_TAB_POINT not in game.taps and result.item is None
    never_sent(game)


def test_storages_below_the_threshold_send_nothing(window_config):
    # Elixir 5 M of 14 M, dark 200 000 of 300 000: neither is 80 % full.
    game = rg.ResearchGame(elixir=5_000_000, dark=200_000)
    result = call(window_config, game).run()
    assert result.status is UpgradeStatus.SKIPPED and "80% full" in result.reason
    assert game.inputs == [] and result.taps == ()


def test_elixir_below_the_threshold_chooses_the_earthquake_spell_for_dark_elixir(window_config):
    game = rg.ResearchGame(elixir=5_000_000)
    result = call(window_config, game).run()
    assert (result.item, result.pay, result.price) == ("earthquake_spell", "dark_elixir", 21_000)
    # The Earthquake Spell's row lies at 377..434.
    assert game.taps[2] == rg.Point(940, 395)


def test_nothing_affordable_closes_the_lab_through_the_builders_tab(window_config):
    # Only the dark storage is full, and the priority holds no dark unit but the quake,
    # whose price is above what is left over the reserve.
    game = rg.ResearchGame(elixir=5_000_000)
    cfg = replace(CFG, reserve_dark=230_000, suggested=False)
    result = call(window_config, game, cfg=cfg).run()
    assert result.status is UpgradeStatus.NOTHING_ELIGIBLE
    assert game.taps == [OPEN_POINT, LAB_TAB_POINT, BUILDERS_TAB_POINT, MENU_X]
    assert game.state == "home" and game.entered is None
    never_sent(game)


# -- other tabs --------------------------------------------------------------------------


def test_a_menu_that_opens_on_the_forge_switches_to_the_lab_never_touching_the_forge(
    window_config,
):
    game = rg.ResearchGame(opens_on="forge", after_entry="nothing")
    result = call(window_config, game).run()
    assert result.item == "lightning_spell" and result.status is UpgradeStatus.DRY_RUN
    assert game.taps[:2] == [OPEN_POINT, LAB_TAB_POINT]
    never_sent(game)


def test_a_menu_that_opens_on_the_lab_needs_no_tab_tap(window_config):
    game = rg.ResearchGame(opens_on="lab", after_entry="nothing")
    result = call(window_config, game).run()
    assert result.status is UpgradeStatus.DRY_RUN
    assert game.taps[:2] == [OPEN_POINT, LIGHTNING_ENTRY]
    assert "lab_tab" not in result.taps


# -- the live busy lab (22.12., "0/1") ----------------------------------------------------


def test_the_live_busy_lab_on_the_builders_tab_taps_no_tab_and_no_row(window_config):
    game = rg.ResearchGame(real_busy=True)
    result = call(window_config, game, cfg=replace(CFG, dry_run=False)).run()
    assert result.status is UpgradeStatus.SKIPPED and result.lab_busy
    assert result.lab == (0, 1) and result.reason == "lab_busy: the lab reads 0/1"
    assert game.taps == [OPEN_POINT, MENU_X] and game.state == "home"
    assert result.item is None and game.entered is None and game.elixir == mg.ELIXIR
    never_sent(game)


def test_the_live_busy_lab_shown_at_once_goes_home_without_a_row_tap(window_config):
    game = rg.ResearchGame(real_busy=True, opens_on="lab")
    result = call(window_config, game, cfg=replace(CFG, dry_run=False)).run()
    assert result.status is UpgradeStatus.SKIPPED and result.lab_busy
    assert result.lab == (0, 1)
    # Home through the builders tab and the menu's X: never a row, a swipe or a confirm.
    assert game.taps == [OPEN_POINT, BUILDERS_TAB_POINT, MENU_X] and game.state == "home"
    assert all(action[0] != "swipe" for action in game.actions)
    assert game.entered is None and game.elixir == mg.ELIXIR and game.gems == 0
    never_sent(game)


@pytest.mark.parametrize("opens_on", ["builders", "lab"])
def test_the_goblin_researcher_who_takes_gems_is_never_hired(window_config, monkeypatch, opens_on):
    monkeypatch.setitem(rg.PANELS, "lab_busy", rg.PANELS["lab_goblin"])
    game = rg.ResearchGame(real_busy=True, opens_on=opens_on)
    result = call(window_config, game, cfg=replace(CFG, dry_run=False)).run()
    assert result.status is UpgradeStatus.SKIPPED and result.lab_busy
    assert result.lab == (1, 2) and result.reason == "lab_busy: the lab reads 1/2"
    assert game.entered is None and game.elixir == mg.ELIXIR and game.gems == 0
    assert game.state == "home" and all(action[0] != "swipe" for action in game.actions)
    never_sent(game)


@pytest.mark.parametrize(
    ("lab", "taken"),
    [((0, 1), True), ((1, 1), False), ((0, 2), True), ((1, 2), True), ((2, 2), False)],
)
def test_only_a_lab_with_every_place_free_takes_a_research(lab, taken):
    assert lab_taken(*lab) is taken
