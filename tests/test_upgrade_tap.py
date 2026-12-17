"""The rules of ``cocbot upgrade`` that hold whatever the screen shows: the layout file,
the forbidden areas, the settings, the cost cap and the budgets of the tapper."""

from dataclasses import replace
from pathlib import Path

import frames
import pytest
import upgrade_rig as rig
from fakes import FakeClock

from cocbot.config import parse_config
from cocbot.errors import ConfigError, UpgradeConfigError, UpgradeError
from cocbot.geometry import Point
from cocbot.state import Screen
from cocbot.upgrade_config import wall_cost_cap
from cocbot.upgrade_layout import (
    CONFIRM_POINT,
    DIALOG_X_POINT,
    FORBIDDEN,
    check_point,
    load_layout,
)
from cocbot.upgrade_tap import BUDGETS, KEY_INTERVAL_S, MAX_INPUTS, Outcome, UpgradeTapper
from cocbot.upgrade_view import ViewFit
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier

GOOD = """
frame_size = [1200, 750]
deselect = [941, 419]
[[view_probe]]
template = "upgrade/view_left.png"
at = [195, 438]
[[view_probe]]
template = "upgrade/view_right.png"
at = [905, 420]
[[wall]]
name = "w1"
point = [759, 226]
"""


def load(tmp_path: Path, text: str, resources=("gold",)):
    path = tmp_path / "upgrade.toml"
    path.write_text(text, encoding="utf-8")
    collect = frames.shipped_layout().collect
    return load_layout(path, TEMPLATES_DIR, collect.safe_region, collect.exclusions, resources)


def test_the_committed_layout_loads():
    layout = load_layout(
        frames.REPO_ROOT / "config" / "upgrade.toml",
        TEMPLATES_DIR,
        frames.shipped_layout().collect.safe_region,
        frames.shipped_layout().collect.exclusions,
    )
    assert [wall.name for wall in layout.walls] == [f"w{number}" for number in range(1, 19)]
    assert layout.walls[0].point == rig.WALL_POINT
    assert layout.deselect == rig.DESELECT_POINT
    assert [probe.at for probe in layout.view_probes] == [Point(195, 438), Point(905, 420)]


@pytest.mark.parametrize(
    ("change", "field"),
    [
        (("[1200, 750]", "[1280, 720]"), "frame_size"),
        (("[941, 419]", "[50, 448]"), "deselect"),
        (("[759, 226]", "[1100, 600]"), "wall"),
        (("[759, 226]", "[600, 600]"), "wall"),
        (("[759, 226]", "[700, 530]"), "wall"),
        (('name = "w1"', 'name = "w 1"'), "wall.name"),
        (("[195, 438]", "[1150, 438]"), "view_probe"),
        (("[905, 420]", "[400, 420]"), "view_probe"),
        (("at = [905, 420]", "at = [905, 420]\nregion = [1, 2, 3, 4]"), "view_probe"),
        (("view_left.png", "nope.png"), "view_probe"),
        (("deselect = [941, 419]\n", ""), "deselect"),
        (("frame_size", "size"), "size"),
    ],
)
def test_a_wrong_layout_names_the_field(tmp_path, change, field):
    with pytest.raises(UpgradeConfigError, match=field):
        load(tmp_path, GOOD.replace(*change))


def test_a_layout_without_walls_or_with_duplicates_is_refused(tmp_path):
    no_walls = GOOD.split("[[wall]]")[0]
    with pytest.raises(UpgradeConfigError, match="wall"):
        load(tmp_path, no_walls)
    twice = GOOD + '[[wall]]\nname = "w1"\npoint = [700, 250]\n'
    with pytest.raises(UpgradeConfigError, match="duplicate"):
        load(tmp_path, twice)


def test_a_layout_needs_exactly_two_view_probes(tmp_path):
    right = '[[view_probe]]\ntemplate = "upgrade/view_right.png"\nat = [905, 420]\n'
    with pytest.raises(UpgradeConfigError, match="exactly two"):
        load(tmp_path, GOOD.replace(right, ""))


def test_gold_and_elixir_pay_for_walls_dark_elixir_does_not(tmp_path):
    assert load(tmp_path, GOOD, resources=("elixir", "gold")).walls
    with pytest.raises(UpgradeConfigError, match="dark_elixir"):
        load(tmp_path, GOOD, resources=("gold", "dark_elixir"))


@pytest.mark.parametrize("area", sorted(FORBIDDEN))
def test_no_point_in_a_forbidden_area_is_ever_tapped(area):
    region = FORBIDDEN[area]
    centre = Point(region.x + region.w // 2, region.y + region.h // 2)
    with pytest.raises(UpgradeError, match=area):
        check_point("x", centre)


def test_the_dialog_points_are_allowed_only_with_the_dialog_open():
    assert check_point("confirm", CONFIRM_POINT, dialog_open=True) == CONFIRM_POINT
    assert check_point("x", DIALOG_X_POINT, dialog_open=True) == DIALOG_X_POINT
    with pytest.raises(UpgradeError, match="goldpass"):
        check_point("confirm", Point(600, 550), dialog_open=True)
    with pytest.raises(UpgradeError, match="blue_confirm"):
        check_point("confirm", Point(650, 650), dialog_open=True)
    with pytest.raises(UpgradeError, match="outside"):
        check_point("x", Point(1200, 10))


# -- settings ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("town_hall_level", 21),
        ("max_upgrades", 0),
        ("max_upgrades", 51),
        ("max_upgrades_per_hour", 61),
        ("min_interval_s", -1),
        ("after_tap_s", 0.1),
        ("verify_s", 61),
        ("resources", ["gold", "gold"]),
        ("resources", ["gems"]),
    ],
)
def test_wrong_settings_are_refused(tmp_path, default_data, key, value):
    default_data["upgrade"][key] = value
    with pytest.raises(ConfigError, match=f"upgrade.{key}"):
        parse_config(default_data, tmp_path)


def test_the_default_settings_parse(tmp_path, default_data):
    upgrade = parse_config(default_data, tmp_path).upgrade
    assert upgrade.town_hall_level == 0
    assert upgrade.resources == ("gold",)
    assert upgrade.max_upgrades == 10


def test_the_cost_cap_comes_from_the_game_data():
    assert wall_cost_cap(12) == 1_500_000
    assert wall_cost_cap(11) <= wall_cost_cap(12) <= wall_cost_cap(13)
    with pytest.raises(UpgradeConfigError):
        wall_cost_cap(0)


# -- the tapper --------------------------------------------------------------------------


def tapper(window_config, game, clock=None):
    files = rig.load_upgrade_files(window_config)
    return UpgradeTapper(
        game,
        frames.shipped_classifier(),
        files.layout,
        files.village.collect,
        clock or FakeClock(),
        cost_cap=1_500_000,
    )


def test_budgets_are_code_and_small():
    assert BUDGETS == {
        "zoom": 4,
        "wall": 2,
        "upgrade_button": 1,
        "confirm": 1,
        "dialog_close": 1,
        "deselect": 2,
    }
    assert MAX_INPUTS == 11
    assert KEY_INTERVAL_S == 2.0


def test_each_tap_looks_twice_first(window_config):
    game = rig.Game()
    tap = tapper(window_config, game)
    assert tap.wall("w1").sent
    assert [a[0] for a in game.actions] == ["screenshot", "screenshot", "tap"]


def test_a_used_up_budget_raises_instead_of_tapping(window_config):
    game = rig.Game()
    clock = FakeClock()
    tap = tapper(window_config, game, clock)
    assert tap.wall("w1").sent
    game.state = "home"
    clock.advance(KEY_INTERVAL_S)
    assert tap.wall("w1").sent
    game.state = "home"
    clock.advance(KEY_INTERVAL_S)
    with pytest.raises(UpgradeError, match="budget"):
        tap.wall("w1")
    assert len(game.taps) == 2


def test_the_same_target_is_not_tapped_twice_within_the_interval(window_config):
    game = rig.Game()
    tap = tapper(window_config, game)
    assert tap.wall("w1").sent
    game.state = "home"
    outcome = tap.wall("w1")
    assert (outcome.sent, outcome.withheld) == (False, True)
    assert len(game.taps) == 1


def test_frame_b_withholds_a_tap_frame_a_allowed(window_config):
    game = rig.Game()
    game.once = [rig.home(), rig.unknown()]
    outcome = tapper(window_config, game).wall("w1")
    assert (outcome.sent, outcome.withheld) == (False, True)
    assert game.taps == []


def test_no_confirm_on_the_village_and_no_close_without_the_dialog(window_config):
    game = rig.Game()
    tap = tapper(window_config, game)
    assert not tap.confirm(rig.PRICE, rig.CAPACITY, "gold").sent
    assert not tap.dialog_close().sent
    assert not tap.upgrade_button("gold").sent
    assert game.taps == []


def test_the_confirm_needs_the_price_frame_a_saw(window_config):
    game = rig.Game(state="dialog")
    tap = tapper(window_config, game)
    outcome = tap.confirm(rig.PRICE + 1, rig.CAPACITY, "gold")
    assert not outcome.sent
    assert "price" in outcome.why
    assert tap.confirm(rig.PRICE, rig.CAPACITY, "gold").sent
    assert game.taps == [CONFIRM_POINT]
    assert tap.committed


# -- a window over the dialog, a bar without a gold button --------------------------------


def _popup_over_dialog():
    """The wall dialog with a popup's anchors over it (dimmed HUD buttons, its X)."""
    frame = rig.dialog()
    frames.put(frame, frames.template("popup/attack_sword_dim.png"), frames.SWORD_AT)
    # Low and right in its search area: the dialog's time label above stays visible.
    frames.put(frame, frames.template("popup/build_hammer_dim.png"), Point(1098, 646))
    frames.put(frame, frames.template("popup/close_x.png"), Point(700, 150))
    return frame


def test_a_popup_over_the_upgrade_dialog_wins_the_classification():
    definitions = {d.screen: d for d in frames.shipped_classifier()._definitions}
    dialog = definitions[Screen.UPGRADE_DIALOG].priority
    assert dialog < definitions[Screen.POPUP].priority
    assert dialog < definitions[Screen.SYSTEM_DIALOG].priority
    assert dialog > definitions[Screen.VILLAGE].priority
    assert frames.shipped_classifier().classify(_popup_over_dialog()).screen is Screen.POPUP


def test_no_close_and_no_confirm_while_a_window_is_over_the_dialog(window_config):
    # Even a classifier that ranks the dialog above the popup gets no input from the tapper.
    shipped = frames.shipped_classifier()
    definitions = [
        replace(d, priority=15) if d.screen is Screen.UPGRADE_DIALOG else d
        for d in shipped._definitions
    ]
    classifier = ScreenClassifier(definitions, shipped.min_score, shipped.ambiguity_margin)
    assert classifier.classify(_popup_over_dialog()).screen is Screen.UPGRADE_DIALOG
    game = rig.Game(state="dialog", frames={"dialog": _popup_over_dialog})
    files = rig.load_upgrade_files(window_config)
    tap = UpgradeTapper(
        game, classifier, files.layout, files.village.collect, FakeClock(), cost_cap=1_500_000
    )
    assert tap.dialog_close() == Outcome(False, "a window is over the dialog")
    assert tap.confirm(rig.PRICE, rig.CAPACITY, "gold") == Outcome(
        False, "a window is over the dialog"
    )
    assert game.taps == []


def test_a_bar_without_a_gold_button_on_two_looks_is_no_button(window_config):
    def red_price():
        frame = rig.selected()
        frame[555:580, 600:640] = (40, 40, 220)
        return frame

    game = rig.Game(state="selected", frames={"selected": red_price})
    outcome = tapper(window_config, game).upgrade_button("gold")
    assert (outcome.sent, outcome.withheld, outcome.no_button) == (False, False, True)
    assert [a[0] for a in game.actions] == ["screenshot", "screenshot"]
    # The second look shows the button again: a passing frame, not a dead point.
    game = rig.Game(state="selected")
    game.once = [red_price()]
    outcome = tapper(window_config, game).upgrade_button("gold")
    assert (outcome.sent, outcome.no_button) == (False, False)
    assert game.taps == []


# -- the zoom and the mapped points ------------------------------------------------------


def test_a_wheel_turn_looks_twice_and_turns_over_the_middle_of_the_map(window_config):
    game = rig.Game(zoom=4)
    assert tapper(window_config, game).zoom(-10).sent
    assert game.actions == [("screenshot",), ("screenshot",), ("wheel", Point(600, 330), -10)]
    assert game.zoom == 0


def test_only_the_turns_of_the_zoom_out_are_allowed(window_config):
    game = rig.Game()
    with pytest.raises(UpgradeError, match="notches"):
        tapper(window_config, game).zoom(-6)
    assert game.actions == []


def test_no_wheel_turn_while_something_is_selected(window_config):
    game = rig.Game(state="selected")
    outcome = tapper(window_config, game).zoom(-10)
    assert outcome == Outcome(False, "a wall is selected")
    assert game.wheels == []


def test_the_zoom_budget_is_four_turns(window_config):
    clock = FakeClock()
    game = rig.Game()
    tap = tapper(window_config, game, clock)
    for notches in (-10, 1, -2, -2):
        clock.advance(KEY_INTERVAL_S)
        assert tap.zoom(notches).sent
    clock.advance(KEY_INTERVAL_S)
    with pytest.raises(UpgradeError, match="budget"):
        tap.zoom(-2)
    assert game.wheels == [-10, 1, -2, -2]


def test_a_wall_is_tapped_where_this_view_shows_it(window_config):
    game = rig.Game(view="zr")
    assert tapper(window_config, game).wall("w1").sent
    # The point tapped live after a reload (767, 248) lies within a pixel.
    assert game.taps == [Point(766, 248)]
    assert game.state == "selected"


def test_no_wall_tap_on_a_view_the_probes_do_not_find(window_config):
    game = rig.Game(view="zin1")
    outcome = tapper(window_config, game).wall("w1")
    assert outcome == Outcome(False, "the view is not the zoomed-out village")
    assert game.taps == []


def test_no_wall_tap_when_the_view_moved_between_the_two_looks(window_config):
    game = rig.Game()
    game.once = [rig.home(), rig.home(view="zr")]
    outcome = tapper(window_config, game).wall("w1")
    assert (outcome.withheld, outcome.why) == (
        True,
        "frame B: the view moved between the two looks",
    )
    assert game.taps == []


def test_a_mapped_point_is_checked_like_a_point_of_the_layout(window_config, monkeypatch):
    # A view so far down that wall w1 lands in the banner band of a selection.
    monkeypatch.setattr(UpgradeTapper, "view", lambda self, frame: ViewFit(True, "", 1.0, 0, 300))
    game = rig.Game()
    outcome = tapper(window_config, game).wall("w1")
    assert (outcome.withheld, outcome.why) == (
        True,
        "frame B: wall w1 on this view: (759, 526) lies in the banner band of a selection",
    )
    assert game.taps == []


def test_the_deselect_needs_grass_where_this_view_shows_the_point(window_config):
    game = rig.Game(state="selected", view="zr")
    assert tapper(window_config, game).deselect().sent
    assert game.taps == [Point(957, 450)]
    assert game.state == "home"
