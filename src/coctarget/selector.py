"""Pure, deterministic farming target evaluation and offline target ranking."""

from collections.abc import Sequence
from fractions import Fraction

from coctarget.models import DEFAULT_TARGET_CONFIG, Decision, OwnState, TargetConfig, TargetInfo
from coctarget.validation import validate_config, validate_own_state, validate_target


def _decayed_percent_exact(skips_so_far: int, config: TargetConfig) -> Fraction:
    steps = skips_so_far // config.decay_step_skips
    reduced = Fraction(100) - steps * Fraction(str(config.decay_percent_per_step))
    return max(Fraction(str(config.min_threshold_percent)), reduced)


def decayed_percent(skips_so_far: int, config: TargetConfig) -> float:
    """Return the active threshold percentage (0..100) after ``skips_so_far`` skips."""
    return float(_decayed_percent_exact(skips_so_far, config))


def _decayed_threshold_exact(
    start: int,
    explicit_floor: int | None,
    skips_so_far: int,
    config: TargetConfig,
) -> Fraction:
    pct = _decayed_percent_exact(skips_so_far, config)
    scaled = Fraction(start) * pct / Fraction(100)
    if explicit_floor is not None:
        return max(scaled, Fraction(explicit_floor))
    return scaled


def decayed_threshold(
    start: int,
    explicit_floor: int | None,
    skips_so_far: int,
    config: TargetConfig,
) -> float:
    """Compute a single decayed threshold clamped to percentage and explicit floors."""
    return float(_decayed_threshold_exact(start, explicit_floor, skips_so_far, config))


def _is_resource_ignored(
    amount: int,
    capacity: int | None,
    config: TargetConfig,
) -> bool:
    if capacity is None:
        return False
    if capacity == 0:
        return True
    if config.ignore_storage_fill_percent is None:
        return False
    return Fraction(amount * 100, capacity) >= Fraction(str(config.ignore_storage_fill_percent))


def _counted_resources(own: OwnState, config: TargetConfig) -> tuple[str, ...]:
    pairs = (
        ("gold", own.gold, own.gold_capacity),
        ("elixir", own.elixir, own.elixir_capacity),
        ("dark_elixir", own.dark_elixir, own.dark_elixir_capacity),
    )
    return tuple(
        name
        for name, amount, capacity in pairs
        if not _is_resource_ignored(amount, capacity, config)
    )


def _target_loot_map(target: TargetInfo) -> dict[str, int]:
    return {
        "gold": 0 if target.gold is None else target.gold,
        "elixir": 0 if target.elixir is None else target.elixir,
        "dark_elixir": 0 if target.dark_elixir is None else target.dark_elixir,
    }


def _weights_map(config: TargetConfig) -> dict[str, float]:
    return {
        "gold": float(config.weight_gold),
        "elixir": float(config.weight_elixir),
        "dark_elixir": float(config.weight_dark_elixir),
    }


def _resource_min_spec(config: TargetConfig) -> dict[str, tuple[int | None, int | None]]:
    return {
        "gold": (config.min_gold, config.min_gold_floor),
        "elixir": (config.min_elixir, config.min_elixir_floor),
        "dark_elixir": (config.min_dark_elixir, config.min_dark_elixir_floor),
    }


def _compute_score_exact(
    loot: dict[str, int],
    counted: tuple[str, ...],
    config: TargetConfig,
) -> Fraction:
    weights = _weights_map(config)
    return sum(
        (Fraction(loot[res]) * Fraction(str(weights[res])) for res in counted),
        start=Fraction(0),
    )


def evaluate_target(
    target: TargetInfo,
    own: OwnState,
    config: TargetConfig = DEFAULT_TARGET_CONFIG,
) -> Decision:
    """Decide whether to attack or skip ``target`` given ``own`` state and ``config``.

    Pure and deterministic: performs no I/O, randomness, or clock access.
    A ``reason`` of ``"all own storages full"`` signals the caller to abort the
    search.
    """
    validate_target(target)
    validate_own_state(own)
    validate_config(config)

    # Rule 1: if all loot values are unreadable, always skip.
    if target.gold is None and target.elixir is None and target.dark_elixir is None:
        return Decision(attack=False, score=0.0, reason="loot unreadable")

    # Rule 3: exclude resources that cannot be stored or are at/above the ignore threshold.
    counted = _counted_resources(own, config)
    loot = _target_loot_map(target)
    exact_score = _compute_score_exact(loot, counted, config)
    score = float(exact_score)

    # Rule 2: skip if opponent Town Hall exceeds own + allowed difference.
    if config.max_th_above is not None and target.town_hall_level is not None:
        max_allowed_th = own.town_hall_level + config.max_th_above
        if target.town_hall_level > max_allowed_th:
            return Decision(
                attack=False,
                score=score,
                reason=f"opponent town hall too high ({target.town_hall_level} > {max_allowed_th})",
            )

    if not counted:
        return Decision(attack=False, score=0.0, reason="all own storages full")

    # Rules 4 & 5: evaluate decayed per-resource and total loot thresholds.
    min_specs = _resource_min_spec(config)
    per_resource_results: list[bool] = []
    for res in counted:
        start_min, floor_min = min_specs[res]
        if start_min is None:
            continue
        threshold = _decayed_threshold_exact(start_min, floor_min, own.skips_so_far, config)
        per_resource_results.append(Fraction(loot[res]) >= threshold)

    if per_resource_results:
        resource_min_met = (
            all(per_resource_results)
            if config.require_all_resource_mins
            else any(per_resource_results)
        )
    else:
        resource_min_met = False

    total_min_met = False
    if config.min_total_loot is not None:
        total_threshold = _decayed_threshold_exact(
            config.min_total_loot,
            config.min_total_loot_floor,
            own.skips_so_far,
            config,
        )
        total_min_met = exact_score >= total_threshold

    if resource_min_met and total_min_met:
        return Decision(
            attack=True,
            score=score,
            reason="per-resource and total loot thresholds met",
        )
    if resource_min_met:
        return Decision(attack=True, score=score, reason="per-resource loot threshold met")
    if total_min_met:
        return Decision(attack=True, score=score, reason="total loot threshold met")

    # Max-skips fallback: require positive score meeting both hard floor and best-seen fraction.
    if config.max_skips is not None and own.skips_so_far >= config.max_skips:
        if exact_score <= 0:
            return Decision(
                attack=False,
                score=0.0,
                reason=(
                    f"max skips reached ({own.skips_so_far} >= {config.max_skips}) "
                    "but no counted loot"
                ),
            )
        min_ok = exact_score >= Fraction(str(config.fallback_min_score))
        best_ok = own.best_score_so_far is None or exact_score >= (
            Fraction(str(config.fallback_best_fraction)) * Fraction(str(own.best_score_so_far))
        )
        if min_ok and best_ok:
            return Decision(
                attack=True,
                score=score,
                reason=(
                    f"max skips reached ({own.skips_so_far} >= {config.max_skips}); "
                    "fallback threshold met"
                ),
            )
        return Decision(
            attack=False,
            score=score,
            reason=(
                f"max skips reached ({own.skips_so_far} >= {config.max_skips}); "
                "score below fallback threshold"
            ),
        )

    return Decision(attack=False, score=score, reason="loot below thresholds")


def select_best_target(
    targets: Sequence[TargetInfo],
    own: OwnState,
    config: TargetConfig = DEFAULT_TARGET_CONFIG,
) -> tuple[int, Decision] | None:
    """Return ``(index, Decision)`` for the highest-scoring eligible target in ``targets``.

    For offline evaluation and analysis only—not for live in-game search, where
    only one village is visible at a time and earlier villages cannot be
    revisited. Villages with unreadable loot, disallowed Town Hall levels, or
    zero counted score are excluded. Ties are broken deterministically by
    earliest index.
    """
    validate_own_state(own)
    validate_config(config)

    best_index: int | None = None
    best_score_exact = Fraction(-1)

    for idx, target in enumerate(targets):
        validate_target(target)
        if target.gold is None and target.elixir is None and target.dark_elixir is None:
            continue
        if (
            config.max_th_above is not None
            and target.town_hall_level is not None
            and target.town_hall_level > own.town_hall_level + config.max_th_above
        ):
            continue
        counted = _counted_resources(own, config)
        if not counted:
            continue
        score_exact = _compute_score_exact(_target_loot_map(target), counted, config)
        if score_exact <= 0:
            continue
        if score_exact > best_score_exact:
            best_score_exact = score_exact
            best_index = idx

    if best_index is None:
        return None
    best_score = float(best_score_exact)
    return (
        best_index,
        Decision(
            attack=True,
            score=best_score,
            reason=f"best target so far (index {best_index}, score {best_score:,.0f})",
        ),
    )
