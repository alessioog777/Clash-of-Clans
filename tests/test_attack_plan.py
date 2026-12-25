"""The plan file (config/attack_plan.toml), the bundle of an attack's files and the areas
``attack_layout`` fixes in code."""

from dataclasses import replace
from pathlib import Path

import frames
import numpy as np
import pytest
from attack_rig import shipped_attack_layout
from conftest import DEFAULT_TOML

from cocbot.attack_layout import (
    ZOOM_MOVED,
    build_attack_layout,
    card_point,
    check_card_tap,
    check_popup_close,
    check_rate_never,
    load_attack_layout,
    view_moved,
    view_signature,
    zoom_point,
)
from cocbot.attack_plan import (
    ANY_SPELL,
    MAX_EACH,
    MAX_STEPS,
    Action,
    Step,
    edge_first,
    load_attack_plan,
)
from cocbot.config import parse_config
from cocbot.errors import AttackError, InputError, VisionError
from cocbot.geometry import Point, Region, Size
from cocbot.vision import TEMPLATES_DIR

PLAN_TOML = frames.REPO_ROOT / "config" / "attack_plan.toml"


@pytest.fixture(scope="module")
def text() -> str:
    return PLAN_TOML.read_text(encoding="utf-8")


def load_text(tmp_path: Path, text: str):
    path = tmp_path / "attack_plan.toml"
    path.write_text(text, encoding="utf-8")
    return load_attack_plan(path)


def test_the_default_config_points_to_the_shipped_files(default_data):
    attack = parse_config(default_data, frames.REPO_ROOT).attack
    assert attack.plan_file == PLAN_TOML and attack.plan_file.is_file()
    assert attack.battle_file == frames.REPO_ROOT / "config" / "battle.toml"
    assert attack.min_loot == 300000
    assert DEFAULT_TOML.is_file()


def test_the_shipped_plan():
    plan = load_attack_plan(PLAN_TOML)
    assert plan.edges == ("sw", "se", "nw", "ne")
    assert plan.steps[0] == Step("barbarian_king", Action.DEPLOY, (1,), 1, 0.0)
    assert plan.steps[1] == Step("pekka", Action.DEPLOY, (2, 3, 1, 4, 5), 2, 0.0)
    assert plan.steps[2] == Step("overgrowth_spell", Action.SPELL, (1,), 1, 0.0)
    assert [step.unit for step in plan.steps if step.action is Action.ABILITY] == [
        "barbarian_king",
        "grand_warden",
        "archer_queen",
    ]
    # Every Overgrowth is cast, one after the other: 22 s apart, on the two spell points in
    # turn; a last step casts whatever spell is still in the bar.
    overgrowth = [s for s in plan.steps if s.unit == "overgrowth_spell"]
    assert [(s.points, s.at_s) for s in overgrowth] == [
        ((1,), 0.0),
        ((2,), 22.0),
        ((1,), 44.0),
        ((2,), 66.0),
    ]
    assert plan.steps[-1] == Step(ANY_SPELL, Action.SPELLS_LEFT, (1, 2), 1, 88.0)
    timing = plan.timing
    assert (timing.poll_interval_s, timing.effect_timeout_s, timing.battle_timeout_s) == (
        0.2,
        2.0,
        300.0,
    )
    # The plan never asks for more of a unit than the army it was written for has.
    asked: dict[str, int] = {}
    for step in plan.steps:
        if step.action is not Action.ABILITY:
            asked[step.unit] = asked.get(step.unit, 0) + len(step.points) * step.each
    assert asked["pekka"] == 11 and asked["archer"] == 5 and asked["overgrowth_spell"] == 4


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('edges = ["sw", "se", "nw", "ne"]', 'edges = ["sw", "sw"]', "edges"),
        ('edges = ["sw", "se", "nw", "ne"]', "edges = []", "edges"),
        ('edges = ["sw", "se", "nw", "ne"]', 'edges = ["south"]', "edges"),
        ("poll_interval_s = 0.2", "poll_interval_s = 0", "poll_interval_s"),
        ("poll_interval_s = 0.2", "poll_interval_s = 3", "poll_interval_s"),
        ("battle_timeout_s = 300", "battle_timeout_s = 601", "battle_timeout_s"),
        ("home_timeout_s = 60", 'home_timeout_s = "60"', "home_timeout_s"),
        ("home_timeout_s = 60", "", "missing key 'home_timeout_s'"),
        ("home_timeout_s = 60", "home_timeout_s = 60\nextra = 1", "unknown key 'extra'"),
        ('unit = "pekka"', 'unit = "P.E.K.K.A"', "unit must be a unit name"),
        ('action = "spell"\npoints = [1]', 'action = "cast"\npoints = [1]', "action must be"),
        ("points = [2, 3, 1, 4, 5]", "points = [0]", "point numbers"),
        ("points = [2, 3, 1, 4, 5]", "points = [41]", "point numbers"),
        ("points = [2, 3, 1, 4, 5]", "points = []", "needs at least one point"),
        ("points = [2, 3, 1, 4, 5]", "points = [1.5]", "list of point numbers"),
        ("each = 2", f"each = {MAX_EACH + 1}", "each"),
        ("each = 2", "each = 0", "each"),
        ("at_s = 40", "at_s = 181", "at_s"),
        ("at_s = 40", "at_s = 1", "order of their at_s"),
        ('action = "ability"\nat_s = 40', 'action = "ability"\npoints = [1]\nat_s = 40', "ability"),
        ("points = [6]", "points = [6]\ntap = [1, 2]", "unknown key 'tap'"),
        ('action = "spells_left"', 'unit = "rage_spell"\naction = "spells_left"', "no unit"),
        ('action = "spells_left"', 'action = "spells_left"\neach = 2', "no unit and no 'each'"),
        ("points = [1, 2]\nat_s = 88", "at_s = 88", "needs at least one point"),
        ("points = [1, 2]\nat_s = 88", "points = [1, 6]\nat_s = 88", None),
    ],
)
def test_a_broken_plan_is_rejected(tmp_path, text, old, new, message):
    assert old in text
    if message is None:
        # Fine for the plan alone; the bundle refuses it (see below).
        plan = load_text(tmp_path, text.replace(old, new, 1))
        with pytest.raises(VisionError, match="only 5 such point"):
            rebuilt(plan)
        return
    with pytest.raises(VisionError, match=message):
        load_text(tmp_path, text.replace(old, new, 1))


def test_the_plan_starts_with_a_deployment_and_has_a_bounded_length(tmp_path, text):
    head = text[: text.index("[[step]]")]
    ability = '[[step]]\nunit = "pekka"\naction = "ability"\n'
    with pytest.raises(VisionError, match="first step must deploy"):
        load_text(tmp_path, head + ability)
    deploy = '[[step]]\nunit = "pekka"\naction = "deploy"\npoints = [1]\n'
    assert len(load_text(tmp_path, head + deploy * MAX_STEPS).steps) == MAX_STEPS
    with pytest.raises(VisionError, match="1 to 40 steps"):
        load_text(tmp_path, head + deploy * (MAX_STEPS + 1))
    with pytest.raises(VisionError, match="missing key .step."):
        load_text(tmp_path, head)


# --- the bundle ------------------------------------------------------------------------


def rebuilt(plan):
    layout = shipped_attack_layout()
    return build_attack_layout(
        layout.battle,
        frames.shipped_scout_layout(),
        layout.bar,
        plan,
        layout.result,
    )


def test_a_plan_must_fit_the_other_files():
    layout = shipped_attack_layout()
    plan = layout.plan
    with pytest.raises(VisionError, match="unknown unit 'hog_rider'"):
        rebuilt(replace(plan, steps=(Step("hog_rider", Action.DEPLOY, (1,)),)))
    with pytest.raises(VisionError, match="only 7 such point"):
        rebuilt(replace(plan, steps=(Step("pekka", Action.DEPLOY, (8,)),)))
    with pytest.raises(VisionError, match="only 5 such point"):
        rebuilt(replace(plan, steps=(Step("rage_spell", Action.SPELL, (6,)),)))
    with pytest.raises(VisionError, match="only 5 such point"):
        rebuilt(replace(plan, steps=(Step(ANY_SPELL, Action.SPELLS_LEFT, (6,)),)))
    assert rebuilt(plan).plan is plan


def test_the_files_are_loaded_for_the_frame_size_of_the_configuration(default_data):
    config = parse_config(default_data, frames.REPO_ROOT)
    layout = load_attack_layout(config, TEMPLATES_DIR)
    assert layout.size == frames.SIZE == config.size
    assert layout.end_battle.name == "end_battle"
    other = replace(config, window=replace(config.window, width=1280, height=720))
    with pytest.raises(VisionError, match="do not fit 1280x720 frames"):
        load_attack_layout(other, TEMPLATES_DIR)


# --- areas of the code -----------------------------------------------------------------


def test_a_card_is_tapped_in_its_upper_middle_only():
    layout = shipped_attack_layout()
    card = Region(203, 641, 77, 103)
    assert card_point(layout, card) == Point(241, 668)
    for point in (Point(222, 668), Point(261, 668), Point(241, 654), Point(241, 689)):
        with pytest.raises(AttackError, match="upper middle"):
            check_card_tap(point, card, frames.SIZE)
    # Where the green swap and release buttons are.
    for point in (Point(262, 725), Point(241, 720)):
        with pytest.raises(AttackError):
            check_card_tap(point, card, frames.SIZE)
    with pytest.raises(AttackError, match="no card zone"):
        check_card_tap(Point(241, 668), card, Size(1280, 720))


@pytest.mark.parametrize(("inset", "y"), [(38, 700), (60, 668), (10, 668), (38, 651)])
def test_a_layout_cannot_move_the_card_tap_out_of_that_zone(inset, y):
    layout = shipped_attack_layout()
    forged = replace(layout, battle=replace(layout.battle, card_inset=inset, card_y=y))
    with pytest.raises(AttackError):
        card_point(forged, Region(203, 641, 77, 103))


@pytest.mark.parametrize(("inset", "y"), [(38, 689), (38, 724), (10, 668), (66, 668), (38, 651)])
def test_a_card_tap_the_tapper_would_refuse_is_refused_when_the_files_are_bundled(inset, y):
    # config/battle.toml may say tap_y 651..724 and tap_inset 10..66; the tapper taps
    # rows 655..688 and columns 20..57 of a card. Refused before the search is paid for.
    layout = shipped_attack_layout()
    battle = replace(layout.battle, card_inset=inset, card_y=y)
    with pytest.raises(VisionError, match="battle layout: card tap .* upper middle"):
        build_attack_layout(
            battle, frames.shipped_scout_layout(), layout.bar, layout.plan, layout.result
        )


def test_a_card_outside_the_troop_bar_is_not_tapped():
    with pytest.raises(AttackError, match="not on a card inside the troop bar"):
        card_point(shipped_attack_layout(), Region(20, 641, 77, 103))


def test_the_zoom_point_is_map():
    layout = shipped_attack_layout()
    assert zoom_point(layout) == Point(600, 330)
    covered = replace(layout, battle=replace(layout.battle, hud=(Region(500, 300, 200, 100),)))
    with pytest.raises(AttackError, match="HUD"):
        zoom_point(covered)


def test_the_close_button_of_a_popup_has_its_area():
    check_popup_close(Point(1009, 126), frames.SIZE)
    for point in (Point(72, 678), Point(600, 400), Point(1150, 30)):
        with pytest.raises(AttackError):
            check_popup_close(point, frames.SIZE)
    with pytest.raises(AttackError):
        check_popup_close(Point(1009, 126), Size(1280, 720))


def test_only_never_answers_the_wish_for_a_rating():
    check_rate_never(Point(762, 427), frames.SIZE)
    for point in (Point(809, 427), Point(850, 427), Point(762, 300)):
        with pytest.raises(AttackError, match="NEVER"):
            check_rate_never(point, frames.SIZE)


def test_a_view_that_changed_is_told_from_one_that_rests():
    still = frames.texture(1)
    noisy = np.clip(
        still.astype(np.int16) + np.random.default_rng(1).integers(-3, 4, still.shape), 0, 255
    ).astype(np.uint8)
    moved = np.roll(still, 12, axis=1)
    first = view_signature(still, frames.SIZE)
    assert first is not None and first.shape == (125, 180)
    assert view_moved(first, view_signature(still, frames.SIZE)) is False
    assert view_moved(first, view_signature(noisy, frames.SIZE)) is False
    assert view_moved(first, view_signature(moved, frames.SIZE)) is True
    assert ZOOM_MOVED == 3.0
    # Changes outside the map area (the HUD, the troop bar) do not count.
    hud = still.copy()
    hud[620:] = 0
    hud[:60] = 0
    assert view_moved(first, view_signature(hud, frames.SIZE)) is False


def test_an_unknown_frame_size_has_no_view():
    assert view_signature(frames.texture(1), Size(1280, 720)) is None
    assert view_moved(None, view_signature(frames.texture(1), frames.SIZE)) is None


@pytest.mark.parametrize(
    ("edge", "order"),
    [
        ("sw", ("sw", "se", "nw", "ne")),
        ("se", ("se", "sw", "nw", "ne")),
        ("nw", ("nw", "sw", "se", "ne")),
        ("ne", ("ne", "sw", "se", "nw")),
    ],
)
def test_an_edge_can_be_tried_first_and_the_others_keep_their_order(edge, order):
    plan = load_attack_plan(PLAN_TOML)
    moved = edge_first(plan, edge)
    assert moved.edges == order
    assert (moved.timing, moved.steps) == (plan.timing, plan.steps)
    assert plan.edges == ("sw", "se", "nw", "ne")


@pytest.mark.parametrize("edge", ["ne", "north", ""])
def test_only_an_edge_of_the_plan_can_be_tried_first(edge):
    plan = replace(load_attack_plan(PLAN_TOML), edges=("sw", "se"))
    with pytest.raises(InputError, match=r"edge must be one of the plan's edges \(sw, se\)"):
        edge_first(plan, edge)
