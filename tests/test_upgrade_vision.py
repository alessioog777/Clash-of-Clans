"""The checks of ``cocbot upgrade`` on crops of the recorded exploration (no names)."""

import frames
import numpy as np
import pytest
import upgrade_rig as rig

from cocbot.errors import VisionError
from cocbot.geometry import Point, Region
from cocbot.glyphs import read_fraction, read_green_number
from cocbot.state import Screen
from cocbot.upgrade_layout import BUILDER_STRIP, PRICE_STRIP
from cocbot.upgrade_view import VIEW_SAME_PX, VIEW_SCALES, ViewFit, is_grass, view_fit
from cocbot.upgrade_vision import (
    BANNER_MIN_SCORE,
    body_color,
    dialog_verdict,
    eligible_button,
    find_bar_buttons,
    hall_required,
    selection,
    wall_banner,
)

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
    ("lower", "price"),
    [
        ("dialog_lower_e08", 250_000),
        ("dialog_lower_e03", 650_000),
        # A narrow "1" and a price as wide as seven digits.
        ("dialog_lower_d_prince", 21_000),
        ("dialog_lower_d_warden", 3_700_000),
    ],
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


def _fit(frame):
    return view_fit(frame, rig.shipped_upgrade_layout().view_probes)


@pytest.mark.parametrize(
    ("view", "scale", "dx", "dy"),
    [
        # The reference view, a view zoomed out after a reload, the default view.
        ("zo2", 1.0, 0.0, 0.0),
        ("zr", 1.045, 0.3, 27.0),
        ("s5x01", 1.025, 0.2, 27.0),
    ],
)
def test_the_view_probes_find_the_village_at_its_scale_and_offset(view, scale, dx, dy):
    fit = _fit(rig.home(view=view))
    assert fit.ok
    assert fit.scale == scale
    assert (round(fit.dx, 1), round(fit.dy, 1)) == (dx, dy)
    assert fit.score >= 0.8


def test_the_mapped_points_of_the_default_view_are_the_ones_measured_there():
    # Measured on s5x_01 by hand before the zoom-out: wall 763,250, grass 950,448.
    fit = _fit(rig.home(view="s5x01"))
    assert fit.map(rig.WALL_POINT) == Point(763, 250)
    assert fit.map(rig.DESELECT_POINT) == Point(950, 448)


def test_a_panned_view_is_found_with_its_offset():
    frame = frames.village_frame()
    frames.put(frame, frames.data("upgrade/view_left_zo2.png"), Point(155, 363))
    frames.put(frame, frames.data("upgrade/view_right_zo2.png"), Point(865, 345))
    fit = _fit(frame)
    assert (fit.ok, fit.scale, round(fit.dx), round(fit.dy)) == (True, 1.0, 20, -15)
    assert fit.map(rig.WALL_POINT) == Point(779, 211)


def test_a_zoomed_in_or_empty_view_is_not_found():
    for frame in (rig.home(view="zin1"), rig.zoomed(3), blank()):
        fit = _fit(frame)
        assert (fit.ok, fit.reason) == (False, "the view is not the zoomed-out village")


def test_probes_of_two_different_scales_are_not_one_view():
    # The left scenery of the reference view, the right one of the default view.
    frame = rig.home(view="zo2")
    frames.put(frame, frames.data("upgrade/view_right_s5x01.png"), rig.VIEW_RIGHT_AT)
    assert not _fit(frame).ok


def test_one_view_on_two_looks_is_the_same_view():
    first, second = _fit(rig.home(view="zr")), _fit(rig.home(view="zr", seed=3))
    assert first.same_view(second, rig.WALL_POINT)
    assert not first.same_view(_fit(rig.home(view="zo2")), rig.WALL_POINT)
    assert not first.same_view(ViewFit(False), rig.WALL_POINT)
    assert VIEW_SCALES == (0.97, 1.08)


def test_neighbouring_scale_steps_of_one_view_are_the_same_view():
    # Measured on the zr crops: 1.045 (score 0.863) and 1.050 (0.843) both pass.
    a = ViewFit(True, "", 1.045, 0.25, 27.045, 0.863)
    b = ViewFit(True, "", 1.05, 0.0, 26.05, 0.843)
    for point, mapped in ((rig.WALL_POINT, (766, 248)), (rig.DESELECT_POINT, (957, 450))):
        assert a.map(point) == Point(*mapped)
        assert a.same_view(b, point) and b.same_view(a, point)
    assert b.map(rig.WALL_POINT) == Point(767, 247)
    # Three pixels apart is another view.
    c = ViewFit(True, "", 1.045, 3.25, 27.045, 0.863)
    assert not a.same_view(c, rig.WALL_POINT)
    assert VIEW_SAME_PX == 2


def test_the_wall_banner_is_seen_on_a_wall_bar_only():
    assert wall_banner(rig.selected()).ok
    assert wall_banner(rig.selected(view="zr")).ok
    assert not wall_banner(rig.home()).ok
    assert not wall_banner(rig.selected(bar="bar_s5x18")).ok


def test_the_live_level_12_wall_bar_is_a_wall():
    # Recorded live (level 12, the buttons "Reihe wählen" and "Mehr verbessern"), its
    # banner covered with the English one as the rig does.
    frame = rig.put_bar(rig.home(), "bar_live12", Point(280, 515))
    assert wall_banner(frame).ok
    assert selection(frame) == "wall"


def test_the_wall_banner_over_other_map_is_seen():
    # The letters alone decide: other map behind them changes nothing.
    noisy = rig.home(seed=7)
    rig.put_bar(noisy, "bar_s5x10", Point(280, 515))
    assert wall_banner(noisy).ok
    assert selection(noisy) == "wall"


@pytest.mark.parametrize("banner", ["banner_e04_tower", "banner_e06_hall"])
def test_the_banner_of_another_building_is_no_wall(banner):
    # Captured: "Archer Tower (Level 14)" (e04) and "Hero Hall (Level 6)" (e06); "Hall (Lev"
    # is the closest any banner came to "Wall (Lev" (0.776).
    for seed in (0, 7):
        frame = rig.home(seed=seed)
        frames.put(frame, frames.data(f"upgrade/{banner}.png"), Point(300, 514))
        verdict = wall_banner(frame)
        assert not verdict.ok
        assert verdict.score < BANNER_MIN_SCORE
        assert selection(frame) != "wall"


def test_a_banner_without_its_letters_is_no_wall():
    frame = rig.selected()
    band = frame[512:562, 200:1000]
    band[band.astype(int).sum(axis=2) > 600] = (40, 90, 40)
    assert not wall_banner(frame).ok


def test_the_bar_of_a_wall_has_exactly_one_eligible_gold_button():
    buttons = find_bar_buttons(rig.selected())
    assert [(b.bg, b.icon, b.price_red) for b in buttons] == [
        ("beige", "coin", False),
        ("beige", "drop", False),
        ("blue", None, False),
    ]
    choice, why = eligible_button(rig.selected(), "gold")
    assert why == ""
    assert choice.centre == rig.GOLD_BUTTON
    assert body_color(rig.selected(), choice.centre) == "beige"


def test_the_bar_of_a_wall_selected_on_the_zoomed_out_village_is_the_same():
    # Recorded live after a reload, the village zoomed out (scale 1.045): bar and banner
    # are drawn at the size of the default zoom, at the same place.
    frame = rig.home(view="zr")
    rig.put_bar(frame, "bar_zr", Point(280, 515))
    assert wall_banner(frame).ok
    choice, why = eligible_button(frame, "gold")
    assert (choice.centre, why) == (rig.GOLD_BUTTON, "")
    assert _fit(frame).ok


def test_a_blue_button_is_never_the_choice():
    frame = rig.selected()
    centre = find_bar_buttons(frame)[2].centre
    assert body_color(frame, centre) == "blue"


def test_a_gem_in_the_bar_blocks_the_button():
    frame = rig.selected()
    frames.put(frame, frames.template("upgrade/gem_button.png"), Point(400, 600))
    choice, why = eligible_button(frame, "gold")
    assert choice is None
    assert "gem" in why


def test_a_red_price_is_not_eligible():
    frame = rig.selected()
    frame[555:580, 600:640] = (40, 40, 220)
    assert eligible_button(frame, "gold") == (None, "0 beige gold buttons with a white price")


def test_the_deselect_point_is_grass_only_on_grass():
    assert is_grass(rig.home(), rig.DESELECT_POINT).ok
    assert is_grass(rig.home(view="zr"), Point(957, 450)).ok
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


def test_dark_elixir_never_pays_for_a_wall():
    verdict = dialog_verdict(rig.dialog(), "dark_elixir", cost_cap=CAP, storage=rig.CAPACITY)
    assert verdict.reason == "resource"


def test_the_gold_dialog_is_no_elixir_dialog():
    verdict = dialog_verdict(rig.dialog(), "elixir", cost_cap=CAP, storage=rig.CAPACITY)
    assert (verdict.ok, verdict.reason) == (False, "confirm_icon")


def test_the_dialog_of_another_building_fails_on_the_title():
    frame = rig.dialog(lower="dialog_lower_e03", title="title_e03")
    assert dialog_verdict(frame, "gold", cost_cap=CAP, storage=rig.CAPACITY).reason == "title"


def test_a_dialog_with_build_time_and_a_magic_item_confirm_is_refused():
    frame = rig.dialog(lower="dialog_lower_e03")
    verdict = dialog_verdict(frame, "gold", cost_cap=CAP, storage=rig.CAPACITY)
    assert not verdict.ok
    assert verdict.reason == "time"


def test_a_blue_confirm_beside_the_green_one_is_refused():
    frame = rig.dialog()
    lower = frames.data("upgrade/dialog_lower_e03.png")
    # The blue "Hammer of Building" confirm of e03, at its place in the e08 dialog.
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
    assert reason in ("confirm_icon", "price_unreadable")


# -- the classifier ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "frame",
    [rig.dialog(), rig.dialog(lower="dialog_lower_e03", title="title_e03")],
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


def test_the_view_probes_on_the_recorded_frames_when_the_captures_are_there():
    """Local only: the zoom captures of 2026-12-17 are full frames with names."""
    expected = {
        "20261217-012430_zo2": 1.0,
        "20261217-013346_zr_p1_m2": 1.045,
        "20261216-234437_s5x_01_after_reload": 1.025,
        "20261217-012323_zo": 1.075,
        "20261217-012349_zin1": None,
        "20261217-012402_zin3": None,
    }
    found = {name: frames.REPO_ROOT / "captures" / f"{name}.png" for name in expected}
    if not all(path.exists() for path in found.values()):
        pytest.skip("the zoom captures are not on this machine")
    for name, path in found.items():
        fit = _fit(frames.cv2.imread(str(path)))
        assert (fit.scale if fit.ok else None) == expected[name], name


def test_the_dialog_of_a_wall_at_its_town_halls_last_level_is_recognised():
    # Live 17.12.: the red hint box (town hall level 13 needed), grey confirm. The check
    # is by colour only: the pre-made English lower and the German one with its texts
    # covered by the rig are both recognised.
    assert hall_required(rig.dialog(lower="dialog_lower_hall13_en"))
    assert hall_required(rig.dialog(lower="dialog_lower_hall13"))
    assert not hall_required(rig.dialog())
    assert not hall_required(rig.dialog(lower="dialog_lower_e03", title="title_e03"))
    verdict = dialog_verdict(
        rig.dialog(lower="dialog_lower_hall13_en"), "gold", cost_cap=CAP, storage=rig.CAPACITY
    )
    assert not verdict.ok
