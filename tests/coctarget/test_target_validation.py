"""Parametrized validation tests covering all invalid inputs for coctarget."""

import math

import pytest

from coctarget import (
    OwnState,
    TargetConfig,
    TargetInfo,
    evaluate_target,
    select_best_target,
)


@pytest.mark.parametrize(
    ("target", "pattern"),
    [
        (TargetInfo(gold=-1), r"TargetInfo\.gold must be a non-negative integer"),
        (TargetInfo(elixir=-5), r"TargetInfo\.elixir must be a non-negative integer"),
        (TargetInfo(dark_elixir=-1), r"TargetInfo\.dark_elixir must be a non-negative integer"),
        (TargetInfo(gold=True), r"TargetInfo\.gold must be a non-negative integer"),  # type: ignore[arg-type]
        (TargetInfo(elixir=False), r"TargetInfo\.elixir must be a non-negative integer"),  # type: ignore[arg-type]
        (TargetInfo(gold=10.5), r"TargetInfo\.gold must be a non-negative integer"),  # type: ignore[arg-type]
        (TargetInfo(town_hall_level=0), r"TargetInfo\.town_hall_level must be an integer >= 1"),
        (TargetInfo(town_hall_level=-2), r"TargetInfo\.town_hall_level must be an integer >= 1"),
        (TargetInfo(town_hall_level=True), r"TargetInfo\.town_hall_level must be an integer >= 1"),  # type: ignore[arg-type]
    ],
)
def test_invalid_target_info_raises_value_error(target: TargetInfo, pattern: str) -> None:
    own = OwnState(town_hall_level=7, gold=0, elixir=0)
    with pytest.raises(ValueError, match=pattern):
        evaluate_target(target, own)


@pytest.mark.parametrize(
    ("own", "pattern"),
    [
        (OwnState(0, 0, 0), r"OwnState\.town_hall_level must be an integer >= 1"),
        (OwnState(True, 0, 0), r"OwnState\.town_hall_level must be an integer >= 1"),  # type: ignore[arg-type]
        (OwnState(7, -1, 0), r"OwnState\.gold must be a non-negative integer"),
        (OwnState(7, 0, -1), r"OwnState\.elixir must be a non-negative integer"),
        (
            OwnState(7, 0, 0, dark_elixir=-1),
            r"OwnState\.dark_elixir must be a non-negative integer",
        ),
        (OwnState(7, True, 0), r"OwnState\.gold must be a non-negative integer"),  # type: ignore[arg-type]
        (
            OwnState(7, 0, 0, gold_capacity=-1),
            r"OwnState\.gold_capacity must be a non-negative integer",
        ),
        (
            OwnState(7, 0, 0, elixir_capacity=False),  # type: ignore[arg-type]
            r"OwnState\.elixir_capacity must be a non-negative integer",
        ),
        (
            OwnState(7, 0, 0, dark_elixir_capacity=-5),
            r"OwnState\.dark_elixir_capacity must be a non-negative integer",
        ),
        (
            OwnState(7, 0, 0, skips_so_far=-1),
            r"OwnState\.skips_so_far must be a non-negative integer",
        ),
        (
            OwnState(7, 0, 0, skips_so_far=True),  # type: ignore[arg-type]
            r"OwnState\.skips_so_far must be a non-negative integer",
        ),
        (
            OwnState(7, 0, 0, best_score_so_far=-0.1),
            r"OwnState\.best_score_so_far must be a finite number >= 0",
        ),
        (
            OwnState(7, 0, 0, best_score_so_far=True),  # type: ignore[arg-type]
            r"OwnState\.best_score_so_far must be a finite number >= 0",
        ),
        (
            OwnState(7, 0, 0, best_score_so_far=False),  # type: ignore[arg-type]
            r"OwnState\.best_score_so_far must be a finite number >= 0",
        ),
        (
            OwnState(7, 0, 0, best_score_so_far=math.nan),
            r"OwnState\.best_score_so_far must be a finite number >= 0",
        ),
        (
            OwnState(7, 0, 0, best_score_so_far=math.inf),
            r"OwnState\.best_score_so_far must be a finite number >= 0",
        ),
        (
            OwnState(7, 0, 0, best_score_so_far=-math.inf),
            r"OwnState\.best_score_so_far must be a finite number >= 0",
        ),
    ],
)
def test_invalid_own_state_raises_value_error(own: OwnState, pattern: str) -> None:
    target = TargetInfo(gold=100_000, elixir=100_000, dark_elixir=0, town_hall_level=7)
    with pytest.raises(ValueError, match=pattern):
        evaluate_target(target, own)


@pytest.mark.parametrize(
    ("kwargs", "pattern"),
    [
        ({"min_gold": -1}, r"TargetConfig\.min_gold must be a non-negative integer"),
        ({"min_gold": True}, r"TargetConfig\.min_gold must be a non-negative integer"),
        ({"min_elixir": -10}, r"TargetConfig\.min_elixir must be a non-negative integer"),
        ({"min_dark_elixir": -1}, r"TargetConfig\.min_dark_elixir must be a non-negative integer"),
        ({"min_total_loot": -1}, r"TargetConfig\.min_total_loot must be a non-negative integer"),
        (
            {"min_gold": 100_000, "min_gold_floor": -1},
            r"TargetConfig\.min_gold_floor must be a non-negative integer",
        ),
        (
            {"min_gold": 100_000, "min_gold_floor": True},
            r"TargetConfig\.min_gold_floor must be a non-negative integer",
        ),
        (
            {"min_elixir": 100_000, "min_elixir_floor": -1},
            r"TargetConfig\.min_elixir_floor must be a non-negative integer",
        ),
        (
            {"min_elixir": 100_000, "min_elixir_floor": False},
            r"TargetConfig\.min_elixir_floor must be a non-negative integer",
        ),
        (
            {"min_dark_elixir": 1_000, "min_dark_elixir_floor": -1},
            r"TargetConfig\.min_dark_elixir_floor must be a non-negative integer",
        ),
        (
            {"min_dark_elixir": 1_000, "min_dark_elixir_floor": True},
            r"TargetConfig\.min_dark_elixir_floor must be a non-negative integer",
        ),
        (
            {"min_total_loot": 200_000, "min_total_loot_floor": -1},
            r"TargetConfig\.min_total_loot_floor must be a non-negative integer",
        ),
        (
            {"min_total_loot": 200_000, "min_total_loot_floor": False},
            r"TargetConfig\.min_total_loot_floor must be a non-negative integer",
        ),
        ({"min_gold": 100_000, "min_gold_floor": 100_001}, r"min_gold_floor.*cannot exceed"),
        ({"min_elixir": 50_000, "min_elixir_floor": 60_000}, r"min_elixir_floor.*cannot exceed"),
        (
            {"min_dark_elixir": 1_000, "min_dark_elixir_floor": 2_000},
            r"min_dark_elixir_floor.*cannot exceed",
        ),
        (
            {"min_total_loot": 200_000, "min_total_loot_floor": 250_000},
            r"min_total_loot_floor.*cannot exceed",
        ),
        ({"min_gold": None, "min_gold_floor": 10_000}, r"cannot be set when min_gold is None"),
        ({"require_all_resource_mins": 1}, r"require_all_resource_mins must be a bool"),
        ({"weight_gold": -0.1}, r"TargetConfig\.weight_gold must be a finite number >= 0"),
        ({"weight_elixir": True}, r"TargetConfig\.weight_elixir must be a finite number >= 0"),
        ({"weight_dark_elixir": math.nan}, r"TargetConfig\.weight_dark_elixir"),
        ({"weight_gold": math.inf}, r"TargetConfig\.weight_gold"),
        ({"max_th_above": -1}, r"TargetConfig\.max_th_above must be a non-negative integer"),
        ({"max_th_above": False}, r"TargetConfig\.max_th_above must be a non-negative integer"),
        ({"decay_step_skips": 0}, r"TargetConfig\.decay_step_skips must be an integer >= 1"),
        ({"decay_step_skips": True}, r"TargetConfig\.decay_step_skips must be an integer >= 1"),
        (
            {"decay_percent_per_step": -0.1},
            r"TargetConfig\.decay_percent_per_step.*percentage between 0 and 100",
        ),
        (
            {"decay_percent_per_step": 100.1},
            r"TargetConfig\.decay_percent_per_step.*percentage between 0 and 100",
        ),
        (
            {"decay_percent_per_step": True},
            r"TargetConfig\.decay_percent_per_step.*percentage between 0 and 100",
        ),
        (
            {"min_threshold_percent": -1.0},
            r"TargetConfig\.min_threshold_percent.*percentage between 0 and 100",
        ),
        (
            {"min_threshold_percent": 101.0},
            r"TargetConfig\.min_threshold_percent.*percentage between 0 and 100",
        ),
        (
            {"min_threshold_percent": math.inf},
            r"TargetConfig\.min_threshold_percent.*percentage between 0 and 100",
        ),
        ({"max_skips": -1}, r"TargetConfig\.max_skips must be a non-negative integer"),
        ({"max_skips": True}, r"TargetConfig\.max_skips must be a non-negative integer"),
        (
            {"ignore_storage_fill_percent": -1.0},
            r"TargetConfig\.ignore_storage_fill_percent.*percentage between 0 and 100",
        ),
        (
            {"ignore_storage_fill_percent": 100.5},
            r"TargetConfig\.ignore_storage_fill_percent.*percentage between 0 and 100",
        ),
        (
            {"ignore_storage_fill_percent": False},
            r"TargetConfig\.ignore_storage_fill_percent.*percentage between 0 and 100",
        ),
        (
            {"fallback_min_score": -0.1},
            r"TargetConfig\.fallback_min_score must be a finite number >= 0",
        ),
        (
            {"fallback_min_score": True},
            r"TargetConfig\.fallback_min_score must be a finite number >= 0",
        ),
        (
            {"fallback_min_score": False},
            r"TargetConfig\.fallback_min_score must be a finite number >= 0",
        ),
        (
            {"fallback_min_score": math.nan},
            r"TargetConfig\.fallback_min_score must be a finite number >= 0",
        ),
        (
            {"fallback_min_score": math.inf},
            r"TargetConfig\.fallback_min_score must be a finite number >= 0",
        ),
        (
            {"fallback_min_score": -math.inf},
            r"TargetConfig\.fallback_min_score must be a finite number >= 0",
        ),
        (
            {"fallback_best_fraction": -0.01},
            r"TargetConfig\.fallback_best_fraction.*fraction between 0 and 1",
        ),
        (
            {"fallback_best_fraction": 1.01},
            r"TargetConfig\.fallback_best_fraction.*fraction between 0 and 1",
        ),
        (
            {"fallback_best_fraction": True},
            r"TargetConfig\.fallback_best_fraction.*fraction between 0 and 1",
        ),
        (
            {"fallback_best_fraction": False},
            r"TargetConfig\.fallback_best_fraction.*fraction between 0 and 1",
        ),
        (
            {"fallback_best_fraction": math.nan},
            r"TargetConfig\.fallback_best_fraction.*fraction between 0 and 1",
        ),
        (
            {"fallback_best_fraction": math.inf},
            r"TargetConfig\.fallback_best_fraction.*fraction between 0 and 1",
        ),
        (
            {"fallback_best_fraction": -math.inf},
            r"TargetConfig\.fallback_best_fraction.*fraction between 0 and 1",
        ),
    ],
)
def test_invalid_target_config_raises_value_error(
    kwargs: dict[str, object],
    pattern: str,
) -> None:
    with pytest.raises(ValueError, match=pattern):
        TargetConfig(**kwargs)  # type: ignore[arg-type]


def test_select_best_target_validates_every_candidate() -> None:
    own = OwnState(town_hall_level=7, gold=0, elixir=0)
    with pytest.raises(ValueError, match=r"TargetInfo\.gold"):
        select_best_target([TargetInfo(100_000, 100_000, 0, 7), TargetInfo(gold=-1)], own)


def test_floor_equal_to_start_is_allowed_for_all_floors() -> None:
    cfg = TargetConfig(
        min_gold=100_000,
        min_gold_floor=100_000,
        min_elixir=80_000,
        min_elixir_floor=80_000,
        min_dark_elixir=1_000,
        min_dark_elixir_floor=1_000,
        min_total_loot=250_000,
        min_total_loot_floor=250_000,
    )
    assert cfg.min_gold_floor == cfg.min_gold
    assert cfg.min_elixir_floor == cfg.min_elixir
    assert cfg.min_dark_elixir_floor == cfg.min_dark_elixir
    assert cfg.min_total_loot_floor == cfg.min_total_loot


def test_valid_fallback_boundaries_are_accepted() -> None:
    cfg_zero = TargetConfig(fallback_min_score=0, fallback_best_fraction=0)
    cfg_one = TargetConfig(fallback_min_score=50_000.5, fallback_best_fraction=1.0)
    assert cfg_zero.fallback_best_fraction == 0
    assert cfg_one.fallback_best_fraction == 1.0

    own_zero_best = OwnState(town_hall_level=7, gold=0, elixir=0, best_score_so_far=0.0)
    own_positive_best = OwnState(town_hall_level=7, gold=0, elixir=0, best_score_so_far=150_000)
    assert evaluate_target(TargetInfo(100_000, 100_000, 0, 7), own_zero_best, cfg_zero).attack
    assert evaluate_target(TargetInfo(100_000, 100_000, 0, 7), own_positive_best, cfg_one).attack
