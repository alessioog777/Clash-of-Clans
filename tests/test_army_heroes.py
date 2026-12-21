"""The heroes of the My Army tab (``army_heroes``): real crops of the English game and the
army routine on ``army_rig.ArmyGame`` with a hero that is being upgraded."""

from dataclasses import replace
from pathlib import Path

import army_rig as rig
import frames
import pytest
from fakes import FakeClock
from test_army_flow import ATTACK, CFG, FIRE, assert_safe, names

from cocbot.army_cookbook import load_cookbook_vision
from cocbot.army_flow import ArmySelect, ArmyStatus
from cocbot.army_heroes import (
    HeroOutcome,
    box_state,
    idle_hero,
    load_hero_vision,
    pick_tap,
    picker,
    upgrading_column,
    warn_gone,
    warned,
)
from cocbot.army_layout import (
    CLOSE_PICK,
    FORBIDDEN,
    HERO_COLUMN_AREA,
    HERO_COLUMNS,
    PANEL,
    check_hero,
    contains,
    hero_column_tap,
)
from cocbot.geometry import Point
from cocbot.vision import TEMPLATES_DIR

TITLE = Point(330, 172)
KING_FACE = Point(230, 330)


@pytest.fixture(scope="module")
def heroes():
    return load_hero_vision(TEMPLATES_DIR)


@pytest.fixture(scope="module")
def vision():
    return load_cookbook_vision(TEMPLATES_DIR)


def tab(state):
    return rig.editor_frame("my_army", heroes=state)


def test_the_upgrading_queen_and_the_warning_are_read(heroes):
    frame = tab("busy")
    assert upgrading_column(frame, heroes) == 0
    assert warned(frame, heroes) and not warn_gone(frame, heroes)
    assert picker(frame, heroes) is None


def test_the_queen_upgrading_in_the_second_column_is_read(heroes):
    frame = frames.texture(3)
    frames.put(frame, frames.data("army/heroes_top_queen2_a02.png"), Point(76, 194))
    assert upgrading_column(frame, heroes) == 1
    assert warned(frame, heroes)


def test_the_king_in_the_slot_shows_no_badge_and_no_warning(heroes):
    frame = tab("king")
    assert upgrading_column(frame, heroes) is None
    assert not warned(frame, heroes) and warn_gone(frame, heroes)


def test_the_popover_offers_the_idle_king(heroes):
    frame = tab("pick_busy")
    assert picker(frame, heroes) == TITLE
    assert idle_hero(frame, heroes, TITLE) == ("king", KING_FACE)
    assert box_state(frame, KING_FACE) == "empty"
    assert pick_tap(KING_FACE) == Point(251, 375)


def test_the_ticked_king_is_no_longer_offered(heroes):
    frame = tab("pick_king")
    assert picker(frame, heroes) == TITLE
    assert box_state(frame, KING_FACE) == "ticked"
    assert warn_gone(frame, heroes)
    assert idle_hero(frame, heroes, TITLE) is None


def test_a_grey_king_is_not_offered(heroes):
    assert idle_hero(rig.grey_king_frame(), heroes, TITLE) is None


def test_only_the_king_has_a_face_template(heroes):
    assert list(heroes.faces) == ["king"]


def test_the_hero_taps_lie_on_no_forbidden_button():
    for column in range(HERO_COLUMNS):
        point = hero_column_tap(column)
        assert contains(HERO_COLUMN_AREA, point)
        check_hero("hero_column", point)
    for point in (CLOSE_PICK, pick_tap(KING_FACE)):
        check_hero("hero", point)
        assert contains(PANEL, point)
        assert not contains(rig.POPOVER, CLOSE_PICK)
    assert not any(contains(region, CLOSE_PICK) for region in FORBIDDEN.values())


def run(config, game, vision, heroes, clock, cfg=CFG):
    saved = []

    def save(frame, label):
        saved.append(label)
        return Path(f"{label}.png")

    select = ArmySelect(
        cfg,
        config.scout,
        rig.classifier(),
        vision,
        ATTACK,
        game,
        save=save,
        heroes=heroes,
        sleep=clock.sleep,
        clock=clock,
    )
    return select.run((FIRE,)), saved


def test_the_upgrading_queen_is_swapped_for_the_king(config, vision, heroes):
    clock = FakeClock()
    game = rig.ArmyGame(clock, heroes_after_use="busy")
    result, saved = run(config, game, vision, heroes, clock)
    assert result.status is ArmyStatus.SELECTED, result.reason
    assert result.heroes == HeroOutcome.SWAPPED and result.hero == "king"
    assert names(result)[3:] == [
        "use",
        "hero_column",
        "hero_pick",
        "hero_close",
        "close_x",
        "close_menu",
    ]
    assert game.hero_taps == ["column", "king", "close"]
    assert game.heroes == "king" and result.home
    hero_points = [tap.point for tap in result.taps if tap.button.startswith("hero_")]
    assert hero_points == [Point(131, 420), Point(251, 375), CLOSE_PICK]
    assert saved == ["army_selected"]
    assert_safe(game)


def test_no_idle_hero_closes_the_popover_again(config, vision, heroes):
    clock = FakeClock()
    game = rig.ArmyGame(clock, heroes_after_use="busy", no_king=True)
    result, _ = run(config, game, vision, heroes, clock)
    assert result.status is ArmyStatus.SELECTED
    assert result.heroes == HeroOutcome.NO_IDLE and result.hero is None
    assert game.hero_taps == ["column", "close"]
    assert "hero_pick" not in names(result)
    assert game.heroes == "busy" and result.home
    assert_safe(game)


def test_heroes_that_are_ready_are_not_touched(config, vision, heroes):
    clock = FakeClock()
    game = rig.ArmyGame(clock)
    result, _ = run(config, game, vision, heroes, clock)
    assert result.status is ArmyStatus.SELECTED
    assert result.heroes == HeroOutcome.READY
    assert game.hero_taps == [] and not any(n.startswith("hero_") for n in names(result))


def test_a_dry_run_taps_no_hero(config, vision, heroes):
    clock = FakeClock()
    game = rig.ArmyGame(clock, heroes_after_use="busy")
    result, _ = run(config, game, vision, heroes, clock, cfg=replace(CFG, dry_run=True))
    assert result.status is ArmyStatus.DRY_RUN
    assert result.heroes is None and game.hero_taps == []
    assert not any(tap.button.startswith("hero_") for tap in result.taps)
    assert_safe(game)
