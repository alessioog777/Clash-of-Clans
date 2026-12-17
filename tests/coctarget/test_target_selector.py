"""Deterministic rule, boundary, and scenario tests for coctarget."""

from dataclasses import replace

import pytest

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


def test_rule1_all_loot_unreadable_skips_with_exact_reason() -> None:
    target = TargetInfo(gold=None, elixir=None, dark_elixir=None, town_hall_level=7)
    decision = evaluate_target(target, _own())
    assert decision == Decision(attack=False, score=0.0, reason="loot unreadable")


def test_rule1_partial_unreadable_loot_counts_as_zero() -> None:
    # Gold unreadable (counts as 0), Elixir 260,000 -> total score 260,000 >= 250,000.
    target = TargetInfo(gold=None, elixir=260_000, dark_elixir=None, town_hall_level=7)
    decision = evaluate_target(target, _own())
    assert decision == Decision(
        attack=True,
        score=260_000.0,
        reason="total loot threshold met",
    )


@pytest.mark.parametrize(
    ("opponent_th", "expected_attack", "expected_reason"),
    [
        (None, True, "per-resource and total loot thresholds met"),
        (7, True, "per-resource and total loot thresholds met"),
        (8, True, "per-resource and total loot thresholds met"),
        (9, False, "opponent town hall too high (9 > 8)"),
    ],
)
def test_rule2_opponent_town_hall_boundary_and_unknown_th(
    opponent_th: int | None,
    expected_attack: bool,
    expected_reason: str,
) -> None:
    target = TargetInfo(gold=150_000, elixir=150_000, dark_elixir=0, town_hall_level=opponent_th)
    decision = evaluate_target(target, _own(town_hall_level=7), TargetConfig(max_th_above=1))
    assert decision == Decision(
        attack=expected_attack,
        score=300_000.0,
        reason=expected_reason,
    )


def test_rule2_max_th_above_none_disables_town_hall_filter() -> None:
    target = TargetInfo(gold=150_000, elixir=150_000, dark_elixir=0, town_hall_level=16)
    decision = evaluate_target(target, _own(town_hall_level=7), TargetConfig(max_th_above=None))
    assert decision == Decision(
        attack=True,
        score=300_000.0,
        reason="per-resource and total loot thresholds met",
    )


def test_rule3_full_storage_ignored_for_score_and_minimums_exact_boundary() -> None:
    cfg = TargetConfig(
        min_gold=100_000,
        min_elixir=100_000,
        min_dark_elixir=None,
        min_total_loot=250_000,
        ignore_storage_fill_percent=95.0,
    )
    target = TargetInfo(gold=300_000, elixir=80_000, dark_elixir=0, town_hall_level=7)

    # Own Gold at 94.9% (< 95.0%): Gold is counted -> score 380,000 >= 250,000 -> attack.
    own_below = _own(gold=949_000, gold_capacity=1_000_000)
    assert evaluate_target(target, own_below, cfg) == Decision(
        attack=True,
        score=380_000.0,
        reason="total loot threshold met",
    )

    # Own Gold at exact 95.0% (>= 95.0%): Gold is ignored -> only Elixir 80,000 counted -> skip.
    own_exact = _own(gold=950_000, gold_capacity=1_000_000)
    assert evaluate_target(target, own_exact, cfg) == Decision(
        attack=False,
        score=80_000.0,
        reason="loot below thresholds",
    )

    # If own Gold is full and target Gold is 0, Elixir at exact min_elixir alone triggers attack.
    target_elixir_only = TargetInfo(gold=0, elixir=100_000, dark_elixir=0, town_hall_level=7)
    assert evaluate_target(target_elixir_only, own_exact, cfg) == Decision(
        attack=True,
        score=100_000.0,
        reason="per-resource loot threshold met",
    )


def test_rule3_unknown_capacity_counts_but_zero_capacity_ignores_resource() -> None:
    cfg = TargetConfig(min_gold=100_000, min_elixir=None, min_total_loot=None)
    target = TargetInfo(gold=100_000, elixir=0, dark_elixir=0, town_hall_level=7)

    # None means unknown capacity -> resource is counted.
    own_none_cap = _own(gold=4_000_000, gold_capacity=None)
    assert evaluate_target(target, own_none_cap, cfg) == Decision(
        attack=True,
        score=100_000.0,
        reason="per-resource loot threshold met",
    )

    # capacity == 0 means cannot store -> resource is ignored.
    own_zero_cap = _own(gold=0, gold_capacity=0)
    assert evaluate_target(target, own_zero_cap, cfg) == Decision(
        attack=False,
        score=0.0,
        reason="loot below thresholds",
    )

    # TH6 with dark_elixir_capacity=0 ignores opponent Dark Elixir even for min_total_loot.
    th6_own = OwnState(
        6, 0, 0, 0, gold_capacity=1_000, elixir_capacity=1_000, dark_elixir_capacity=0
    )
    assert evaluate_target(TargetInfo(0, 0, 2_500), th6_own) == Decision(
        attack=False,
        score=0.0,
        reason="loot below thresholds",
    )

    # Zero capacity still ignores the resource even when Rule 3 fill threshold is disabled.
    assert evaluate_target(
        TargetInfo(0, 0, 2_500),
        th6_own,
        TargetConfig(ignore_storage_fill_percent=None),
    ) == Decision(
        attack=False,
        score=0.0,
        reason="loot below thresholds",
    )

    # All three capacities == 0 means nothing can be stored -> abort search.
    own_no_storage = OwnState(
        6, 0, 0, 0, gold_capacity=0, elixir_capacity=0, dark_elixir_capacity=0
    )
    assert evaluate_target(TargetInfo(500_000, 500_000, 5_000), own_no_storage) == Decision(
        attack=False,
        score=0.0,
        reason="all own storages full",
    )


def test_rule3_all_storages_full_skips() -> None:
    own_full = _own(
        gold=4_000_000,
        elixir=4_000_000,
        dark_elixir=20_000,
        gold_capacity=4_000_000,
        elixir_capacity=4_000_000,
        dark_elixir_capacity=20_000,
    )
    target = TargetInfo(gold=500_000, elixir=500_000, dark_elixir=5_000, town_hall_level=7)
    assert evaluate_target(target, own_full) == Decision(
        attack=False,
        score=0.0,
        reason="all own storages full",
    )


def test_rule4_per_resource_vs_total_thresholds_and_exact_boundaries() -> None:
    cfg = TargetConfig(
        min_gold=100_000,
        min_elixir=100_000,
        min_dark_elixir=None,
        min_total_loot=250_000,
        require_all_resource_mins=True,
    )
    own = _own()

    # Exact per-resource boundary: both 100k -> per-resource met (total 200k < 250k).
    assert evaluate_target(TargetInfo(100_000, 100_000, 0, 7), own, cfg) == Decision(
        attack=True,
        score=200_000.0,
        reason="per-resource loot threshold met",
    )
    # 1 below per-resource boundary -> skip.
    assert evaluate_target(TargetInfo(100_000, 99_999, 0, 7), own, cfg) == Decision(
        attack=False,
        score=199_999.0,
        reason="loot below thresholds",
    )
    # Exact total boundary (weighted DE: 200k gold + 500 DE * 100 = 250k) -> total met.
    assert evaluate_target(TargetInfo(200_000, 0, 500, 7), own, cfg) == Decision(
        attack=True,
        score=250_000.0,
        reason="total loot threshold met",
    )
    # 1 below total boundary -> skip.
    assert evaluate_target(TargetInfo(199_999, 0, 500, 7), own, cfg) == Decision(
        attack=False,
        score=249_999.0,
        reason="loot below thresholds",
    )

    # require_all_resource_mins=False: ANY single counted resource reaching its min triggers attack.
    cfg_any = replace(cfg, require_all_resource_mins=False)
    assert evaluate_target(TargetInfo(100_000, 0, 0, 7), own, cfg_any) == Decision(
        attack=True,
        score=100_000.0,
        reason="per-resource loot threshold met",
    )


def test_rule5_stepwise_decay_at_0_10_50_skips_and_floor_clamping() -> None:
    cfg = TargetConfig(
        min_gold=200_000,
        min_elixir=200_000,
        min_dark_elixir=None,
        min_total_loot=400_000,
        min_total_loot_floor=250_000,
        decay_step_skips=10,
        decay_percent_per_step=10.0,
        min_threshold_percent=50.0,
        max_skips=100,
    )

    # 0 skips -> 100%: min_gold=200k, min_total=400k.
    assert decayed_percent(0, cfg) == 100.0
    assert decayed_threshold(200_000, None, 0, cfg) == 200_000.0
    assert decayed_threshold(400_000, 250_000, 0, cfg) == 400_000.0

    # 9 skips -> still step 0 (100%).
    assert decayed_percent(9, cfg) == 100.0

    # 10 skips -> step 1 (90%): min_gold=180k, min_total=360k.
    assert decayed_percent(10, cfg) == 90.0
    assert decayed_threshold(200_000, None, 10, cfg) == 180_000.0
    assert decayed_threshold(400_000, 250_000, 10, cfg) == 360_000.0

    # 50 skips -> step 5 (50% floor): min_gold=100k, min_total clamped to explicit floor 250k.
    assert decayed_percent(50, cfg) == 50.0
    assert decayed_threshold(200_000, None, 50, cfg) == 100_000.0
    assert decayed_threshold(400_000, 250_000, 50, cfg) == 250_000.0

    # Scenario with a mid-tier base (180k gold, 180k elixir, total 360k):
    mid_base = TargetInfo(gold=180_000, elixir=180_000, dark_elixir=0, town_hall_level=7)
    assert evaluate_target(mid_base, _own(skips_so_far=0), cfg) == Decision(
        attack=False,
        score=360_000.0,
        reason="loot below thresholds",
    )
    assert evaluate_target(mid_base, _own(skips_so_far=10), cfg) == Decision(
        attack=True,
        score=360_000.0,
        reason="per-resource and total loot thresholds met",
    )

    # Smaller base (100k gold, 100k elixir, total 200k): skipped at 0 & 10 skips, attacked at 50!
    small_base = TargetInfo(gold=100_000, elixir=100_000, dark_elixir=0, town_hall_level=7)
    assert evaluate_target(small_base, _own(skips_so_far=0), cfg).attack is False
    assert evaluate_target(small_base, _own(skips_so_far=10), cfg).attack is False
    assert evaluate_target(small_base, _own(skips_so_far=50), cfg) == Decision(
        attack=True,
        score=200_000.0,
        reason="per-resource loot threshold met",
    )

    # Base with 249,999 total stays skipped even at 50 skips due to the explicit 250k floor.
    below_floor = TargetInfo(gold=249_999, elixir=0, dark_elixir=0, town_hall_level=7)
    assert evaluate_target(below_floor, _own(skips_so_far=50), cfg) == Decision(
        attack=False,
        score=249_999.0,
        reason="loot below thresholds",
    )


def test_max_skips_triggers_fallback_only_for_eligible_positive_loot() -> None:
    cfg = TargetConfig(max_skips=50)
    tiny_base = TargetInfo(gold=10_000, elixir=10_000, dark_elixir=0, town_hall_level=7)

    # At 49 skips (< 50): still skip.
    assert evaluate_target(tiny_base, _own(skips_so_far=49), cfg) == Decision(
        attack=False,
        score=20_000.0,
        reason="loot below thresholds",
    )
    # At exact 50 skips (>= 50), best_score_so_far=None, default fallback_min_score=0: attack.
    assert evaluate_target(tiny_base, _own(skips_so_far=50), cfg) == Decision(
        attack=True,
        score=20_000.0,
        reason="max skips reached (50 >= 50); fallback threshold met",
    )
    # Zero counted loot still skips even at max_skips.
    zero_base = TargetInfo(gold=0, elixir=0, dark_elixir=0, town_hall_level=7)
    assert evaluate_target(zero_base, _own(skips_so_far=50), cfg) == Decision(
        attack=False,
        score=0.0,
        reason="max skips reached (50 >= 50) but no counted loot",
    )
    # Hard filters (unreadable loot, TH too high) still skip even at max_skips.
    assert evaluate_target(TargetInfo(), _own(skips_so_far=50), cfg).attack is False
    assert (
        evaluate_target(TargetInfo(50_000, 50_000, 0, 10), _own(skips_so_far=50), cfg).attack
        is False
    )


def test_select_best_target_picks_highest_eligible_with_earliest_tie_break() -> None:
    own = _own(town_hall_level=7)
    cfg = TargetConfig(max_th_above=1)
    candidates = [
        TargetInfo(),  # unreadable -> ignored
        TargetInfo(500_000, 500_000, 0, 10),  # TH too high -> ignored
        TargetInfo(80_000, 70_000, 0, 7),  # score 150,000 (index 2)
        TargetInfo(100_000, 50_000, 0, 8),  # score 150,000 tie (index 3 -> loses to index 2)
        TargetInfo(90_000, 90_000, 200, 7),  # score 180,000 + 20,000 = 200,000 (index 4 -> winner)
    ]

    result = select_best_target(candidates, own, cfg)
    assert result == (
        4,
        Decision(
            attack=True, score=200_000.0, reason="best target so far (index 4, score 200,000)"
        ),
    )

    # Tie between index 0 and index 1 picks index 0 deterministically.
    tie_result = select_best_target(
        [TargetInfo(100_000, 0, 0, 7), TargetInfo(0, 100_000, 0, 7)],
        own,
        cfg,
    )
    assert tie_result is not None
    assert tie_result[0] == 0
    assert tie_result[1].score == 100_000.0

    # No eligible targets returns None.
    assert select_best_target([TargetInfo(), TargetInfo(0, 0, 0, 7)], own, cfg) is None
