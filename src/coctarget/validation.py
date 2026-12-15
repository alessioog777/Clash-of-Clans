"""Strict input validation for coctarget models (stdlib only)."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from coctarget.models import OwnState, TargetConfig, TargetInfo


def _require_non_negative_int(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer, got {value!r}")
    return value


def _require_positive_int(value: object, name: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be an integer >= 1, got {value!r}")
    return value


def _require_optional_non_negative_int(value: object, name: str) -> int | None:
    if value is None:
        return None
    return _require_non_negative_int(value, name)


def _require_optional_positive_int(value: object, name: str) -> int | None:
    if value is None:
        return None
    return _require_positive_int(value, name)


def _require_non_negative_float(value: object, name: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0.0:
        raise ValueError(f"{name} must be a finite number >= 0, got {value!r}")
    return float(value)


def _require_optional_non_negative_float(value: object, name: str) -> float | None:
    if value is None:
        return None
    return _require_non_negative_float(value, name)


def _require_unit_fraction(value: object, name: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or not (0.0 <= value <= 1.0):
        raise ValueError(f"{name} must be a finite fraction between 0 and 1, got {value!r}")
    return float(value)


def _require_percent(value: object, name: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or not (0.0 <= value <= 100.0):
        raise ValueError(f"{name} must be a finite percentage between 0 and 100, got {value!r}")
    return float(value)


def _require_optional_percent(value: object, name: str) -> float | None:
    if value is None:
        return None
    return _require_percent(value, name)


def _validate_floor(
    start: int | None,
    floor: int | None,
    start_name: str,
    floor_name: str,
) -> None:
    if floor is None:
        return
    if start is None:
        raise ValueError(f"{floor_name} cannot be set when {start_name} is None")
    if floor > start:
        raise ValueError(f"{floor_name} ({floor}) cannot exceed {start_name} ({start})")


def validate_target(target: TargetInfo) -> None:
    """Validate all fields on a ``TargetInfo`` instance."""
    _require_optional_non_negative_int(target.gold, "TargetInfo.gold")
    _require_optional_non_negative_int(target.elixir, "TargetInfo.elixir")
    _require_optional_non_negative_int(target.dark_elixir, "TargetInfo.dark_elixir")
    _require_optional_positive_int(target.town_hall_level, "TargetInfo.town_hall_level")


def validate_own_state(own: OwnState) -> None:
    """Validate all fields on an ``OwnState`` instance."""
    _require_positive_int(own.town_hall_level, "OwnState.town_hall_level")
    _require_non_negative_int(own.gold, "OwnState.gold")
    _require_non_negative_int(own.elixir, "OwnState.elixir")
    _require_non_negative_int(own.dark_elixir, "OwnState.dark_elixir")
    _require_optional_non_negative_int(own.gold_capacity, "OwnState.gold_capacity")
    _require_optional_non_negative_int(own.elixir_capacity, "OwnState.elixir_capacity")
    _require_optional_non_negative_int(own.dark_elixir_capacity, "OwnState.dark_elixir_capacity")
    _require_non_negative_int(own.skips_so_far, "OwnState.skips_so_far")
    _require_optional_non_negative_float(own.best_score_so_far, "OwnState.best_score_so_far")


def validate_config(config: TargetConfig) -> None:
    """Validate all fields and cross-field constraints on a ``TargetConfig``."""
    min_gold = _require_optional_non_negative_int(config.min_gold, "TargetConfig.min_gold")
    min_elixir = _require_optional_non_negative_int(config.min_elixir, "TargetConfig.min_elixir")
    min_de = _require_optional_non_negative_int(
        config.min_dark_elixir, "TargetConfig.min_dark_elixir"
    )
    min_total = _require_optional_non_negative_int(
        config.min_total_loot, "TargetConfig.min_total_loot"
    )

    floor_gold = _require_optional_non_negative_int(
        config.min_gold_floor, "TargetConfig.min_gold_floor"
    )
    floor_elixir = _require_optional_non_negative_int(
        config.min_elixir_floor, "TargetConfig.min_elixir_floor"
    )
    floor_de = _require_optional_non_negative_int(
        config.min_dark_elixir_floor, "TargetConfig.min_dark_elixir_floor"
    )
    floor_total = _require_optional_non_negative_int(
        config.min_total_loot_floor, "TargetConfig.min_total_loot_floor"
    )

    _validate_floor(min_gold, floor_gold, "min_gold", "min_gold_floor")
    _validate_floor(min_elixir, floor_elixir, "min_elixir", "min_elixir_floor")
    _validate_floor(min_de, floor_de, "min_dark_elixir", "min_dark_elixir_floor")
    _validate_floor(min_total, floor_total, "min_total_loot", "min_total_loot_floor")

    if type(config.require_all_resource_mins) is not bool:
        raise ValueError(
            f"TargetConfig.require_all_resource_mins must be a bool, "
            f"got {config.require_all_resource_mins!r}"
        )

    _require_non_negative_float(config.weight_gold, "TargetConfig.weight_gold")
    _require_non_negative_float(config.weight_elixir, "TargetConfig.weight_elixir")
    _require_non_negative_float(config.weight_dark_elixir, "TargetConfig.weight_dark_elixir")
    _require_optional_non_negative_int(config.max_th_above, "TargetConfig.max_th_above")
    _require_positive_int(config.decay_step_skips, "TargetConfig.decay_step_skips")
    _require_percent(config.decay_percent_per_step, "TargetConfig.decay_percent_per_step")
    _require_percent(config.min_threshold_percent, "TargetConfig.min_threshold_percent")
    _require_optional_non_negative_int(config.max_skips, "TargetConfig.max_skips")
    _require_optional_percent(
        config.ignore_storage_fill_percent, "TargetConfig.ignore_storage_fill_percent"
    )
    _require_non_negative_float(config.fallback_min_score, "TargetConfig.fallback_min_score")
    _require_unit_fraction(config.fallback_best_fraction, "TargetConfig.fallback_best_fraction")
