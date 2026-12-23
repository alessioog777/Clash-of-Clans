"""The speed button of a running battle: its picture on real crops, the [speed] section
of config/battle.toml, and what the tapper sends for it."""

import shutil
from dataclasses import replace
from pathlib import Path

import cv2
import frames
import numpy as np
import pytest
from attack_tap_rig import (
    SCENES,
    SPEED_AT,
    SPEED_CENTER,
    Recorder,
    enemy,
    tapper_for,
    with_speed,
    with_state,
)
from fakes import FakeClock

from cocbot.attack_tap import BUDGETS
from cocbot.battle_layout import MAX_SPEED_TAPS, RULES, check_speed_point, load_battle_layout
from cocbot.battle_speed import (
    MIN_SCORE,
    UNKNOWN,
    find_speed,
    green_button,
    load_speed_looks,
)
from cocbot.errors import VisionError
from cocbot.geometry import Region
from cocbot.vision import TEMPLATES_DIR

CROPS = frames.DATA_DIR / "speed"
# The search region of the shipped file.
REGION = Region(1095, 370, 105, 170)
# The crops of 2026-12-21 hold the upper part of it.
CROP = Region(1095, 370, 105, 120)
IN_CROP = Region(0, 0, CROP.w, CROP.h)
BUTTON_IN_CROP = Region(SPEED_AT.x - CROP.x, SPEED_AT.y - CROP.y, 57, 61)
SHIPPED = frames.REPO_ROOT / "config" / "battle.toml"
SHOWN = sorted(CROPS.glob("shown_*.png"))
NONE = sorted(CROPS.glob("none_*.png"))
# The button after the first tap of the first live battle with it (2026-12-21).
FAST = CROPS / "fast_4x_live.png"
# The whole search region on 2026-12-23: the game shows the button 50 pixels lower.
MOVED = CROPS / "moved_1x_live.png"
MOVED_BY = 50


def crop(path: Path):
    picture = cv2.imread(str(path), cv2.IMREAD_COLOR)
    assert picture is not None and picture.shape == (CROP.h, CROP.w, 3)
    return picture


@pytest.fixture(scope="module")
def looks():
    return load_speed_looks(TEMPLATES_DIR)


# --- the picture on real crops (captures/en/atk2, captures/en/speed, ...) ---------------


def test_there_are_crops_with_and_without_the_button():
    assert len(SHOWN) == 3 and len(NONE) >= 12


@pytest.mark.parametrize("path", SHOWN, ids=lambda p: p.stem)
def test_the_button_is_found_on_every_battle_frame_that_shows_it(path, looks):
    seen = find_speed(crop(path), IN_CROP, looks)
    assert seen.look == "1x" and seen.score > 0.99
    assert seen.rect == BUTTON_IN_CROP
    assert green_button(crop(path), BUTTON_IN_CROP)


def test_4x_is_shipped_and_found_on_the_live_crop(looks):
    assert set(looks.templates) == {"1x", "4x"}
    seen = find_speed(crop(FAST), IN_CROP, looks)
    assert seen.look == "4x" and seen.score > 0.99
    assert seen.rect == BUTTON_IN_CROP
    assert green_button(crop(FAST), BUTTON_IN_CROP)


def test_the_button_is_found_and_may_be_tapped_where_the_game_moved_it(looks):
    speed = load_battle_layout(SHIPPED, frames.SIZE).speed
    frame = np.zeros((frames.SIZE.height, frames.SIZE.width, 3), np.uint8)
    picture = cv2.imread(str(MOVED), cv2.IMREAD_COLOR)
    frame[REGION.y : REGION.y + REGION.h, REGION.x : REGION.x + REGION.w] = picture
    seen = find_speed(frame, speed.region, looks)
    assert seen.look == "1x" and seen.score > 0.99
    assert seen.rect == Region(SPEED_AT.x, SPEED_AT.y + MOVED_BY, 57, 61)
    assert green_button(frame, seen.rect)
    check_speed_point(seen.center, speed.region, frames.SIZE)
    # No map tap may touch it there either.
    assert any(
        area.x <= seen.rect.x
        and area.y <= seen.rect.y
        and seen.rect.x + seen.rect.w <= area.x + area.w
        and seen.rect.y + seen.rect.h <= area.y + area.h
        for area in RULES[frames.SIZE].hud
    )


@pytest.mark.parametrize("path", SHOWN, ids=lambda p: p.stem)
def test_1x_is_never_taken_for_4x(path, looks):
    only_4x = replace(looks, templates={"4x": looks.templates["4x"]})
    assert find_speed(crop(path), IN_CROP, only_4x).look is None
    only_1x = replace(looks, templates={"1x": looks.templates["1x"]})
    assert find_speed(crop(FAST), IN_CROP, only_1x).look is None


@pytest.mark.parametrize("path", NONE, ids=lambda p: p.stem)
def test_nothing_else_is_taken_for_the_button(path, looks):
    # The bushes behind it at 1m 2s, the battle after the win, the green "Free!" of the
    # village, the result screen, every other screen of a whole battle.
    seen = find_speed(crop(path), IN_CROP, looks)
    assert seen.look is None and seen.score < 0.6 < MIN_SCORE
    assert not green_button(crop(path), BUTTON_IN_CROP)


def test_the_return_home_button_is_no_speed_button(looks):
    # The green button of the result screen, put into the search region.
    region = crop(NONE[0]).copy()
    home = frames.data("en/return_home_f06.png")[:, 40:145]
    region[20 : 20 + home.shape[0], : home.shape[1]] = home
    assert find_speed(region, IN_CROP, looks).look is None


def test_the_picture_of_1x_is_needed_and_the_others_are_optional(tmp_path):
    (tmp_path / "battle").mkdir()
    with pytest.raises(VisionError, match="speed button picture not found"):
        load_speed_looks(tmp_path)
    shutil.copy(TEMPLATES_DIR / "battle/speed_1x.png", tmp_path / "battle/speed_1x.png")
    assert set(load_speed_looks(tmp_path).templates) == {"1x"}
    shutil.copy(TEMPLATES_DIR / "battle/speed_1x.png", tmp_path / "battle/speed_4x.png")
    assert set(load_speed_looks(tmp_path).templates) == {"1x", "4x"}
    (tmp_path / "battle/speed_2x.png").write_bytes(b"no picture")
    with pytest.raises(VisionError, match="not readable"):
        load_speed_looks(tmp_path)


# --- config/battle.toml [speed] ---------------------------------------------------------


def test_the_shipped_section():
    layout = load_battle_layout(SHIPPED, frames.SIZE)
    assert layout is not None
    speed = layout.speed
    assert speed.enabled and speed.max_taps == MAX_SPEED_TAPS == BUDGETS["speed"] == 3
    assert speed.min_interval_s == 2.0 and speed.region == REGION
    # The button lies in the HUD area no map tap may touch.
    assert any(
        area.x <= SPEED_CENTER.x < area.x + area.w and area.y <= SPEED_CENTER.y < area.y + area.h
        for area in RULES[frames.SIZE].hud
    )


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("speed_up = true", 'speed_up = "yes"', "speed_up"),
        ("max_taps = 3", "max_taps = 4", "max_taps"),
        ("min_interval_s = 2.0", "min_interval_s = 1.0", "min_interval_s"),
        ("region = [1095, 370, 105, 170]", "region = [1000, 370, 105, 170]", "must lie inside"),
        ("region = [1095, 370, 105, 170]", "region = [500, 600, 100, 100]", "must lie inside"),
        ("max_taps = 3\n", "", "missing key 'max_taps'"),
    ],
)
def test_a_broken_section_is_rejected(tmp_path, old, new, message):
    text = SHIPPED.read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "battle.toml"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(VisionError, match=message):
        load_battle_layout(path, frames.SIZE)


# --- the tapper -------------------------------------------------------------------------

ANY = frozenset({"1x", "2x", UNKNOWN})


def battle_tapper(*shots, committed: bool = True):
    device = Recorder(*shots)
    tapper = tapper_for(device, with_state("pekka"), FakeClock())
    tapper.committed = committed
    return device, tapper


def test_the_button_is_tapped_at_its_centre_on_a_running_battle():
    device, tapper = battle_tapper(with_speed(enemy("surrender")))
    outcome = tapper.speed(ANY)
    assert outcome.sent and device.sent == [("tap", SPEED_CENTER)]
    assert tapper.taps[-1].kind == "speed" and tapper.taps[-1].target == "1x"


@pytest.mark.parametrize(
    "frame",
    [
        enemy("surrender"),  # no button
        with_speed(enemy("scout")),  # the search, before the battle
        with_speed(SCENES["go_home"]),  # the result screen
        with_speed(frames.village_frame()),
    ],
    ids=["no_button", "scout", "result", "village"],
)
def test_nothing_is_sent_without_the_button_on_a_running_battle(frame):
    device, tapper = battle_tapper(frame)
    assert not tapper.speed(ANY).sent and device.sent == []


def test_nothing_is_sent_before_a_troop_is_out():
    device, tapper = battle_tapper(with_speed(enemy("surrender")), committed=False)
    assert not tapper.speed(ANY).sent and device.sent == []


def test_nothing_is_sent_when_the_second_frame_no_longer_shows_it():
    # A stale frame: the button was there on the first look, not on the one before the tap.
    device, tapper = battle_tapper(with_speed(enemy("surrender")), enemy("surrender"))
    outcome = tapper.speed(ANY)
    assert not outcome.sent and device.sent == []


def test_a_look_that_is_not_asked_for_is_not_tapped():
    device, tapper = battle_tapper(with_speed(enemy("surrender")))
    assert not tapper.speed(frozenset({UNKNOWN})).sent and device.sent == []


def test_the_shipped_switch_turns_it_off():
    from attack_rig import shipped_attack_layout

    layout = shipped_attack_layout()
    off = replace(
        layout, battle=replace(layout.battle, speed=replace(layout.battle.speed, enabled=False))
    )
    device = Recorder(with_speed(enemy("surrender")))
    tapper = tapper_for(device, with_state("pekka"), FakeClock(), off)
    tapper.committed = True
    assert not tapper.speed(ANY).sent and device.sent == []
