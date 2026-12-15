"""Pure upgrade ranking and budget-constrained selection powered by cocdata."""

from dataclasses import replace
from functools import lru_cache

from cocdata import GameData, ResourceType, load_game_data
from cocplan.candidates import (
    Bottleneck,
    Candidate,
    collect_candidates,
    detect_storage_bottlenecks,
    fill_ratio,
)
from cocplan.config import DEFAULT_PLANNER_CONFIG, PlannerConfig
from cocplan.models import UpgradeChoice, VillageState
from cocplan.validation import validate_config, validate_state

_SortKey = tuple[int, int, int, int, int, int, str, str]
_RankedEntry = tuple[_SortKey, UpgradeChoice, ResourceType | None]


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


def _action_phrase(cand: Candidate) -> str:
    if cand.is_new_build:
        return f"Build new {cand.building_name} (level 1)"
    return f"Upgrade {cand.building_name} ({cand.current_level} -> {cand.target_level})"


def _top_timed_costs_by_resource(
    affordable: list[Candidate],
    bottlenecks: dict[str, Bottleneck],
    config: PlannerConfig,
) -> dict[ResourceType, int]:
    """Find the single highest-priority timed upgrade cost per resource."""
    timed = [c for c in affordable if c.build_time_seconds > 0]
    timed.sort(
        key=lambda c: (
            0 if c.building_type in bottlenecks else 1,
            bottlenecks[c.building_type].target_group_idx
            if c.building_type in bottlenecks
            else config.building_rank(c.building_type)[0],
            bottlenecks[c.building_type].target_pos_in_group
            if c.building_type in bottlenecks
            else config.building_rank(c.building_type)[1],
            0 if c.is_new_build else 1,
            c.current_level,
            c.cost,
            c.building_type,
        )
    )
    costs: dict[ResourceType, int] = {}
    for cand in timed:
        costs.setdefault(cand.resource, cand.cost)
    return costs


def _rank_candidate(
    cand: Candidate,
    state: VillageState,
    config: PlannerConfig,
    bottlenecks: dict[str, Bottleneck],
    top_timed_costs: dict[ResourceType, int],
) -> _RankedEntry:
    """Assign priority tier, deterministic tie-breaker, and human-readable reason."""
    group_idx, pos_in_group, base_group = config.building_rank(cand.building_type)
    ratio = fill_ratio(state, cand.resource)
    action = _action_phrase(cand)
    res_label = cand.resource.replace("_", " ")
    sub_tier = 0

    if cand.building_type in bottlenecks:
        bn = bottlenecks[cand.building_type]
        bn_res = bn.resource.replace("_", " ")
        priority_group = "storage_bottleneck"
        tier = 1
        sub_tier = bn.target_group_idx
        pos_in_group = bn.target_pos_in_group
        reason = (
            f"{action}: {bn_res} capacity ({bn.current_capacity:,}) is too small for "
            f"{bn.target_name} level {bn.target_level} ({bn.required_cost:,} {bn_res})."
        )
    elif (
        cand.building_type == "wall"
        and cand.build_time_seconds == 0
        and cand.cost > 0
        and config.wall_overflow_before_last_builder
        and state.free_builders <= config.last_builder_threshold
        and ratio is not None
        and ratio >= config.wall_overflow_threshold
        and (
            cand.resource not in top_timed_costs
            or state.resource_amount(cand.resource) - cand.cost >= top_timed_costs[cand.resource]
        )
    ):
        priority_group = "wall_overflow"
        tier = 0
        reason = (
            f"{action}: {res_label} storage is {ratio:.0%} full with only "
            f"{state.free_builders} free builder(s); instant wall spend requires a free "
            f"builder to drain excess without occupying it."
        )
    elif cand.building_type == "town_hall":
        priority_group = "town_hall"
        tier = 2 + group_idx
        if config.max_before_town_hall:
            reason = (
                f"{action}: all required Town Hall {state.town_hall_level} buildings are "
                f"maxed and upgrade is affordable."
            )
        else:
            reason = (
                f"{action}: Town Hall upgrade allowed without full maxing "
                f"(max_before_town_hall=False)."
            )
    elif cand.building_type == "wall":
        tier = 2 + group_idx
        if cand.cost == 0:
            priority_group = "wall"
            reason = f"{action}: free instant wall placement (priority group 'wall')."
        elif ratio is not None and ratio >= config.wall_overflow_threshold:
            priority_group = "wall_overflow"
            reason = (
                f"{action}: {res_label} storage is {ratio:.0%} full "
                f"(>= {config.wall_overflow_threshold:.0%}), dumping surplus into walls."
            )
        else:
            priority_group = "wall"
            reason = (
                f"{action}: affordable low-priority wall upgrade ({cand.cost:,} {res_label}); "
                f"requires a free builder but does not occupy it."
            )
    else:
        priority_group = base_group
        tier = 2 + group_idx
        reason = (
            f"{action}: priority group '{priority_group}' "
            f"({cand.cost:,} {res_label}, {cand.build_time_seconds}s build time)."
        )

    sort_key: _SortKey = (
        tier,
        sub_tier,
        pos_in_group,
        0 if cand.is_new_build else 1,
        cand.current_level,
        cand.cost,
        cand.building_type,
        cand.instance_id or "",
    )
    choice = UpgradeChoice(
        building_type=cand.building_type,
        current_level=cand.current_level,
        target_level=cand.target_level,
        cost=cand.cost,
        resource=cand.resource,
        build_time_seconds=cand.build_time_seconds,
        priority_group=priority_group,
        reason=reason,
        instance_id=cand.instance_id,
    )
    return sort_key, choice, cand.fallback_resource


def _fallback_wall_reason(
    choice: UpgradeChoice,
    fallback: ResourceType,
    state: VillageState,
    config: PlannerConfig,
) -> tuple[str, str]:
    res_label = fallback.replace("_", " ")
    ratio = fill_ratio(state, fallback)
    action = f"Upgrade Wall ({choice.current_level} -> {choice.target_level})"
    if ratio is not None and ratio >= config.wall_overflow_threshold:
        return (
            "wall_overflow",
            f"{action}: primary resource spent by higher-priority upgrade; using {res_label} "
            f"({ratio:.0%} full, >= {config.wall_overflow_threshold:.0%}) for instant wall spend.",
        )
    return (
        "wall",
        f"{action}: primary resource spent by higher-priority upgrade; using {res_label} "
        f"({choice.cost:,} {res_label}); requires a free builder but does not occupy it.",
    )


def _select_within_budget_and_builders(
    ranked_entries: list[_RankedEntry],
    state: VillageState,
    config: PlannerConfig,
) -> list[UpgradeChoice]:
    """Select ranked choices that fit jointly into remaining resources and free builders.

    Requires ``state.free_builders >= 1`` (enforced by ``plan_upgrades``). Timed
    upgrades (``build_time_seconds > 0``) consume one builder slot each; instant
    upgrades (``build_time_seconds == 0``, such as walls) require a free builder
    to start but do not occupy a builder slot. Dual-resource walls fall back to
    their alternative resource if a higher-priority choice exhausted the primary
    resource.
    """
    remaining_budget: dict[ResourceType, int] = {
        "gold": state.gold,
        "elixir": state.elixir,
        "dark_elixir": state.dark_elixir,
    }
    remaining_builders = state.free_builders
    selected: list[UpgradeChoice] = []

    for _, choice, fallback in ranked_entries:
        chosen = choice
        if chosen.cost > remaining_budget[chosen.resource]:
            if fallback is not None and chosen.cost <= remaining_budget[fallback]:
                group, reason = _fallback_wall_reason(chosen, fallback, state, config)
                chosen = replace(
                    chosen,
                    resource=fallback,
                    priority_group=group,
                    reason=reason,
                )
            else:
                continue

        if chosen.build_time_seconds > 0:
            if remaining_builders <= 0:
                continue
            remaining_builders -= 1

        remaining_budget[chosen.resource] -= chosen.cost
        selected.append(chosen)

    return selected


def plan_upgrades(
    state: VillageState,
    game_data: GameData,
    config: PlannerConfig = DEFAULT_PLANNER_CONFIG,
) -> list[UpgradeChoice]:
    """Return ranked affordable upgrade recommendations for ``state`` (pure function).

    When ``state.free_builders == 0``, returns an empty list: even instant
    0-second wall upgrades require at least one free builder to trigger in-game,
    although they do not occupy that builder afterward.
    """
    validate_config(config, game_data)
    busy_indices, active_new_builds = validate_state(state, game_data)
    if state.free_builders <= 0:
        return []

    affordable = collect_candidates(
        state,
        game_data,
        config,
        busy_indices,
        active_new_builds,
        require_affordable=True,
    )
    if not affordable:
        return []

    bottlenecks = detect_storage_bottlenecks(
        state, game_data, config, busy_indices, active_new_builds
    )
    top_timed_costs = _top_timed_costs_by_resource(affordable, bottlenecks, config)

    ranked = [
        _rank_candidate(cand, state, config, bottlenecks, top_timed_costs) for cand in affordable
    ]
    ranked.sort(key=lambda item: item[0])
    return _select_within_budget_and_builders(ranked, state, config)


def next_upgrades(
    state: VillageState,
    *,
    game_data: GameData | None = None,
    config: PlannerConfig | None = None,
) -> list[UpgradeChoice]:
    """Return ranked affordable upgrade recommendations for ``state``."""
    data = _default_game_data() if game_data is None else game_data
    cfg = DEFAULT_PLANNER_CONFIG if config is None else config
    return plan_upgrades(state, data, cfg)
