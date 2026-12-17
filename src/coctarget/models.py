"""Data models for farming target selection."""

from dataclasses import dataclass

from coctarget.validation import validate_config


@dataclass(frozen=True, slots=True)
class TargetInfo:
    """Observed loot and Town Hall level of a candidate opponent village.

    Any unreadable OCR value is represented as ``None``.
    """

    gold: int | None = None
    elixir: int | None = None
    dark_elixir: int | None = None
    town_hall_level: int | None = None


@dataclass(frozen=True, slots=True)
class OwnState:
    """Current resource balances, capacities, Town Hall, and search state.

    A storage capacity of ``0`` means the resource cannot be stored and is
    ignored; ``None`` means the capacity is unknown. ``best_score_so_far``
    tracks the highest score among non-Town-Hall-blocked villages seen so far
    in this search and is maintained by the caller.
    """

    town_hall_level: int
    gold: int
    elixir: int
    dark_elixir: int = 0
    gold_capacity: int | None = None
    elixir_capacity: int | None = None
    dark_elixir_capacity: int | None = None
    skips_so_far: int = 0
    best_score_so_far: float | None = None


@dataclass(frozen=True, slots=True)
class TargetConfig:
    """Configurable thresholds, weights, decay, and filters for target selection.

    Attack condition (Rule 4):
        A readable, Town-Hall-allowed village is attacked when either the
        per-resource loot minimum(s) are met **or** ``min_total_loot`` is met.
        A minimum of ``0`` is an active zero threshold, not disabled; only
        ``None`` disables a minimum. ``min_total_loot`` is compared against the
        weighted ``score``, not the raw sum of resources. Resource weights apply
        only to ``score`` and ``min_total_loot``, not to per-resource minimums.
        When ``require_all_resource_mins`` is ``True`` (default), every counted
        resource with a non-``None`` minimum must meet its decayed minimum; when
        ``False``, any single counted resource meeting its decayed minimum
        triggers an attack.

    Threshold decay (Rule 5):
        Every ``decay_step_skips`` skips, all active minimums are reduced
        linearly by ``decay_percent_per_step`` percent of their starting value,
        clamped at ``min_threshold_percent`` (and any explicit ``*_floor``).

    Full-storage ignore (Rule 3):
        Rule 3 excludes a resource when storage fill is greater than or equal to
        (``>=``) ``ignore_storage_fill_percent`` (and capacity ``> 0``); a
        capacity of ``0`` always excludes the resource because it cannot be
        stored. Excluded resources are omitted from both minimum checks and
        ``score``.

    Max-skips fallback:
        Once ``skips_so_far >= max_skips``, an eligible village is attacked if
        and only if ``score > 0``, ``score >= fallback_min_score``, and
        ``best_score_so_far`` is ``None`` or
        ``score >= fallback_best_fraction * best_score_so_far``.
    """

    min_gold: int | None = 100_000
    min_elixir: int | None = 100_000
    min_dark_elixir: int | None = None
    min_total_loot: int | None = 250_000
    min_gold_floor: int | None = None
    min_elixir_floor: int | None = None
    min_dark_elixir_floor: int | None = None
    min_total_loot_floor: int | None = None
    require_all_resource_mins: bool = True
    weight_gold: float = 1.0
    weight_elixir: float = 1.0
    weight_dark_elixir: float = 100.0
    max_th_above: int | None = 1
    decay_step_skips: int = 10
    decay_percent_per_step: float = 10.0
    min_threshold_percent: float = 50.0
    max_skips: int | None = 50
    ignore_storage_fill_percent: float | None = 95.0
    fallback_min_score: float = 0.0
    fallback_best_fraction: float = 0.8

    def __post_init__(self) -> None:
        validate_config(self)


@dataclass(frozen=True, slots=True)
class Decision:
    """Evaluation outcome for a single candidate opponent village.

    A ``reason`` of ``"all own storages full"`` signals the caller to abort the
    search.
    """

    attack: bool
    score: float
    reason: str


DEFAULT_TARGET_CONFIG = TargetConfig()
