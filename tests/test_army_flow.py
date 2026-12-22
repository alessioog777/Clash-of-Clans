"""The army routine (``army_flow.ArmySelect``) on a model of the game (``army_rig``)."""

import logging
from dataclasses import replace
from pathlib import Path

import army_rig as rig
import pytest
from fakes import FakeClock

from cocbot.army_config import ArmyConfig
from cocbot.army_cookbook import load_cookbook_vision
from cocbot.army_flow import ArmySelect, ArmyStatus
from cocbot.army_layout import BUTTONS, ArmyButton
from cocbot.army_tap import tappable
from cocbot.geometry import Point, Region
from cocbot.handlers import DryRunDevice
from cocbot.state import Screen
from cocbot.vision import TEMPLATES_DIR

FIRE = "th12_fire_in_the_sky_3"
WITCH = "th12_go_witch_4"
ATTACK = ArmyButton("attack", frozenset({Screen.VILLAGE}), Point(72, 678), rig.ATTACK)
CFG = ArmyConfig(
    enabled=True,
    dry_run=False,
    town_hall=12,
    min_interval_h=6,
    max_swipes=8,
    recipes={12: (FIRE,)},
)


@pytest.fixture(scope="module")
def vision():
    return load_cookbook_vision(TEMPLATES_DIR)


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def game(clock):
    return rig.ArmyGame(clock)


@pytest.fixture
def saved():
    return []


def select(config, game, vision, clock, saved, cfg=CFG, device=None):
    def save(frame, label):
        saved.append(label)
        return Path(f"{label}.png")

    return ArmySelect(
        cfg,
        config.scout,
        rig.classifier(),
        vision,
        ATTACK,
        game if device is None else device,
        save=save,
        sleep=clock.sleep,
        clock=clock,
    )


def names(result):
    return [tap.button for tap in result.taps]


def assert_safe(game):
    assert game.stray == []
    assert game.forbidden_taps() == []


def test_the_recipe_is_selected_and_the_game_goes_home(config, game, vision, clock, saved):
    result = select(config, game, vision, clock, saved).run((FIRE,))
    assert result.status is ArmyStatus.SELECTED, result.reason
    assert result.recipe == FIRE and result.home and not result.danger
    assert game.used == [FIRE]
    assert names(result) == [
        "attack",
        "edit_army",
        "tab_cookbook",
        "use",
        "close_x",
        "close_menu",
    ]
    assert game.screen == "village" and game.swipes == []
    assert saved == ["army_selected"]
    assert_safe(game)


def test_a_recipe_further_down_is_scrolled_to(config, game, vision, clock, saved):
    result = select(config, game, vision, clock, saved).run((WITCH,))
    assert result.status is ArmyStatus.SELECTED, result.reason
    assert game.used == [WITCH]
    assert game.swipes and all(start.y > end.y for start, end, _ in game.swipes)
    assert all(ms == 600 for _, _, ms in game.swipes)
    assert_safe(game)


def test_an_editor_left_on_the_cookbook_after_use_gets_my_army_opened(config, clock, vision, saved):
    game = rig.ArmyGame(clock, after_use="cookbook")
    result = select(config, game, vision, clock, saved).run((FIRE,))
    assert result.status is ArmyStatus.SELECTED
    assert names(result)[3:5] == ["use", "tab_my_army"]
    assert saved == ["army_selected"]
    assert_safe(game)


def test_a_title_that_differs_is_never_used(config, game, vision, clock, saved):
    # "TH12 - Fire in the Sky 2" on the card where "... 3" was.
    import frames

    page = rig.editor_frame("cookbook", "top").copy()
    two = frames.template("army/title_th12_lavaloon_2.png")[:, -16:]
    frames.put(page, two, Point(121 + 200 - 16, 384))
    page.setflags(write=False)
    game.replaced["top"] = page
    result = select(config, game, vision, clock, saved).run((FIRE,))
    assert result.status is ArmyStatus.ABORTED
    assert "none of th12_fire_in_the_sky_3" in result.reason
    assert game.used == [] and "use" not in names(result)
    assert result.home and game.screen == "village"
    assert_safe(game)


def test_the_list_end_without_the_recipe_aborts(config, clock, vision, saved):
    # The list shows the lower cards only: down to its end, up to its top, nothing.
    game = rig.ArmyGame(clock, pages=("cook1", "end"))
    result = select(config, game, vision, clock, saved).run((FIRE,))
    assert result.status is ArmyStatus.ABORTED
    assert "none of" in result.reason
    assert result.seen == ["th12_over_and_under_2", "th12_lavaloon_2", WITCH]
    assert game.used == [] and result.home
    downs = [s for s in game.swipes if s[0].y > s[1].y]
    ups = [s for s in game.swipes if s[0].y < s[1].y]
    assert len(downs) == 2 and len(ups) == 2  # one more each: the list stood still
    assert_safe(game)


def test_a_lower_choice_is_taken_when_the_best_is_missing(config, clock, vision, saved):
    game = rig.ArmyGame(clock, pages=("cook1", "end"))
    result = select(config, game, vision, clock, saved).run((FIRE, WITCH))
    assert result.status is ArmyStatus.SELECTED, result.reason
    assert game.used == [WITCH] and result.recipe == WITCH
    assert_safe(game)


def test_an_unknown_screen_after_use_is_saved_and_nothing_is_tapped_on_it(
    config, clock, vision, saved
):
    game = rig.ArmyGame(clock, after_use="unknown")
    result = select(config, game, vision, clock, saved).run((FIRE,))
    assert result.status is ArmyStatus.ABORTED and result.danger
    assert "not the army editor" in result.reason
    assert saved == ["army_after_use"]
    assert names(result)[-1] == "use" and not result.home
    assert_safe(game)


def test_a_known_screen_after_use_is_saved_and_closed(config, clock, vision, saved):
    game = rig.ArmyGame(clock, after_use="attack_menu")
    result = select(config, game, vision, clock, saved).run((FIRE,))
    assert result.status is ArmyStatus.ABORTED and result.danger
    assert saved == ["army_after_use"]
    assert names(result)[-1] == "close_menu" and result.home
    assert_safe(game)


def test_a_dry_run_sends_no_use(config, game, vision, clock, saved, caplog):
    caplog.set_level(logging.INFO, logger="cocbot.army")
    cfg = replace(CFG, dry_run=True)
    result = select(config, game, vision, clock, saved, cfg=cfg).run((FIRE,))
    assert result.status is ArmyStatus.DRY_RUN and result.recipe == FIRE
    assert game.used == [] and result.home
    use = [tap for tap in result.taps if tap.button == "use"]
    assert len(use) == 1 and not use[0].sent
    assert use[0].point not in game.taps
    assert "army_would_tap button=use" in caplog.text
    assert names(result)[-2:] == ["close_x", "close_menu"]
    assert_safe(game)


def test_a_dry_device_sends_nothing(config, game, vision, clock, saved):
    device = DryRunDevice(game)
    result = select(config, game, vision, clock, saved, device=device).run((FIRE,))
    assert result.status is ArmyStatus.DRY_RUN
    assert game.taps == [] and game.swipes == []
    assert names(result) == ["attack"]


def test_nothing_happens_away_from_the_village(config, game, vision, clock, saved):
    game.screen = "attack_menu"
    result = select(config, game, vision, clock, saved).run((FIRE,))
    assert result.status is ArmyStatus.ABORTED
    assert "not on the home village" in result.reason
    # Only the way back: the menu is closed.
    assert names(result) == ["close_menu"] and result.home


def test_no_recipe_for_the_town_hall_taps_nothing(config, game, vision, clock, saved):
    result = select(config, game, vision, clock, saved).run(())
    assert result.status is ArmyStatus.ABORTED and result.taps == []


def test_every_tap_of_the_routine_is_a_known_button(config, clock, vision, saved):
    game = rig.ArmyGame(clock, pages=("cook1", "end"))
    select(config, game, vision, clock, saved).run((FIRE, WITCH))
    rects = [button.rect for button in BUTTONS.values()] + [rig.ATTACK]
    rects += [rig.use_rect(y) for page in rig.PAGES.values() for y in page.values()]
    for point in game.taps:
        assert any(r.x <= point.x < r.x + r.w and r.y <= point.y < r.y + r.h for r in rects)


def test_a_use_below_the_band_is_not_tappable():
    card_region = Region(80, 579, 1040, 186)
    from cocbot.army_cookbook import Card

    low = Card(FIRE, rig.use_rect(621), card_region)
    assert not tappable(low)
