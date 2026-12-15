"""Pure upgrade planning logic powered by cocdata."""

from dataclasses import dataclass
from functools import lru_cache

from cocdata import BuildingLevel, GameData, ResourceType, load_game_data
from cocplan.config import DEFAULT_PLANNER_CONFIG, PlannerConfig
from cocplan.models import ActiveUpgrade, BuildingInstance, UpgradeChoice, VillageState


@dataclass(frozen=True, slots=True)
class _Candidate:
    """Internal candidate before final ranking and reason formatting."""

    building_type: str
    building_name: str
    current_level: int
    target_level: int
    cost: int
    resource: ResourceType
    build_time_seconds: int
    instance_id: str | None
    is_new_build: bool


@dataclass(frozen=True, slots=True)
class _Bottleneck:
    """A high-priority pending upgrade blocked by current storage capacity."""

    target_name: str
    target_level: int
    required_cost: int
    current_capacity: int
    resource: ResourceType
    target_group_idx: int
    target_pos_in_group: int


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


def _validate_state(state: VillageState, game_data: GameData) -> None:
    if state.town_hall_level not in game_data.town_hall_limits:
        raise ValueError(f"Unsupported town_hall_level: {state.town_hall_level}")
    if state.gold < 0 or state.elixir < 0 or state.dark_elixir < 0:
        raise ValueError("Resource amounts must be non-negative")
    if state.gold_capacity < 0 or state.elixir_capacity < 0 or state.dark_elixir_capacity < 0:
        raise ValueError("Storage capacities must be non-negative")
    if state.free_builders < 0:
        raise ValueError("free_builders must be non-negative")

    for building in state.buildings:
        if building.building_type not in game_data.buildings:
            raise ValueError(f"Unknown building_type in village: {building.building_type!r}")
        if building.level < 1:
            raise ValueError(f"Building level must be >= 1, got {building.level}")

    for active in state.active_upgrades:
        if active.building_type not in game_data.buildings:
            raise ValueError(f"Unknown building_type in active_upgrades: {active.building_type!r}")
        if active.target_level < 1:
            raise ValueError(f"ActiveUpgrade target_level must be >= 1, got {active.target_level}")
        if active.remaining_seconds < 0:
            raise ValueError("ActiveUpgrade remaining_seconds must be non-negative")


def _mark_busy_buildings(
    buildings: tuple[BuildingInstance, ...],
    active_upgrades: tuple[ActiveUpgrade, ...],
) -> tuple[set[int], dict[str, int]]:
    """Return indices of busy existing buildings and counts of in-progress new constructions."""
    busy_indices: set[int] = set()
    active_new_builds: dict[str, int] = {}

    for active in active_upgrades:
        if active.target_level == 1:
            active_new_builds[active.building_type] = (
                active_new_builds.get(active.building_type, 0) + 1
            )
            continue

        matched_index: int | None = None
        if active.instance_id is not None:
            for idx, inst in enumerate(buildings):
                if (
                    idx not in busy_indices
                    and inst.building_type == active.building_type
                    and inst.instance_id == active.instance_id
                ):
                    matched_index = idx
                    break

        if matched_index is None:
            for idx, inst in enumerate(buildings):
                if (
                    idx not in busy_indices
                    and inst.building_type == active.building_type
                    and inst.level == active.target_level - 1
                ):
                    matched_index = idx
                    break

        if matched_index is not None:
            busy_indices.add(matched_index)

    return busy_indices, active_new_builds


def _available_resources_for_level(
    lvl: BuildingLevel,
    state: VillageState,
    *,
    require_affordable: bool,
) -> list[ResourceType]:
    """Return eligible payment resources for a building level (ordered by highest fill ratio)."""
    resources: list[ResourceType] = [lvl.resource]
    if lvl.alt_resource is not None and lvl.alt_resource != lvl.resource:
        resources.append(lvl.alt_resource)

    if require_affordable:
        resources = [res for res in resources if state.resource_amount(res) >= lvl.cost]

    def _fill_ratio(res: ResourceType) -> float:
        cap = state.resource_capacity(res)
        return state.resource_amount(res) / cap if cap > 0 else 0.0

    resources.sort(key=_fill_ratio, reverse=True)
    return resources


def _is_village_maxed_for_th(
    state: VillageState,
    game_data: GameData,
    config: PlannerConfig,
) -> bool:
    """Return True if all required non-Town-Hall buildings are built and maxed for current TH."""
    th_limits = game_data.town_hall_limits[state.town_hall_level].buildings
    by_type: dict[str, list[BuildingInstance]] = {}
    for inst in state.buildings:
        by_type.setdefault(inst.building_type, []).append(inst)

    for btype, limit in th_limits.items():
        if btype == "town_hall" or limit.max_count == 0:
            continue
        if btype == "wall" and not config.require_max_walls_before_town_hall:
            continue
        instances = by_type.get(btype, [])
        if len(instances) < limit.max_count:
            return False
        if any(inst.level < limit.max_level for inst in instances):
            return False
    return True


def _collect_candidates(
    state: VillageState,
    game_data: GameData,
    config: PlannerConfig,
    *,
    require_affordable: bool,
) -> list[_Candidate]:
    """Collect allowed construction/upgrade candidates for the village's current TH level."""
    th_limits = game_data.town_hall_limits[state.town_hall_level].buildings
    busy_indices, active_new_builds = _mark_busy_buildings(state.buildings, state.active_upgrades)
    town_hall_upgrading = any(a.building_type == "town_hall" for a in state.active_upgrades)

    by_type: dict[str, list[tuple[int, BuildingInstance]]] = {}
    for idx, inst in enumerate(state.buildings):
        by_type.setdefault(inst.building_type, []).append((idx, inst))

    candidates: list[_Candidate] = []
    seen_slots: set[tuple[str, int, ResourceType]] = set()

    for btype, limit in th_limits.items():
        if btype == "town_hall" or limit.max_count == 0:
            continue
        bdef = game_data.buildings[btype]
        existing = by_type.get(btype, [])
        total_owned = len(existing) + active_new_builds.get(btype, 0)

        # New construction (0 -> 1) if under the Town Hall count limit.
        if total_owned < limit.max_count:
            lvl1 = bdef.get_level(1)
            if lvl1.town_hall_required <= state.town_hall_level:
                for res in _available_resources_for_level(
                    lvl1, state, require_affordable=require_affordable
                ):
                    key = (btype, 0, res)
                    if key not in seen_slots:
                        seen_slots.add(key)
                        candidates.append(
                            _Candidate(
                                building_type=btype,
                                building_name=bdef.name,
                                current_level=0,
                                target_level=1,
                                cost=lvl1.cost,
                                resource=res,
                                build_time_seconds=lvl1.build_time_seconds,
                                instance_id=None,
                                is_new_build=True,
                            )
                        )
                    if btype == "wall":
                        break

        # Upgrades of existing idle buildings (level -> level + 1).
        idle_instances = [inst for idx, inst in existing if idx not in busy_indices]
        idle_instances.sort(key=lambda inst: (inst.level, inst.instance_id or ""))
        for inst in idle_instances:
            next_level = inst.level + 1
            if next_level > limit.max_level or next_level > len(bdef.levels):
                continue
            next_def = bdef.get_level(next_level)
            if next_def.town_hall_required > state.town_hall_level:
                continue
            for res in _available_resources_for_level(
                next_def, state, require_affordable=require_affordable
            ):
                key = (btype, inst.level, res)
                if key not in seen_slots:
                    seen_slots.add(key)
                    candidates.append(
                        _Candidate(
                            building_type=btype,
                            building_name=bdef.name,
                            current_level=inst.level,
                            target_level=next_level,
                            cost=next_def.cost,
                            resource=res,
                            build_time_seconds=next_def.build_time_seconds,
                            instance_id=inst.instance_id,
                            is_new_build=False,
                        )
                    )
            if btype == "wall":
                break

    # Town Hall upgrade (current TH -> TH + 1).
    th_def = game_data.buildings["town_hall"]
    next_th = state.town_hall_level + 1
    if not town_hall_upgrading and next_th <= len(th_def.levels):
        th_ready = (not config.max_before_town_hall) or _is_village_maxed_for_th(
            state, game_data, config
        )
        if th_ready:
            th_next = th_def.get_level(next_th)
            if th_next.town_hall_required <= state.town_hall_level:
                for res in _available_resources_for_level(
                    th_next, state, require_affordable=require_affordable
                ):
                    candidates.append(
                        _Candidate(
                            building_type="town_hall",
                            building_name=th_def.name,
                            current_level=state.town_hall_level,
                            target_level=next_th,
                            cost=th_next.cost,
                            resource=res,
                            build_time_seconds=th_next.build_time_seconds,
                            instance_id=None,
                            is_new_build=False,
                        )
                    )

    return candidates


def _detect_storage_bottlenecks(
    state: VillageState,
    game_data: GameData,
    config: PlannerConfig,
) -> dict[str, _Bottleneck]:
    """Identify storage buildings that block the highest-priority pending upgrade per resource."""
    if not config.storage_bottleneck_enabled:
        return {}

    pending = _collect_candidates(state, game_data, config, require_affordable=False)
    pending_non_wall = [cand for cand in pending if cand.building_type != "wall"]
    pending_non_wall.sort(
        key=lambda c: (
            len(config.priority_groups)
            if c.building_type == "town_hall"
            else config.building_rank(c.building_type)[0],
            config.building_rank(c.building_type)[1],
            c.current_level,
            c.cost,
            c.building_type,
        )
    )

    bottlenecks: dict[str, _Bottleneck] = {}
    for cand in pending_non_wall:
        storage_btype = config.storage_building_for(cand.resource)
        if storage_btype is None or storage_btype in bottlenecks:
            continue
        if cand.building_type == storage_btype:
            continue
        cap = state.resource_capacity(cand.resource)
        if cand.cost > cap:
            tgt_group_idx = (
                len(config.priority_groups)
                if cand.building_type == "town_hall"
                else config.building_rank(cand.building_type)[0]
            )
            tgt_pos = config.building_rank(cand.building_type)[1]
            bottlenecks[storage_btype] = _Bottleneck(
                target_name=cand.building_name,
                target_level=cand.target_level,
                required_cost=cand.cost,
                current_capacity=cap,
                resource=cand.resource,
                target_group_idx=tgt_group_idx,
                target_pos_in_group=tgt_pos,
            )
    return bottlenecks


def _fill_ratio(state: VillageState, resource: ResourceType) -> float:
    cap = state.resource_capacity(resource)
    return state.resource_amount(resource) / cap if cap > 0 else 0.0


def _action_phrase(cand: _Candidate) -> str:
    if cand.is_new_build:
        return f"Build new {cand.building_name} (level 1)"
    return f"Upgrade {cand.building_name} ({cand.current_level} -> {cand.target_level})"


def plan_upgrades(
    state: VillageState,
    game_data: GameData,
    config: PlannerConfig = DEFAULT_PLANNER_CONFIG,
) -> list[UpgradeChoice]:
    """Return ranked affordable upgrade recommendations for ``state`` (pure function)."""
    _validate_state(state, game_data)
    if state.free_builders <= 0:
        return []

    affordable = _collect_candidates(state, game_data, config, require_affordable=True)
    if not affordable:
        return []

    bottlenecks = _detect_storage_bottlenecks(state, game_data, config)

    # Identify top timed upgrade per resource so instant wall dumps never starve it.
    timed_candidates = [c for c in affordable if c.build_time_seconds > 0]
    timed_candidates.sort(
        key=lambda c: (
            0 if c.building_type in bottlenecks else 1,
            len(config.priority_groups)
            if c.building_type == "town_hall"
            else config.building_rank(c.building_type)[0],
            config.building_rank(c.building_type)[1],
            c.current_level,
            c.cost,
            c.building_type,
        )
    )
    top_timed_cost_by_resource: dict[ResourceType, int] = {}
    for timed in timed_candidates:
        top_timed_cost_by_resource.setdefault(timed.resource, timed.cost)

    ranked: list[tuple[tuple[int, int, int, int, int, int, str, str], UpgradeChoice]] = []
    num_groups = len(config.priority_groups)

    for cand in affordable:
        group_idx, pos_in_group, base_group = config.building_rank(cand.building_type)
        fill = _fill_ratio(state, cand.resource)
        action = _action_phrase(cand)
        sub_tier = 0

        if cand.building_type in bottlenecks:
            bn = bottlenecks[cand.building_type]
            priority_group = "storage_bottleneck"
            tier = 1
            sub_tier = bn.target_group_idx
            pos_in_group = bn.target_pos_in_group
            reason = (
                f"{action}: {bn.resource.replace('_', ' ')} capacity ({bn.current_capacity:,}) "
                f"is too small for {bn.target_name} level {bn.target_level} "
                f"({bn.required_cost:,} {bn.resource.replace('_', ' ')})."
            )
        elif (
            cand.building_type == "wall"
            and cand.build_time_seconds == 0
            and config.wall_overflow_before_last_builder
            and state.free_builders <= config.last_builder_threshold
            and fill >= config.wall_overflow_threshold
            and (
                cand.resource not in top_timed_cost_by_resource
                or state.resource_amount(cand.resource) - cand.cost
                >= top_timed_cost_by_resource[cand.resource]
            )
        ):
            priority_group = "wall_overflow"
            tier = 0
            reason = (
                f"{action}: {cand.resource.replace('_', ' ')} storage is {fill:.0%} full with "
                f"only {state.free_builders} free builder(s); instant wall spend drains excess "
                f"without occupying the builder."
            )
        elif cand.building_type == "town_hall":
            priority_group = "town_hall"
            tier = 2 + num_groups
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
            priority_group = "wall_overflow" if fill >= config.wall_overflow_threshold else "wall"
            tier = 2 + group_idx
            if fill >= config.wall_overflow_threshold:
                reason = (
                    f"{action}: {cand.resource.replace('_', ' ')} storage is {fill:.0%} full "
                    f"(>= {config.wall_overflow_threshold:.0%}), dumping surplus into walls."
                )
            else:
                reason = (
                    f"{action}: affordable low-priority wall upgrade available to keep a builder "
                    f"from idling."
                )
        else:
            priority_group = base_group
            tier = 2 + group_idx
            reason = (
                f"{action}: priority group '{priority_group}' "
                f"({cand.cost:,} {cand.resource.replace('_', ' ')}, "
                f"{cand.build_time_seconds}s build time)."
            )

        sort_key = (
            tier,
            sub_tier,
            pos_in_group,
            0 if cand.is_new_build else 1,
            cand.current_level,
            cand.cost,
            cand.building_type,
            cand.instance_id or "",
        )
        ranked.append(
            (
                sort_key,
                UpgradeChoice(
                    building_type=cand.building_type,
                    current_level=cand.current_level,
                    target_level=cand.target_level,
                    cost=cand.cost,
                    resource=cand.resource,
                    build_time_seconds=cand.build_time_seconds,
                    priority_group=priority_group,
                    reason=reason,
                    instance_id=cand.instance_id,
                ),
            )
        )

    ranked.sort(key=lambda item: item[0])
    return [choice for _, choice in ranked]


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
