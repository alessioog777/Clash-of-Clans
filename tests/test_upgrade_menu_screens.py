"""The screens around the builder menu: placement, the town-hall popup, the HUD of the open
menu, the locators of their buttons and the stray closers of ``cocbot run``."""

import frames
import menu_frames as mf
import menu_rig as rig
import numpy as np
import pytest
import upgrade_rig
from fakes import FakeClock, FakeDevice

from cocbot import upgrade_menu_screens as screens
from cocbot.geometry import Point
from cocbot.handlers import build_registry
from cocbot.state import GameState, Screen
from cocbot.supervisor import _TRANSIENT_SCREENS, _UNATTENDED_SCREENS, TickContext, handle_unknown
from cocbot.upgrade_menu_close import CLOSERS, StrayCloser
from cocbot.upgrade_menu_screens import (
    builder_face,
    find_placement,
    menu_counter_layout,
    menu_x,
    read_hud,
    th_blocked_x,
)

NEW_SCREENS = (Screen.PLACEMENT, Screen.TH_BLOCKED)


def classify(frame):
    return frames.shipped_classifier().classify(frame).screen


# -- classification --------------------------------------------------------------------


@pytest.mark.parametrize("name", rig.POSITIVES)
def test_every_menu_crop_stays_the_menu(name):
    assert classify(mf.menu_frame(name)) is Screen.BUILDER_MENU
    assert find_placement(mf.menu_frame(name)) is None
    assert th_blocked_x(mf.menu_frame(name)) is None


@pytest.mark.parametrize("name", rig.NEGATIVES)
def test_no_negative_crop_is_a_new_screen(name):
    # The e10 panel alone is the dimmed menu: without the popup's left part it is nothing.
    assert classify(rig.panel(name)) not in NEW_SCREENS


@pytest.mark.parametrize(
    "frame",
    [
        frames.village_frame(),
        frames.dialog_frame(),
        frames.popup_frame(),
        frames.loading_frame(),
        frames.army_window_frame(),
        mf.village(),
        mf.placement_frame(cancelled=True),
    ],
    ids=["village", "dialog", "popup", "loading", "army", "face", "cancelled"],
)
def test_the_other_screens_are_no_new_screen(frame):
    assert classify(frame) not in NEW_SCREENS
    assert find_placement(frame) is None
    assert th_blocked_x(frame) is None


@pytest.mark.parametrize("shift", [Point(0, 0), Point(-250, 120), Point(300, 200)])
def test_a_placement_is_recognised_wherever_the_game_put_it(shift):
    frame = mf.placement_frame(shift)
    assert classify(frame) is Screen.PLACEMENT
    placement = find_placement(frame)
    assert placement is not None
    assert placement.cancel == Point(mf.PLACE_CANCEL.x + shift.x, mf.PLACE_CANCEL.y + shift.y)
    assert placement.confirm == Point(mf.PLACE_CONFIRM.x + shift.x, mf.PLACE_CONFIRM.y + shift.y)


def test_a_dimmed_placement_is_none():
    frame = mf.placement_frame(dim=0.5)
    assert classify(frame) is not Screen.PLACEMENT
    assert find_placement(frame) is None


def test_a_grey_check_is_no_confirm_and_only_because_of_its_colour(monkeypatch):
    frame = mf.placement_frame()
    box = frame[221:266, 533:579]
    frame[221:266, 533:579] = box.mean(axis=2, keepdims=True).astype(np.uint8)
    # The template alone may still accept a grey copy: the colour check refuses it.
    monkeypatch.setattr(screens, "LOCATE_MAX_DIFF", 255.0)
    monkeypatch.setattr(screens, "LOCATE_MIN_SCORE", 0.0)
    placement = find_placement(frame)
    assert placement is not None and placement.confirm is None
    monkeypatch.setattr(screens, "PLACE_GREEN_MIN_SHARE", 0.0)
    assert find_placement(frame).confirm == mf.PLACE_CONFIRM


def test_a_check_away_from_the_x_is_no_confirm():
    frame = mf.placement_frame()
    check = frame[221:266, 533:579].copy()
    frame[221:266, 533:579] = frame[100:145, 100:146]
    frame[221:266, 553:599] = check  # 20 px too far right
    placement = find_placement(frame)
    assert placement is not None
    assert placement.cancel == mf.PLACE_CANCEL and placement.confirm is None


def test_the_town_hall_popup_is_its_own_screen():
    frame = mf.th_blocked_frame()
    assert classify(frame) is Screen.TH_BLOCKED
    assert th_blocked_x(frame) == mf.TH_X
    assert menu_x(frame) is None


def test_the_english_placement_with_a_grey_check_offers_only_its_cancel():
    # e12: "Squad Barracks" placed where it does not fit; the check is grey.
    frame = mf.village()
    frames.put(frame, frames.data("menu/place_e12_grey.png"), Point(480, 200))
    assert classify(frame) is Screen.PLACEMENT
    placement = find_placement(frame)
    assert placement is not None
    assert (placement.cancel, placement.confirm) == (Point(548, 264), None)


def test_the_popup_x_needs_the_title():
    frame = mf.th_blocked_frame()
    frame[75:120, 300:900] = (60, 60, 60)
    assert th_blocked_x(frame) is None
    assert classify(frame) is not Screen.TH_BLOCKED


def test_the_menu_x_and_the_builder_face():
    assert menu_x(mf.menu_frame()) == mf.MENU_X
    assert builder_face(mf.village()) == Point(1100, 585)
    assert builder_face(frames.village_frame()) is None
    assert builder_face(mf.menu_frame()) is None
    assert builder_face(mf.village(dim=0.5)) is None


def test_the_new_screens_must_not_last():
    for screen in NEW_SCREENS:
        assert screen in _TRANSIENT_SCREENS
        assert screen not in _UNATTENDED_SCREENS
    assert Screen.BUILDER_MENU in _UNATTENDED_SCREENS


# -- the HUD -----------------------------------------------------------------------------


@pytest.mark.parametrize("hud", sorted(mf.HUD_VALUES))
def test_the_counters_of_the_open_menu(hud):
    layout = frames.shipped_layout().counters
    frame = mf.menu_frame(hud=hud)
    values = read_hud(frame, layout, Screen.BUILDER_MENU)
    assert {name: values[name] for name in mf.HUD_VALUES[hud]} == mf.HUD_VALUES[hud]
    # The village layout reads nothing there, and nothing reads them on another screen.
    assert set(read_hud(frame, layout, Screen.VILLAGE).values()) == {None}
    assert set(read_hud(frame, layout, Screen.UPGRADE_DIALOG).values()) == {None}


def test_the_village_counters_in_both_layouts():
    layout = frames.shipped_layout().counters
    frame = frames.village_frame()
    village = read_hud(frame, layout, Screen.VILLAGE)
    assert village == {k: v for k, v in frames.DEFAULT_VALUES.items()}
    assert read_hud(mf.placement_frame(), layout, Screen.PLACEMENT)["gold"] == 5374895
    assert set(read_hud(frame, layout, Screen.BUILDER_MENU).values()) == {None}


def test_the_menu_layout_moves_every_counter_by_396():
    layout = frames.shipped_layout().counters
    moved = menu_counter_layout(layout)
    for old, new in zip(layout.specs, moved.specs, strict=True):
        assert new.region.x == old.region.x - 396 and new.region.y == old.region.y
        assert new.icon_probe.x == old.icon_probe.x - 396
        assert new.region.x + new.region.w <= 808


# -- the stray closers -------------------------------------------------------------------


def _ctx(device, frame):
    classification = frames.shipped_classifier().classify(frame)
    return TickContext(device, None, GameState(), frame, classification, 0.0)


def _taps(device):
    return [action[1] for action in device.actions if action[0] == "tap"]


@pytest.mark.parametrize(
    ("frame", "point"),
    [
        (mf.menu_frame(), mf.MENU_X),
        (mf.th_blocked_frame(), mf.TH_X),
        (mf.placement_frame(), mf.PLACE_CANCEL),
        (mf.placement_frame(Point(-250, 120)), Point(216, 363)),
    ],
    ids=["menu", "th_blocked", "placement", "placement_moved"],
)
def test_a_closer_taps_only_its_x_and_only_once(frame, point):
    closer = StrayCloser(frames.shipped_classifier(), FakeClock())
    device = FakeDevice([frame], frames.SIZE)
    closer.handle(_ctx(device, frame))
    assert _taps(device) == [point]
    assert not any(action[0] in ("swipe", "wheel") for action in device.actions)
    closer.handle(_ctx(device, frame))
    assert _taps(device) == [point]


def test_the_closers_never_tap_okay_or_the_check():
    closer = StrayCloser(frames.shipped_classifier(), FakeClock())
    for frame in (mf.th_blocked_frame(), mf.placement_frame()):
        device = FakeDevice([frame], frames.SIZE)
        closer.handle(_ctx(device, frame))
        assert mf.TH_OKAY not in _taps(device) and mf.PLACE_CONFIRM not in _taps(device)


def test_a_closer_sends_nothing_when_the_screen_changes_under_it():
    closer = StrayCloser(frames.shipped_classifier(), FakeClock())
    frame = mf.th_blocked_frame()
    device = FakeDevice([frame, frames.village_frame()], frames.SIZE)
    closer.handle(_ctx(device, frame))
    assert _taps(device) == []
    # Nothing was sent: a later tick may still close it.
    device = FakeDevice([frame], frames.SIZE)
    closer.handle(_ctx(device, frame))
    assert _taps(device) == [mf.TH_X]


def test_a_closer_ignores_other_screens():
    closer = StrayCloser(frames.shipped_classifier(), FakeClock())
    frame = frames.village_frame()
    device = FakeDevice([frame], frames.SIZE)
    closer.handle(_ctx(device, frame))
    assert device.actions == []


def test_the_closers_are_registered_only_when_given(window_config):
    classifier = frames.shipped_classifier()
    registry = build_registry(window_config, classifier, sleep=lambda _: None)
    for screen in CLOSERS:
        assert registry.get(screen) is handle_unknown
    closer = StrayCloser(classifier, FakeClock())
    registry = build_registry(
        window_config, classifier, sleep=lambda _: None, closers=closer.handlers()
    )
    for screen in CLOSERS:
        assert registry.get(screen) == closer.handle


# -- the dialogs opened from the menu and the builders ------------------------------------


@pytest.mark.parametrize(
    ("lower", "title"),
    [("dialog_lower_e05", "title_e05"), ("dialog_lower_e03", "title_e03")],
)
def test_the_hero_and_the_building_dialog_are_upgrade_dialogs(lower, title):
    # The titles of the English captures: the king (e05) and the archer tower (e03).
    assert classify(upgrade_rig.dialog(lower=lower, title=title)) is Screen.UPGRADE_DIALOG


def test_the_builders_are_read_in_the_layout_of_each_screen():
    assert screens.read_builders(mf.village(), Screen.VILLAGE) == (5, 5)
    assert screens.read_builders(mf.menu_frame(), Screen.BUILDER_MENU) == (4, 5)
    assert screens.read_builders(mf.menu_frame(), Screen.VILLAGE) is None
    assert screens.read_builders(mf.village(), Screen.UPGRADE_DIALOG) is None
