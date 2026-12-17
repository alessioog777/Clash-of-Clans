"""The checks of ``cocbot upgrade`` on crops of the recorded exploration (no names)."""

import frames
import numpy as np
import pytest
import upgrade_rig as rig

from cocbot.errors import VisionError
from cocbot.geometry import Point, Region
from cocbot.glyphs import read_fraction, read_green_number
from cocbot.state import Screen
from cocbot.upgrade_layout import BUILDER_STRIP, PRICE_STRIP, load_layout
from cocbot.upgrade_vision import (
    body_color,
    dialog_verdict,
    eligible_button,
    find_bar_buttons,
    is_grass,
    view_ok,
    wall_banner,
)
from cocbot.vision import TEMPLATES_DIR

CAP = 1_500_000


def blank():
    return np.full((750, 1200, 3), 50, np.uint8)


# -- glyphs ------------------------------------------------------------------------------


def test_the_builder_counter_reads_five_of_five():
    assert read_fraction(rig.home(), BUILDER_STRIP) == (5, 5)


@pytest.mark.parametrize("fill", [0, 50, 255])
def test_a_plain_builder_strip_reads_nothing(fill):
    assert read_fraction(np.full((750, 1200, 3), fill, np.uint8), BUILDER_STRIP) is None


def test_a_builder_strip_with_its_digits_shifted_apart_reads_nothing():
    frame = rig.home()
    strip = frame[594:620, 1072:1124].copy()
    frame[594:620, 1072:1124] = 0
    frame[594:620, 1072:1098] = strip[:, :26]
    frame[594:620, 1104:1124] = strip[:, 26:46]
    assert read_fraction(frame, BUILDER_STRIP) is None


@pytest.mark.parametrize(
    ("lower", "price"), [("dialog_lower_s5x12", 250_000), ("dialog_lower_s5x17", 650_000)]
)
def test_the_green_price_of_the_confirm_is_read(lower, price):
    assert read_green_number(rig.dialog(lower=lower), PRICE_STRIP) == price


def test_a_red_or_missing_price_reads_nothing():
    frame = rig.dialog()
    strip = frame[638:664, 790:910]
    green = (strip[:, :, 1] > 150) & (strip[:, :, 2] < 120)
    strip[green] = (40, 40, 230)
    assert read_green_number(frame, PRICE_STRIP) is None
    assert read_green_number(blank(), PRICE_STRIP) is None


def test_glyphs_refuse_a_wrong_frame():
    with pytest.raises(VisionError):
        read_fraction(np.zeros((10, 10), np.uint8), BUILDER_STRIP)


# -- the village and the bar -------------------------------------------------------------


def test_the_view_probe_matches_the_default_zoom_only():
    probe = _probe()
    for name in ("probe_s5x01", "probe_s5x08", "probe_s5x15"):
        frame = blank()
        frames.put(frame, frames.data(f"upgrade/{name}.png"), Point(187, 477))
        assert view_ok(frame, probe).ok, name
    frame = blank()
    # s5x_21 was taken after the camera moved: the probe must not match.
    frames.put(frame, frames.data("upgrade/probe_s5x21.png"), Point(187, 477))
    assert not view_ok(frame, probe).ok
    assert not view_ok(blank(), probe).ok


def _probe():
    layout = frames.shipped_layout()
    path = frames.REPO_ROOT / "config" / "upgrade.toml"
    loaded = load_layout(path, TEMPLATES_DIR, layout.collect.safe_region, layout.collect.exclusions)
    return loaded.view_probe


def test_the_wall_banner_is_seen_on_a_wall_bar_only():
    assert wall_banner(rig.selected()).ok
    assert not wall_banner(rig.home()).ok
    assert not wall_banner(rig.selected(bar="bar_s5x18")).ok


def test_the_bar_of_a_wall_has_exactly_one_eligible_gold_button():
    buttons = find_bar_buttons(rig.selected())
    assert [(b.bg, b.icon, b.price_red) for b in buttons] == [
        ("beige", "coin", False),
        ("beige", "drop", False),
        ("blue", None, False),
    ]
    choice, why = eligible_button(rig.selected())
    assert why == ""
    assert choice.centre == rig.GOLD_BUTTON
    assert body_color(rig.selected(), choice.centre) == "beige"


def test_a_blue_button_is_never_the_choice():
    frame = rig.selected()
    centre = find_bar_buttons(frame)[2].centre
    assert body_color(frame, centre) == "blue"


def test_a_gem_in_the_bar_blocks_the_button():
    frame = rig.selected()
    frames.put(frame, frames.template("upgrade/gem_button.png"), Point(400, 600))
    choice, why = eligible_button(frame)
    assert choice is None
    assert "gem" in why


def test_a_red_price_is_not_eligible():
    frame = rig.selected()
    frame[555:580, 600:640] = (40, 40, 220)
    assert eligible_button(frame) == (None, "0 beige gold buttons with a white price")


def test_the_deselect_point_is_grass_only_on_grass():
    assert is_grass(rig.home(), rig.DESELECT_POINT).ok
    assert not is_grass(rig.selected(), Point(652, 603)).ok
    assert not is_grass(blank(), rig.DESELECT_POINT).ok
    assert not is_grass(rig.home(), Point(5, 5)).ok


# -- the dialog --------------------------------------------------------------------------


def test_the_wall_dialog_passes_every_check_and_shows_its_price():
    verdict = dialog_verdict(rig.dialog(), "gold", cost_cap=CAP, storage=rig.CAPACITY)
    assert (verdict.ok, verdict.price) == (True, rig.PRICE)


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"cost_cap": rig.PRICE - 1, "storage": rig.CAPACITY}, "price_over_cap"),
        ({"cost_cap": CAP, "storage": rig.PRICE - 1}, "price_over_storage"),
        ({"cost_cap": CAP, "storage": None}, "price_over_storage"),
    ],
)
def test_a_price_over_the_cap_or_the_storage_is_refused(kwargs, reason):
    verdict = dialog_verdict(rig.dialog(), "gold", **kwargs)
    assert (verdict.ok, verdict.reason) == (False, reason)


def test_elixir_is_not_supported():
    verdict = dialog_verdict(rig.dialog(), "elixir", cost_cap=CAP, storage=rig.CAPACITY)
    assert verdict.reason == "resource"


def test_the_dialog_of_another_building_fails_on_the_title():
    frame = rig.dialog(lower="dialog_lower_s5x17", title="title_s5x17")
    assert dialog_verdict(frame, "gold", cost_cap=CAP, storage=rig.CAPACITY).reason == "title"


def test_a_dialog_with_build_time_and_a_magic_item_confirm_is_refused():
    frame = rig.dialog(lower="dialog_lower_s5x17")
    verdict = dialog_verdict(frame, "gold", cost_cap=CAP, storage=rig.CAPACITY)
    assert not verdict.ok
    assert verdict.reason == "time"


def test_a_blue_confirm_beside_the_green_one_is_refused():
    frame = rig.dialog()
    lower = frames.data("upgrade/dialog_lower_s5x17.png")
    # The blue "Hammer des Bauens" confirm of s5x_17, at its place in the s5x_12 dialog.
    frame[605:700, 558:753] = lower[100:195, 3:198]
    verdict = dialog_verdict(frame, "gold", cost_cap=CAP, storage=rig.CAPACITY)
    assert verdict.reason == "blue_confirm"


def test_a_gem_in_the_dialog_is_refused():
    frame = rig.dialog()
    frames.put(frame, frames.template("upgrade/gem_button.png"), Point(600, 640))
    assert dialog_verdict(frame, "gold", cost_cap=CAP, storage=rig.CAPACITY).reason == "gem"


def test_a_missing_coin_is_refused():
    frame = rig.dialog()
    frame[640:691, 925:971] = (60, 200, 90)
    reason = dialog_verdict(frame, "gold", cost_cap=CAP, storage=rig.CAPACITY).reason
    assert reason in ("confirm_coin", "price_unreadable")


# -- the classifier ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "frame",
    [rig.dialog(), rig.dialog(lower="dialog_lower_s5x17", title="title_s5x17")],
    ids=["wall", "archer_tower"],
)
def test_an_upgrade_dialog_is_classified_as_such(frame):
    assert frames.shipped_classifier().classify(frame).screen is Screen.UPGRADE_DIALOG


@pytest.mark.parametrize("frame", [rig.home(), rig.selected()], ids=["home", "selected"])
def test_the_village_with_or_without_a_selection_stays_the_village(frame):
    assert frames.shipped_classifier().classify(frame).screen is Screen.VILLAGE


def test_the_dialog_without_its_close_button_is_not_an_upgrade_dialog():
    frame = rig.dialog()
    frame[22:94, 1075:1147] = (60, 60, 60)
    assert frames.shipped_classifier().classify(frame).screen is not Screen.UPGRADE_DIALOG


def test_regions_used_by_the_checks_fit_the_frame():
    for region in (BUILDER_STRIP, PRICE_STRIP):
        assert isinstance(region, Region)
        assert region.x + region.w <= 1200 and region.y + region.h <= 750


def test_the_recorded_dialogs_are_classified_when_the_captures_are_there():
    """Local only: ``captures/`` is never committed (full frames with names)."""
    found = sorted((frames.REPO_ROOT / "captures").glob("*_s5x_1[27]_*.png"))
    if len(found) != 2:
        pytest.skip("the exploration captures are not on this machine")
    for path in found:
        frame = frames.cv2.imread(str(path))
        assert frames.shipped_classifier().classify(frame).screen is Screen.UPGRADE_DIALOG
