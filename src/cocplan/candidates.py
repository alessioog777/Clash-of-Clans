"""Candidate generation and storage bottleneck detection for cocplan."""

from dataclasses import dataclass

from cocdata import BuildingLevel, GameData, ResourceType, TownHallWeaponLevel
from cocplan.config import PlannerConfig
from cocplan.models import BuildingInstance, VillageState


@dataclass(frozen=True, slots=True)
class Candidate:
    """Internal construction or upgrade candidate before ranking and budget selection."""

    building_type: str
    building_name: str
    current_level: int
    target_level: int
    cost: int
    resource: ResourceType
    build_time_seconds: int
    instance_id: str | None
    is_new_build: bool
    fallback_resource: ResourceType | None = None


@dataclass(frozen=True, slots=True)
class Bottleneck:
    """The highest-priority pending upgrade for a resource blocked by storage capacity."""

    target_name: str
    target_level: int
    required_cost: int
    current_capacity: int
    resource: ResourceType
    target_group_idx: int
    target_pos_in_group: int


def fill_ratio(state: VillageState, resource: ResourceType) -> float | None:
    """Return resource fill ratio in ``[0, 1]``, or ``None`` if capacity is unknown or 0."""
    cap = state.resource_capacity(resource)
    if cap is None or cap <= 0:
        return None
    return state.resource_amount(resource) / cap


def ordered_resources_for_level(
    lvl: BuildingLevel | TownHallWeaponLevel,
    state: VillageState,
    *,
    require_affordable: bool,
) -> list[ResourceType]:
    """Return eligible payment resources for ``lvl`` ordered by highest fill ratio first."""
    options: list[ResourceType] = [lvl.resource]
    alt = getattr(lvl, "alt_resource", None)
    if alt is not None and alt != lvl.resource:
        options.append(alt)

    if require_affordable:
        options = [res for res in options if state.resource_amount(res) >= lvl.cost]
    if len(options) <= 1:
        return options

    def _resource_score(res: ResourceType) -> tuple[float, int, int]:
        ratio = fill_ratio(state, res)
        ratio_val = -1.0 if ratio is None else ratio
        return (ratio_val, state.resource_amount(res), 1 if res == lvl.resource else 0)

    options.sort(key=_resource_score, reverse=True)
    return options


def is_village_maxed_for_th(
    state: VillageState,
    game_data: GameData,
    config: PlannerConfig,
) -> bool:
    """Return True if all required non-Town-Hall buildings are built, known, and maxed."""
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
        if any(inst.level is None or inst.level < limit.max_level for inst in instances):
            return False

    th_def = game_data.buildings["town_hall"]
    for wp in th_def.weapons:
        if wp.town_hall_level == state.town_hall_level and len(wp.levels) > 1:
            w_insts = by_type.get(wp.id, [])
            cur_w = w_insts[0].level if (w_insts and w_insts[0].level is not None) else 1
            if cur_w < len(wp.levels):
                return False
    return True


def collect_candidates(
    state: VillageState,
    game_data: GameData,
    config: PlannerConfig,
    busy_indices: set[int],
    active_new_builds: dict[str, int],
    *,
    require_affordable: bool,
) -> list[Candidate]:
    """Collect all TH-allowed, non-busy construction and upgrade candidates."""
    th_limits = game_data.town_hall_limits[state.town_hall_level].buildings
    town_hall_upgrading = any(a.building_type == "town_hall" for a in state.active_upgrades)

    by_type: dict[str, list[tuple[int, BuildingInstance]]] = {}
    for idx, inst in enumerate(state.buildings):
        by_type.setdefault(inst.building_type, []).append((idx, inst))

    candidates: list[Candidate] = []

    for btype, limit in th_limits.items():
        if btype == "town_hall" or limit.max_count == 0:
            continue
        bdef = game_data.buildings[btype]
        existing = by_type.get(btype, [])
        total_owned = len(existing) + active_new_builds.get(btype, 0)
        remaining_new = limit.max_count - total_owned

        # New constructions (0 -> 1). For walls, emit at most one new-wall candidate.
        if remaining_new > 0:
            lvl1 = bdef.get_level(1)
            if lvl1.town_hall_required <= state.town_hall_level:
                resources = ordered_resources_for_level(
                    lvl1, state, require_affordable=require_affordable
                )
                if resources:
                    primary = resources[0]
                    fallback = resources[1] if len(resources) > 1 else None
                    count_to_emit = 1 if btype == "wall" else remaining_new
                    for _ in range(count_to_emit):
                        candidates.append(
                            Candidate(
                                building_type=btype,
                                building_name=bdef.name,
                                current_level=0,
                                target_level=1,
                                cost=lvl1.cost,
                                resource=primary,
                                build_time_seconds=lvl1.build_time_seconds,
                                instance_id=None,
                                is_new_build=True,
                                fallback_resource=fallback,
                            )
                        )

        # Existing idle buildings with known levels (level -> level + 1).
        idle_known = [
            inst for idx, inst in existing if idx not in busy_indices and inst.level is not None
        ]
        idle_known.sort(key=lambda inst: (inst.level or 0, inst.instance_id or ""))

        for inst in idle_known:
            assert inst.level is not None
            next_level = inst.level + 1
            if next_level > limit.max_level or next_level > len(bdef.levels):
                continue
            next_def = bdef.get_level(next_level)
            if next_def.town_hall_required > state.town_hall_level:
                continue
            resources = ordered_resources_for_level(
                next_def, state, require_affordable=require_affordable
            )
            if not resources:
                continue
            candidates.append(
                Candidate(
                    building_type=btype,
                    building_name=bdef.name,
                    current_level=inst.level,
                    target_level=next_level,
                    cost=next_def.cost,
                    resource=resources[0],
                    build_time_seconds=next_def.build_time_seconds,
                    instance_id=inst.instance_id,
                    is_new_build=False,
                    fallback_resource=resources[1] if len(resources) > 1 else None,
                )
            )
            if btype == "wall":
                break

    # Multi-level Town Hall weapon upgrades (if current TH weapon has > 1 level).
    th_def = game_data.buildings["town_hall"]
    for wp in th_def.weapons:
        if wp.town_hall_level != state.town_hall_level or len(wp.levels) <= 1:
            continue
        if any(a.building_type == wp.id for a in state.active_upgrades):
            continue
        w_existing = by_type.get(wp.id, [])
        if any(idx in busy_indices for idx, _ in w_existing):
            continue
        cur_w = w_existing[0][1].level if (w_existing and w_existing[0][1].level is not None) else 1
        if cur_w < len(wp.levels):
            nxt_w = wp.get_level(cur_w + 1)
            resources = ordered_resources_for_level(
                nxt_w, state, require_affordable=require_affordable
            )
            if resources:
                candidates.append(
                    Candidate(
                        building_type=wp.id,
                        building_name=wp.name,
                        current_level=cur_w,
                        target_level=cur_w + 1,
                        cost=nxt_w.cost,
                        resource=resources[0],
                        build_time_seconds=nxt_w.build_time_seconds,
                        instance_id=w_existing[0][1].instance_id if w_existing else None,
                        is_new_build=False,
                        fallback_resource=None,
                    )
                )

    # Town Hall upgrade (current TH -> TH + 1).
    next_th = state.town_hall_level + 1
    if not town_hall_upgrading and next_th <= len(th_def.levels):
        th_ready = (not config.max_before_town_hall) or is_village_maxed_for_th(
            state, game_data, config
        )
        if th_ready:
            th_next = th_def.get_level(next_th)
            if th_next.town_hall_required <= state.town_hall_level:
                resources = ordered_resources_for_level(
                    th_next, state, require_affordable=require_affordable
                )
                if resources:
                    candidates.append(
                        Candidate(
                            building_type="town_hall",
                            building_name=th_def.name,
                            current_level=state.town_hall_level,
                            target_level=next_th,
                            cost=th_next.cost,
                            resource=resources[0],
                            build_time_seconds=th_next.build_time_seconds,
                            instance_id=None,
                            is_new_build=False,
                            fallback_resource=resources[1] if len(resources) > 1 else None,
                        )
                    )

    return candidates


def detect_storage_bottlenecks(
    state: VillageState,
    game_data: GameData,
    config: PlannerConfig,
    busy_indices: set[int],
    active_new_builds: dict[str, int],
) -> dict[str, Bottleneck]:
    """Check the single highest-priority pending non-storage, non-wall target per resource.

    A resource's storage is promoted to ``storage_bottleneck`` only if that
    highest-priority next target requires more than the village's current
    storage capacity for that resource (and capacity is known).
    """
    if not config.storage_bottleneck_enabled:
        return {}

    pending = collect_candidates(
        state,
        game_data,
        config,
        busy_indices,
        active_new_builds,
        require_affordable=False,
    )
    storage_types = {btype for _, btype in config.storage_by_resource}
    targets = [
        cand
        for cand in pending
        if cand.building_type != "wall" and cand.building_type not in storage_types
    ]
    targets.sort(
        key=lambda c: (
            config.building_rank(c.building_type)[0],
            config.building_rank(c.building_type)[1],
            0 if c.is_new_build else 1,
            c.current_level,
            c.cost,
            c.building_type,
        )
    )

    bottlenecks: dict[str, Bottleneck] = {}
    checked_resources: set[ResourceType] = set()
    for cand in targets:
        if cand.resource in checked_resources:
            continue
        checked_resources.add(cand.resource)

        storage_btype = config.storage_building_for(cand.resource)
        cap = state.resource_capacity(cand.resource)
        if storage_btype is None or cap is None:
            continue
        if cand.cost > cap:
            tgt_group_idx, tgt_pos, _ = config.building_rank(cand.building_type)
            bottlenecks[storage_btype] = Bottleneck(
                target_name=cand.building_name,
                target_level=cand.target_level,
                required_cost=cand.cost,
                current_capacity=cap,
                resource=cand.resource,
                target_group_idx=tgt_group_idx,
                target_pos_in_group=tgt_pos,
            )
    return bottlenecks
