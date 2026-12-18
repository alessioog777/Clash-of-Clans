"""Priorities, colour anchors, template alternatives, max_diff, tap points, frame_size and
the screen definitions that ship in config/screens.toml."""

import frames
import numpy as np
import pytest
from fakes import make_frame, paste, png_bytes, textured_patch

from cocbot.errors import VisionError
from cocbot.geometry import Point, Region, Size
from cocbot.state import Screen
from cocbot.vision import (
    Anchor,
    ScreenClassifier,
    ScreenDefinition,
    anchor_score,
    color_fraction,
    load_screens,
    template_from_array,
)

SIZE = Size(1280, 720)
AT = Point(60, 620)
REGION = Region(20, 590, 150, 120)
BOX = Region(400, 300, 100, 50)
DARK = (30, 28, 25)


@pytest.fixture
def background():
    return make_frame(SIZE, seed=11)


@pytest.fixture
def icon():
    return textured_patch(60, 40, seed=1)


def village(icon, **kwargs) -> ScreenDefinition:
    anchor = Anchor("icon", template_from_array("icon", icon), REGION, 0.9)
    return ScreenDefinition(Screen.VILLAGE, (anchor,), **kwargs)


def dialog(screen=Screen.DISCONNECTED, **kwargs) -> ScreenDefinition:
    anchor = Anchor("box", None, BOX, 0.98, color=DARK)
    return ScreenDefinition(screen, (anchor,), **kwargs)


def with_box(frame, color=DARK):
    result = frame.copy()
    result[BOX.y : BOX.y + BOX.h, BOX.x : BOX.x + BOX.w] = color
    return result


def test_the_higher_priority_wins_over_a_perfect_match_below(background, icon):
    frame = with_box(paste(background, icon, AT))
    classifier = ScreenClassifier([village(icon), dialog(priority=20, tap=Point(410, 320))])
    result = classifier.classify(frame)
    assert all(detail.matched for detail in result.details)
    assert result.screen is Screen.DISCONNECTED
    assert result.tap == Point(410, 320)
    # Without the dialog the village is reported, and it has no tap point.
    result = classifier.classify(paste(background, icon, AT))
    assert (result.screen, result.tap) == (Screen.VILLAGE, None)


def test_equal_priorities_stay_ambiguous(background, icon):
    frame = with_box(paste(background, icon, AT))
    for priority in (0, 7):
        classifier = ScreenClassifier([village(icon, priority=priority), dialog(priority=priority)])
        result = classifier.classify(frame)
        assert (result.screen, result.tap) == (Screen.UNKNOWN, None)


def test_the_most_specific_of_three_levels_wins(background, icon):
    frame = with_box(paste(background, icon, AT))
    definitions = [
        village(icon),
        dialog(Screen.SYSTEM_DIALOG, priority=10),
        dialog(Screen.DISCONNECTED, priority=20),
    ]
    assert ScreenClassifier(definitions).classify(frame).screen is Screen.DISCONNECTED
    assert ScreenClassifier(definitions[:2]).classify(frame).screen is Screen.SYSTEM_DIALOG


def test_colour_anchor_score_is_the_share_of_matching_pixels(background):
    frame = with_box(background)
    assert color_fraction(frame, BOX, DARK, 0) == 1.0
    frame[BOX.y : BOX.y + 5, BOX.x : BOX.x + BOX.w] = (200, 200, 200)  # 10 % of the box
    assert color_fraction(frame, BOX, DARK, 6) == pytest.approx(0.9)
    anchor = Anchor("box", None, BOX, 0.98, color=DARK)
    assert anchor_score(frame, anchor) == pytest.approx(0.9)
    assert ScreenClassifier([dialog()]).classify(frame).screen is Screen.UNKNOWN


def test_colour_tolerance_is_per_channel(background):
    near = with_box(background, (36, 22, 25))
    assert color_fraction(near, BOX, DARK, 6) == 1.0
    assert color_fraction(near, BOX, DARK, 5) == 0.0
    assert color_fraction(with_box(background, (37, 28, 25)), BOX, DARK, 6) == 0.0
    with pytest.raises(VisionError, match="outside"):
        color_fraction(background, Region(1200, 700, 100, 50), DARK, 6)


def test_an_anchor_without_template_and_colour_is_an_error(background):
    with pytest.raises(VisionError, match="neither"):
        anchor_score(background, Anchor("empty", None, BOX, 0.9))


def test_the_best_template_alternative_counts(background, icon):
    other = textured_patch(60, 40, seed=2)
    first, second = template_from_array("de", other), template_from_array("en", icon)
    frame = paste(background, icon, AT)
    assert anchor_score(frame, Anchor("title", first, REGION, 0.9)) < 0.5
    both = Anchor("title", first, REGION, 0.9, alternatives=(second,))
    assert anchor_score(frame, both) > 0.99
    assert anchor_score(paste(background, other, AT), both) > 0.99


def test_max_diff_rejects_a_dimmed_copy(background, icon):
    dimmed = (icon.astype(np.float32) * 0.6).astype(np.uint8)
    frame = paste(background, dimmed, AT)
    template = template_from_array("icon", icon)
    assert anchor_score(frame, Anchor("icon", template, REGION, 0.9)) > 0.95
    assert anchor_score(frame, Anchor("icon", template, REGION, 0.9, max_diff=10)) == 0.0
    exact = paste(background, icon, AT)
    assert anchor_score(exact, Anchor("icon", template, REGION, 0.9, max_diff=10)) > 0.99


# --- load_screens -------------------------------------------------------------------------

LAYOUT = """
frame_size = [1280, 720]

[[screen]]
id = "village"
  [[screen.anchor]]
  name = "icon"
  template = "icon.png"
  region = [20, 590, 150, 120]
  max_diff = 10

[[screen]]
id = "disconnected"
priority = 20
tap = [410, 320]
  [[screen.anchor]]
  name = "box"
  color = [30, 28, 25]
  region = [400, 300, 100, 50]
  threshold = 0.98
  tolerance = 4
  [[screen.anchor]]
  name = "title"
  template = ["title_de.png", "title_en.png"]
  region = [400, 200, 100, 60]
"""


@pytest.fixture
def templates(tmp_path, icon):
    base = tmp_path / "templates"
    base.mkdir()
    (base / "icon.png").write_bytes(png_bytes(icon))
    (base / "title_de.png").write_bytes(png_bytes(textured_patch(50, 20, seed=3)))
    (base / "title_en.png").write_bytes(png_bytes(textured_patch(56, 20, seed=4)))
    return base


def load(tmp_path, templates, config, text):
    path = tmp_path / "screens.toml"
    path.write_text(text, encoding="utf-8")
    return load_screens(path, templates, config.vision, config.size)


def test_the_new_keys_are_loaded(tmp_path, templates, config):
    village_def, dialog_def = load(tmp_path, templates, config, LAYOUT)
    assert (village_def.priority, village_def.tap) == (0, None)
    assert village_def.anchors[0].max_diff == 10.0
    assert village_def.anchors[0].alternatives == ()
    assert (dialog_def.priority, dialog_def.tap) == (20, Point(410, 320))
    box, title = dialog_def.anchors
    assert (box.template, box.color, box.tolerance, box.threshold) == (None, DARK, 4, 0.98)
    assert title.template.name == "title_de.png"
    assert [template.name for template in title.alternatives] == ["title_en.png"]
    assert title.max_diff is None


def test_another_frame_size_gives_no_definitions(tmp_path, templates, config, caplog):
    text = LAYOUT.replace("[1280, 720]", "[1200, 750]")
    with caplog.at_level("WARNING", logger="cocbot.vision"):
        assert load(tmp_path, templates, config, text) == []
    assert sum("none is used" in record.getMessage() for record in caplog.records) == 1


@pytest.mark.parametrize(
    ("old", "new", "match"),
    [
        ("frame_size = [1280, 720]\n", "", "frame_size"),
        ("frame_size = [1280, 720]", "frame_size = [1280]", "frame_size"),
        ("frame_size = [1280, 720]", "frame_size = [1280, 0]", "frame_size"),
        ("frame_size = [1280, 720]", 'frame_size = "big"', "frame_size"),
        ("priority = 20", "priority = -1", "priority"),
        ("priority = 20", "priority = 101", "priority"),
        ("priority = 20", "priority = 1.5", "priority"),
        ("priority = 20", "priority = true", "priority"),
        ("tap = [410, 320]", "tap = [410]", "tap"),
        ("tap = [410, 320]", "tap = [410.0, 320]", "tap"),
        ("tap = [410, 320]", "tap = [1280, 320]", "outside"),
        ("tap = [410, 320]", "tap = [410, -1]", "outside"),
        ("max_diff = 10", "max_diff = 0", "max_diff"),
        ("max_diff = 10", "max_diff = 256", "max_diff"),
        ("max_diff = 10", 'max_diff = "low"', "max_diff"),
        ("max_diff = 10", "tolerance = 4", "belongs to a colour anchor"),
        ("tolerance = 4", "max_diff = 4", "belongs to a template anchor"),
        ("tolerance = 4", "tolerance = 65", "tolerance"),
        ("tolerance = 4", "tolerance = -1", "tolerance"),
        ("tolerance = 4", "tolerance = 2.5", "tolerance"),
        ("color = [30, 28, 25]", "color = [30, 28]", "colour"),
        ("color = [30, 28, 25]", "color = [30, 28, 256]", "colour"),
        ("color = [30, 28, 25]", 'color = "black"', "colour"),
        ("color = [30, 28, 25]", 'color = [30, 28, 25]\n  template = "icon.png"', "exactly one"),
        ("  color = [30, 28, 25]\n", "", "exactly one"),
        ('["title_de.png", "title_en.png"]', "[]", "non-empty list"),
        ('["title_de.png", "title_en.png"]', "7", "non-empty list"),
        ('["title_de.png", "title_en.png"]', '["title_de.png", 3]', "relative path"),
        ('["title_de.png", "title_en.png"]', '["title_de.png", "nope.png"]', "cannot read"),
        ("region = [400, 200, 100, 60]", "region = [400, 200, 52, 60]", "larger than its region"),
    ],
)
def test_validation_of_the_new_keys(tmp_path, templates, config, old, new, match):
    assert LAYOUT.count(old) == 1
    with pytest.raises(VisionError, match=match):
        load(tmp_path, templates, config, LAYOUT.replace(old, new))


# --- the shipped definitions ----------------------------------------------------------------


@pytest.fixture(scope="module")
def shipped():
    return frames.shipped_classifier()


@pytest.fixture(scope="module")
def stand_ins():
    """The shipped classifier plus the test-only "disconnected" stand-in (German title):
    the logic of that definition stays tested until an English capture exists."""
    return frames.rig_classifier()


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_shipped_definitions_recognise_the_synthetic_screens(shipped, seed):
    village_result = shipped.classify(frames.village_frame(seed))
    assert (village_result.screen, village_result.tap) == (Screen.VILLAGE, None)
    assert village_result.score > 0.99
    assert shipped.classify(frames.loading_frame(seed)).screen is Screen.LOADING
    # No English capture of the inactivity dialog: a plain dialog, never tapped.
    dialog_result = shipped.classify(frames.dialog_frame(seed))
    assert (dialog_result.screen, dialog_result.tap) == (Screen.SYSTEM_DIALOG, None)
    assert shipped.classify(frames.texture(seed)).screen is Screen.UNKNOWN


def test_the_stand_in_dialog_is_disconnected_with_its_reload_tap(stand_ins):
    result = stand_ins.classify(frames.dialog_frame(2))
    assert (result.screen, result.tap) == (Screen.DISCONNECTED, frames.DIALOG_TAP)


def test_the_dialog_frame_also_matches_the_village_below_it(stand_ins):
    result = stand_ins.classify(frames.dialog_frame(1))
    matched = {detail.screen for detail in result.details if detail.matched}
    assert matched == {Screen.VILLAGE, Screen.SYSTEM_DIALOG, Screen.DISCONNECTED}


def test_a_dialog_with_another_title_is_only_a_system_dialog(stand_ins):
    result = stand_ins.classify(frames.dialog_frame(1, title=False))
    assert (result.screen, result.tap) == (Screen.SYSTEM_DIALOG, None)
    # Other text where the title was: still not the inactivity dialog.
    frame = frames.dialog_frame(1, title=False)
    frames.put(frame, frames.counter_strip("gold_5374895_1")[:, 40:], Point(372, 312))
    assert stand_ins.classify(frame).screen is Screen.SYSTEM_DIALOG


def test_a_second_button_is_not_the_inactivity_dialog(stand_ins):
    frame = frames.dialog_frame(1)
    frame[420:436, 600:700] = (230, 230, 230)
    assert stand_ins.classify(frame).screen is Screen.SYSTEM_DIALOG


def test_a_dimmed_village_is_not_the_village(shipped):
    assert shipped.classify(frames.village_frame(1, dim=0.6)).screen is Screen.UNKNOWN


def test_bubbles_and_counters_do_not_disturb_the_village(shipped):
    placed = [("pos_gold_a", Point(450, 260)), ("pos_elixir_a", Point(700, 400))]
    frame = frames.village_frame(2, bubbles=placed, counters={"gold": "gold_1275991_1"})
    assert shipped.classify(frame).screen is Screen.VILLAGE


def test_the_dialog_tap_point_is_on_the_button_text():
    crop = frames.stand_in("dialog_inactivity_de.png")
    x, y = frames.DIALOG_TAP.x - frames.DIALOG_AT.x, frames.DIALOG_TAP.y - frames.DIALOG_AT.y
    around = crop[y - 6 : y + 7, x - 30 : x + 31]
    # Bright button text around the tap point, dark padding right of the button.
    assert int(around.max()) > 150
    assert int(crop[y - 6 : y + 7, 200:480].max()) < 60


@pytest.mark.parametrize("seed", range(3))
def test_both_splash_arts_are_the_loading_screen(shipped, seed):
    # The logo sits in the upper left corner of one art and in the upper right of another.
    assert shipped.classify(frames.loading_frame(seed)).screen is Screen.LOADING
    right = shipped.classify(frames.loading_frame(seed, right=True))
    assert right.screen is Screen.LOADING
    assert 0.9 <= right.score < 1.0  # the other art renders the shield slightly differently
    assert right.tap is None


def test_the_logo_shield_is_found_anywhere_in_the_upper_third(shipped):
    frame = frames.texture(4)
    frames.put(frame, frames.template("loading/shield.png"), Point(560, 150))
    assert shipped.classify(frame).screen is Screen.LOADING
    low = frames.texture(4)
    frames.put(low, frames.template("loading/shield.png"), Point(560, 400))
    assert shipped.classify(low).screen is Screen.UNKNOWN


@pytest.mark.parametrize("seed", range(3))
def test_a_news_popup_is_recognised_and_tapped_on_its_close_button(shipped, seed):
    result = shipped.classify(frames.popup_frame(seed))
    assert result.screen is Screen.POPUP
    assert result.tap == frames.popup_tap_point() == Point(1009, 126)
    matched = {detail.screen for detail in result.details if detail.matched}
    assert matched == {Screen.POPUP}  # the dimmed village is not the village


def test_the_popup_tap_point_follows_the_close_button(shipped):
    for x_at in (Point(700, 60), Point(1090, 300), Point(880, 140)):
        result = shipped.classify(frames.popup_frame(1, x_at=x_at))
        assert result.screen is Screen.POPUP
        assert result.tap == frames.popup_tap_point(x_at)


def test_a_popup_needs_the_dimmed_village_and_the_close_button(shipped):
    # No close button: nothing to tap, so it is not a popup.
    assert shipped.classify(frames.popup_frame(1, x_at=None)).screen is Screen.UNKNOWN
    # A red X over the village at full brightness (some other window): not a popup.
    bright = frames.village_frame(1)
    frames.put(bright, frames.template("popup/close_x.png"), frames.POPUP_X_AT)
    assert shipped.classify(bright).screen is Screen.VILLAGE
    # A close button far outside the search area.
    assert shipped.classify(frames.popup_frame(1, x_at=Point(300, 400))).screen is Screen.UNKNOWN
    # A dimmed close button (a second layer on top of the popup).
    dimmed = (frames.popup_frame(1).astype(np.float32) * 0.5).astype(np.uint8)
    assert shipped.classify(dimmed).screen is Screen.UNKNOWN


def test_a_system_dialog_over_a_popup_wins(shipped):
    frame = frames.popup_frame(1)
    frames.put(frame, frames.stand_in("dialog_inactivity_de.png"), frames.DIALOG_AT)
    region = frames.DIALOG_TITLE
    frame[region.y : region.y + region.h, region.x : region.x + region.w] = frames.DIALOG_FILL
    result = shipped.classify(frame)
    assert result.screen is Screen.SYSTEM_DIALOG
    assert result.tap is None


TAP_ANCHOR = """
frame_size = [1280, 720]
[[screen]]
id = "popup"
tap_anchor = "icon"
  [[screen.anchor]]
  name = "icon"
  template = ["icon.png", "icon_b.png"]
  region = [0, 0, 1280, 720]
  [[screen.anchor]]
  name = "fill"
  color = [30, 28, 25]
  region = [0, 700, 10, 10]
  threshold = 0.01
"""


def test_tap_anchor_taps_the_middle_of_the_best_match(tmp_path, templates, config, icon):
    (templates / "icon_b.png").write_bytes(png_bytes(textured_patch(20, 30, seed=77)))
    (definition,) = load(tmp_path, templates, config, TAP_ANCHOR)
    assert (definition.tap, definition.tap_anchor) == (None, "icon")
    classifier = ScreenClassifier([definition])
    frame = make_frame(SIZE, 5)
    frame[700:710, 0:10] = (30, 28, 25)
    height, width = icon.shape[:2]
    frame[300 : 300 + height, 500 : 500 + width] = icon
    result = classifier.classify(frame)
    assert result.screen is Screen.POPUP
    assert result.tap == Point(500 + width // 2, 300 + height // 2)
    # The alternative template has another size: its own middle counts.
    other = make_frame(SIZE, 6)
    other[700:710, 0:10] = (30, 28, 25)
    other[100:130, 900:920] = textured_patch(20, 30, seed=77)
    assert classifier.classify(other).tap == Point(910, 115)


@pytest.mark.parametrize(
    ("old", "new", "match"),
    [
        ('tap_anchor = "icon"', 'tap_anchor = "icon"\ntap = [5, 5]', "at most one of"),
        ('tap_anchor = "icon"', 'tap_anchor = "fill"', "must name a template anchor"),
        ('tap_anchor = "icon"', 'tap_anchor = "nothing"', "must name a template anchor"),
        ('tap_anchor = "icon"', "tap_anchor = 3", "must name a template anchor"),
    ],
)
def test_validation_of_tap_anchor(tmp_path, templates, config, old, new, match):
    (templates / "icon_b.png").write_bytes(png_bytes(textured_patch(20, 30, seed=77)))
    assert TAP_ANCHOR.count(old) == 1
    with pytest.raises(VisionError, match=match):
        load(tmp_path, templates, config, TAP_ANCHOR.replace(old, new))


def test_a_tap_anchor_that_is_no_template_anchor_is_an_error(icon):
    definition = ScreenDefinition(Screen.POPUP, village(icon).anchors, tap_anchor="missing")
    with pytest.raises(VisionError, match="tap_anchor 'missing'"):
        ScreenClassifier([definition])
    colour_only = ScreenDefinition(Screen.POPUP, dialog().anchors, tap_anchor="box")
    with pytest.raises(VisionError, match="tap_anchor 'box'"):
        ScreenClassifier([colour_only])
