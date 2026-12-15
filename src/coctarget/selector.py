"""Pure, deterministic farming target evaluation and best-so-far selection."""

from collections.abc import Sequence

from coctarget.models import DEFAULT_TARGET_CONFIG, Decision, OwnState, TargetConfig, TargetInfo
from coctarget.validation import validate_config, validate_own_state, validate_target

_RESOURCES = ("gold", "elixir", "dark_elixir")


def decayed_percent(skips_so_far: int, config: TargetConfig) -> float:
    """Return the active threshold percentage (0..100) after ``skips_so_far`` skips."""
    steps = skips_so_far // config.decay_step_skips
    reduced = 100.0 - steps * config.decay_percent_per_step
    return max(config.min_threshold_percent, reduced)


def decayed_threshold(
    start: int,
    explicit_floor: int | None,
    skips_so_far: int,
    config: TargetConfig,
) -> float:
    """Compute a single decayed threshold clamped to percentage and explicit floors."""
    pct = decayed_percent(skips_so_far, config)
    scaled = start * (pct / 100.0)
    if explicit_floor is not None:
        return max(scaled, float(explicit_floor))
    return scaled


def _is_resource_ignored(
    amount: int,
    capacity: int | None,
    config: TargetConfig,
) -> bool:
    if config.ignore_storage_fill_percent is None:
        return False
    if capacity is None or capacity <= 0:
        return False
    fill_percent = (amount / capacity) * 100.0
    return fill_percent >= config.ignore_storage_fill_percent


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


def _compute_score(
    loot: dict[str, int],
    counted: tuple[str, ...],
    config: TargetConfig,
) -> float:
    weights = _weights_map(config)
    return float(sum(loot[res] * weights[res] for res in counted))


def evaluate_target(
    target: TargetInfo,
    own: OwnState,
    config: TargetConfig = DEFAULT_TARGET_CONFIG,
) -> Decision:
    """Decide whether to attack or skip ``target`` given ``own`` state and ``config``.

    Pure and deterministic: performs no I/O, randomness, or clock access.
    """
    validate_target(target)
    validate_own_state(own)
    validate_config(config)

    # Rule 1: if all loot values are unreadable, always skip.
    if target.gold is None and target.elixir is None and target.dark_elixir is None:
        return Decision(attack=False, score=0.0, reason="loot unreadable")

    # Rule 3: exclude resources whose own storage is at or above the ignore threshold.
    counted = _counted_resources(own, config)
    loot = _target_loot_map(target)
    score = _compute_score(loot, counted, config)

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
        threshold = decayed_threshold(start_min, floor_min, own.skips_so_far, config)
        per_resource_results.append(loot[res] >= threshold)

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
        total_threshold = decayed_threshold(
            config.min_total_loot,
            config.min_total_loot_floor,
            own.skips_so_far,
            config,
        )
        total_min_met = score >= total_threshold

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

    # Max-skips fallback: accept any eligible village with positive counted loot.
    if config.max_skips is not None and own.skips_so_far >= config.max_skips:
        if score > 0.0:
            return Decision(
                attack=True,
                score=score,
                reason=(
                    f"max skips reached ({own.skips_so_far} >= {config.max_skips}); "
                    f"taking best available"
                ),
            )
        return Decision(
            attack=False,
            score=0.0,
            reason=(
                f"max skips reached ({own.skips_so_far} >= {config.max_skips}) but no counted loot"
            ),
        )

    return Decision(attack=False, score=score, reason="loot below thresholds")


def select_best_target(
    targets: Sequence[TargetInfo],
    own: OwnState,
    config: TargetConfig = DEFAULT_TARGET_CONFIG,
) -> tuple[int, Decision] | None:
    """Return ``(index, Decision)`` for the highest-scoring eligible target seen so far.

    Intended for the ``max_skips`` "take best seen so far" fallback. Villages
    with unreadable loot, disallowed Town Hall levels, or zero counted score are
    excluded. Ties are broken deterministically by earliest index.
    """
    validate_own_state(own)
    validate_config(config)

    best_index: int | None = None
    best_score = -1.0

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
        score = _compute_score(_target_loot_map(target), counted, config)
        if score <= 0.0:
            continue
        if score > best_score:
            best_score = score
            best_index = idx

    if best_index is None:
        return None
    return (
        best_index,
        Decision(
            attack=True,
            score=best_score,
            reason=f"best target so far (index {best_index}, score {best_score:,.0f})",
        ),
    )
