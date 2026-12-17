"""Additional boundary, fallback, decay-precision, and mutation-killing tests for coctarget."""

from dataclasses import replace

from coctarget import (
    Decision,
    OwnState,
    TargetConfig,
    TargetInfo,
    decayed_percent,
    decayed_threshold,
    evaluate_target,
    select_best_target,
)


def _own(**overrides: object) -> OwnState:
    base = OwnState(
        town_hall_level=7,
        gold=500_000,
        elixir=500_000,
        dark_elixir=5_000,
        gold_capacity=4_000_000,
        elixir_capacity=4_000_000,
        dark_elixir_capacity=20_000,
        skips_so_far=0,
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


def test_max_skips_fallback_respects_min_score_and_best_fraction() -> None:
    # 1 Gold at max_skips with fallback_min_score=50_000 -> skip with fallback reason.
    cfg_min = TargetConfig(max_skips=50, fallback_min_score=50_000)
    assert evaluate_target(
        TargetInfo(1, 0, 0),
        OwnState(10, 0, 0, skips_so_far=50),
        cfg_min,
    ) == Decision(
        attack=False,
        score=1.0,
        reason="max skips reached (50 >= 50); score below fallback threshold",
    )

    # best_score_so_far=None -> only fallback_min_score applies.
    assert evaluate_target(
        TargetInfo(49_999, 0, 0),
        OwnState(10, 0, 0, skips_so_far=50, best_score_so_far=None),
        cfg_min,
    ) == Decision(
        attack=False,
        score=49_999.0,
        reason="max skips reached (50 >= 50); score below fallback threshold",
    )
    assert evaluate_target(
        TargetInfo(50_000, 0, 0),
        OwnState(10, 0, 0, skips_so_far=50, best_score_so_far=None),
        cfg_min,
    ) == Decision(
        attack=True,
        score=50_000.0,
        reason="max skips reached (50 >= 50); fallback threshold met",
    )

    # Score exactly at 0.8 * best_score_so_far -> attack; 1 below -> skip.
    cfg_frac = TargetConfig(
        min_gold=200_000,
        min_elixir=200_000,
        min_total_loot=400_000,
        max_skips=50,
        fallback_min_score=0.0,
        fallback_best_fraction=0.8,
    )
    own_best = _own(skips_so_far=50, best_score_so_far=100_000.0)
    assert evaluate_target(TargetInfo(80_000, 0, 0, 7), own_best, cfg_frac) == Decision(
        attack=True,
        score=80_000.0,
        reason="max skips reached (50 >= 50); fallback threshold met",
    )
    assert evaluate_target(TargetInfo(79_999, 0, 0, 7), own_best, cfg_frac) == Decision(
        attack=False,
        score=79_999.0,
        reason="max skips reached (50 >= 50); score below fallback threshold",
    )

    # Both fallback_min_score and fallback_best_fraction must hold simultaneously.
    cfg_both = TargetConfig(
        min_gold=200_000,
        min_elixir=200_000,
        min_total_loot=400_000,
        max_skips=50,
        fallback_min_score=90_000.0,
        fallback_best_fraction=0.8,
    )
    # 85,000 >= 0.8 * 100,000 (80,000) but < fallback_min_score (90,000) -> skip.
    assert evaluate_target(TargetInfo(85_000, 0, 0, 7), own_best, cfg_both).attack is False
    # 90,000 >= fallback_min_score (90,000) AND >= 80,000 -> attack.
    assert evaluate_target(TargetInfo(90_000, 0, 0, 7), own_best, cfg_both) == Decision(
        attack=True,
        score=90_000.0,
        reason="max skips reached (50 >= 50); fallback threshold met",
    )


def test_max_skips_zero_evaluates_fallback_immediately() -> None:
    cfg = TargetConfig(max_skips=0, fallback_min_score=50_000.0, fallback_best_fraction=0.8)
    own = _own(skips_so_far=0, best_score_so_far=None)

    assert evaluate_target(TargetInfo(49_999, 0, 0, 7), own, cfg) == Decision(
        attack=False,
        score=49_999.0,
        reason="max skips reached (0 >= 0); score below fallback threshold",
    )
    assert evaluate_target(TargetInfo(50_000, 0, 0, 7), own, cfg) == Decision(
        attack=True,
        score=50_000.0,
        reason="max skips reached (0 >= 0); fallback threshold met",
    )
    assert evaluate_target(TargetInfo(0, 0, 0, 7), own, cfg) == Decision(
        attack=False,
        score=0.0,
        reason="max skips reached (0 >= 0) but no counted loot",
    )
    # Normal thresholds still win before fallback when met.
    assert evaluate_target(TargetInfo(150_000, 150_000, 0, 7), own, cfg) == Decision(
        attack=True,
        score=300_000.0,
        reason="per-resource and total loot thresholds met",
    )


def test_max_skips_none_never_triggers_fallback() -> None:
    cfg = TargetConfig(max_skips=None, fallback_min_score=0.0)
    assert evaluate_target(TargetInfo(10_000, 10_000, 0, 7), _own(skips_so_far=1_000), cfg) == (
        Decision(attack=False, score=20_000.0, reason="loot below thresholds")
    )


def test_decay_exact_threshold_avoids_floating_point_drift() -> None:
    # 5% per step at 90 skips -> exact 55% -> 55,000 (not 55000.00000000001).
    cfg_5 = TargetConfig(
        min_gold=100_000,
        min_elixir=None,
        min_total_loot=None,
        decay_percent_per_step=5.0,
        max_skips=None,
    )
    assert decayed_threshold(100_000, None, 90, cfg_5) == 55_000.0
    assert evaluate_target(TargetInfo(55_000, 0, 0, 7), _own(skips_so_far=90), cfg_5) == Decision(
        attack=True,
        score=55_000.0,
        reason="per-resource loot threshold met",
    )
    assert evaluate_target(TargetInfo(54_999, 0, 0, 7), _own(skips_so_far=90), cfg_5) == Decision(
        attack=False,
        score=54_999.0,
        reason="loot below thresholds",
    )

    # 15% per step at 30 skips -> exact 55% -> 55,000.
    cfg_15 = TargetConfig(
        min_gold=100_000,
        min_elixir=None,
        min_total_loot=None,
        decay_percent_per_step=15.0,
        max_skips=None,
    )
    assert decayed_threshold(100_000, None, 30, cfg_15) == 55_000.0
    assert evaluate_target(TargetInfo(55_000, 0, 0, 7), _own(skips_so_far=30), cfg_15) == Decision(
        attack=True,
        score=55_000.0,
        reason="per-resource loot threshold met",
    )
    assert evaluate_target(TargetInfo(54_999, 0, 0, 7), _own(skips_so_far=30), cfg_15) == Decision(
        attack=False,
        score=54_999.0,
        reason="loot below thresholds",
    )


def test_decayed_percent_clamps_beyond_min_threshold_percent() -> None:
    cfg = TargetConfig(
        min_gold=100_000,
        min_elixir=None,
        min_total_loot=None,
        decay_step_skips=10,
        decay_percent_per_step=10.0,
        min_threshold_percent=50.0,
        max_skips=None,
    )
    assert decayed_percent(60, cfg) == 50.0
    assert decayed_percent(1_000, cfg) == 50.0
    # At 60+ skips, threshold stays clamped at 50,000: 49,999 skips, 50,000 attacks.
    assert evaluate_target(TargetInfo(49_999, 0, 0, 7), _own(skips_so_far=60), cfg) == Decision(
        attack=False,
        score=49_999.0,
        reason="loot below thresholds",
    )
    assert evaluate_target(TargetInfo(50_000, 0, 0, 7), _own(skips_so_far=1_000), cfg) == Decision(
        attack=True,
        score=50_000.0,
        reason="per-resource loot threshold met",
    )


def test_non_default_gold_and_elixir_weights_are_not_interchangeable() -> None:
    cfg = TargetConfig(
        min_gold=None,
        min_elixir=None,
        min_dark_elixir=None,
        min_total_loot=200_000,
        weight_gold=2.0,
        weight_elixir=0.5,
        weight_dark_elixir=10.0,
        max_skips=None,
    )
    own = _own()

    # Gold-heavy target: 100k * 2.0 = 200k -> attack.
    assert evaluate_target(TargetInfo(100_000, 0, 0, 7), own, cfg) == Decision(
        attack=True,
        score=200_000.0,
        reason="total loot threshold met",
    )
    # Elixir-heavy target: 100k * 0.5 = 50k -> skip.
    assert evaluate_target(TargetInfo(0, 100_000, 0, 7), own, cfg) == Decision(
        attack=False,
        score=50_000.0,
        reason="loot below thresholds",
    )
    # Mixed target: 60k * 2.0 + 80k * 0.5 + 1k * 10 = 170k (swapping weights would yield 200k).
    assert evaluate_target(TargetInfo(60_000, 80_000, 1_000, 7), own, cfg) == Decision(
        attack=False,
        score=170_000.0,
        reason="loot below thresholds",
    )


def test_ignore_storage_fill_percent_none_disables_rule3() -> None:
    own_full = _own(
        gold=4_000_000,
        elixir=4_000_000,
        dark_elixir=20_000,
        gold_capacity=4_000_000,
        elixir_capacity=4_000_000,
        dark_elixir_capacity=20_000,
    )
    cfg = TargetConfig(ignore_storage_fill_percent=None)
    assert evaluate_target(TargetInfo(150_000, 150_000, 0, 7), own_full, cfg) == Decision(
        attack=True,
        score=300_000.0,
        reason="per-resource and total loot thresholds met",
    )


def test_per_resource_explicit_floors_clamp_decayed_thresholds() -> None:
    cfg = TargetConfig(
        min_gold=200_000,
        min_gold_floor=150_000,
        min_elixir=200_000,
        min_elixir_floor=120_000,
        min_dark_elixir=2_000,
        min_dark_elixir_floor=1_500,
        min_total_loot=None,
        max_skips=None,
    )
    own = _own(skips_so_far=50)

    # At 50 skips (50%), unclamped thresholds would be 100k / 100k / 1k,
    # but explicit floors clamp them to 150k / 120k / 1.5k.
    assert evaluate_target(TargetInfo(149_999, 120_000, 1_500, 7), own, cfg).attack is False
    assert evaluate_target(TargetInfo(150_000, 119_999, 1_500, 7), own, cfg).attack is False
    assert evaluate_target(TargetInfo(150_000, 120_000, 1_499, 7), own, cfg).attack is False
    assert evaluate_target(TargetInfo(150_000, 120_000, 1_500, 7), own, cfg) == Decision(
        attack=True,
        score=420_000.0,
        reason="per-resource loot threshold met",
    )


def test_elixir_none_alongside_readable_gold_counts_as_zero() -> None:
    own = _own()
    # Gold 260k, Elixir unreadable (0) -> total score 260k >= 250k -> attack.
    assert evaluate_target(TargetInfo(260_000, None, None, 7), own) == Decision(
        attack=True,
        score=260_000.0,
        reason="total loot threshold met",
    )
    # Gold 150k, Elixir unreadable (0) -> fails min_elixir=100k and total=250k -> skip.
    assert evaluate_target(TargetInfo(150_000, None, 0, 7), own) == Decision(
        attack=False,
        score=150_000.0,
        reason="loot below thresholds",
    )


def test_select_best_target_respects_exact_town_hall_boundary() -> None:
    own = _own(town_hall_level=7)
    cfg = TargetConfig(max_th_above=1)

    # TH 8 is exactly on the allowed boundary (7 + 1 = 8); TH 9 is one above and never chosen.
    candidates = [
        TargetInfo(100_000, 0, 0, town_hall_level=8),
        TargetInfo(900_000, 900_000, 0, town_hall_level=9),
    ]
    result = select_best_target(candidates, own, cfg)
    assert result == (
        0,
        Decision(
            attack=True,
            score=100_000.0,
            reason="best target so far (index 0, score 100,000)",
        ),
    )
    assert (
        select_best_target([TargetInfo(900_000, 900_000, 0, town_hall_level=9)], own, cfg) is None
    )
