"""Deterministic upgrade decision engine for live builder-menu snapshots."""

from dataclasses import dataclass
from functools import lru_cache

from cocdata import GameData, load_game_data
from cocplan.menu_config import (
    DEFAULT_MENU_DECISION_CONFIG,
    DEFAULT_STORAGE_ID_BY_RESOURCE,
    MenuDecisionConfig,
)
from cocplan.menu_models import (
    MenuDecisionResult,
    MenuRow,
    MenuSnapshot,
    NoDecision,
    ResolvedEntity,
    SkippedRow,
    SpendResource,
    UpgradeDecision,
)
from cocplan.menu_resolver import PriceCheckResult, check_row_price, resolve_menu_name


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


@dataclass(frozen=True, slots=True)
class _EvaluatedRow:
    index: int
    row: MenuRow
    resolved: ResolvedEntity | None
    price_check: PriceCheckResult | None


def _storage_fill_ratio(snapshot: MenuSnapshot, resource: SpendResource) -> float:
    if resource == "free":
        return -1.0
    cap = snapshot.storage_caps.get(resource)
    if cap is None or cap <= 0:
        return -1.0
    return snapshot.resources.get(resource, 0) / cap


def _unlocked_hero_count(snapshot: MenuSnapshot, game_data: GameData) -> int:
    th_limits = game_data.town_hall_limits.get(snapshot.town_hall_level)
    if th_limits is None:
        return 0
    return sum(1 for limit in th_limits.heroes.values() if limit.max_count > 0)


def _available_heroes_for_attacks(
    evaluated: list[_EvaluatedRow],
    snapshot: MenuSnapshot,
    game_data: GameData,
) -> int:
    """Estimate how many unlocked heroes are currently awake and usable in attacks."""
    seen_heroes: set[str] = set()
    busy_heroes: set[str] = set()
    unbuilt_heroes: set[str] = set()

    for ev in evaluated:
        if ev.resolved is not None and ev.resolved.entity_kind == "hero":
            hid = ev.resolved.cocdata_id
            seen_heroes.add(hid)
            if ev.row.busy:
                busy_heroes.add(hid)
            elif ev.row.kind == "new_building":
                unbuilt_heroes.add(hid)
        elif ev.row.kind == "hero":
            # Count even unresolved hero rows conservatively so busy heroes are tracked.
            key = f"__raw_hero_{ev.index}"
            seen_heroes.add(key)
            if ev.row.busy:
                busy_heroes.add(key)

    total_unlocked = max(_unlocked_hero_count(snapshot, game_data), len(seen_heroes))
    return max(0, total_unlocked - len(busy_heroes) - len(unbuilt_heroes))


def _detect_bottlenecked_storages(
    evaluated: list[_EvaluatedRow],
    snapshot: MenuSnapshot,
    config: MenuDecisionConfig,
) -> dict[str, tuple[str, int, int]]:
    """Return storage building IDs whose resource capacity blocks a valid pending upgrade."""
    if not config.promote_storage_bottlenecks:
        return {}

    storage_ids = {sid for _, sid in DEFAULT_STORAGE_ID_BY_RESOURCE}
    res_to_storage = dict(DEFAULT_STORAGE_ID_BY_RESOURCE)
    bottlenecks: dict[str, tuple[str, int, int]] = {}

    for ev in evaluated:
        if ev.resolved is None or ev.price_check is None or not ev.price_check.ok:
            continue
        eid = ev.resolved.cocdata_id
        if ev.row.kind in ("wall", "town_hall") or eid in ("wall", "town_hall"):
            continue
        if eid in storage_ids or eid in config.deco_only_ids:
            continue
        if ev.row.locked:
            continue
        res = ev.price_check.resource
        price = ev.price_check.price
        if res is None or res == "free" or price is None:
            continue
        cap = snapshot.storage_caps.get(res)
        if cap is None or cap <= 0:
            continue
        if price > cap:
            storage_id = res_to_storage.get(res)
            if storage_id is not None:
                prev = bottlenecks.get(storage_id)
                if prev is None or price > prev[1]:
                    bottlenecks[storage_id] = (ev.row.name_de, price, cap)
    return bottlenecks


def _row_blocks_town_hall(
    ev: _EvaluatedRow,
    config: MenuDecisionConfig,
) -> bool:
    """Return True if ``ev`` represents unfinished work that must precede Town Hall."""
    row = ev.row
    if row.kind in ("wall", "town_hall"):
        return False
    if row.resource == "gems" or row.locked:
        return False
    if ev.resolved is None:
        # Conservatively block Town Hall when an unrecognised non-wall row exists.
        return True
    eid = ev.resolved.cocdata_id
    if eid in ("wall", "town_hall") or eid in config.deco_only_ids:
        return False
    if ev.price_check is not None and ev.price_check.skip_code == "gems_forbidden":
        return False
    return True


def _check_town_hall_gate(
    ev: _EvaluatedRow,
    all_evaluated: list[_EvaluatedRow],
    snapshot: MenuSnapshot,
    config: MenuDecisionConfig,
) -> tuple[str, str] | None:
    """Validate all five hard gating rules for a Town Hall upgrade row."""
    assert ev.price_check is not None and ev.price_check.price is not None

    # (i) Config switch must be explicitly enabled.
    if not config.allow_town_hall_upgrade:
        return (
            "town_hall_disabled",
            "Town Hall upgrades are disabled in config (allow_town_hall_upgrade=False).",
        )

    # (v) Unambiguous Town Hall row check (single row, count=1, target = TH + 1).
    th_rows = [
        item
        for item in all_evaluated
        if item.row.kind == "town_hall"
        or (item.resolved is not None and item.resolved.cocdata_id == "town_hall")
    ]
    if len(th_rows) != 1 or ev.row.count != 1:
        return (
            "town_hall_ambiguous",
            f"Town Hall row is ambiguous ({len(th_rows)} row(s), count={ev.row.count}).",
        )
    expected_th = snapshot.town_hall_level + 1
    if ev.price_check.to_level != expected_th:
        return (
            "town_hall_ambiguous",
            f"Town Hall target level {ev.price_check.to_level} does not match expected "
            f"TH{expected_th}.",
        )

    # (iii) Complete builder menu snapshot required.
    if not snapshot.complete:
        return (
            "town_hall_incomplete_snapshot",
            "Town Hall upgrade refused because the builder menu snapshot is incomplete.",
        )

    # (ii) Price ceiling check.
    if config.town_hall_max_price is None:
        return (
            "town_hall_no_price_ceiling",
            "Town Hall upgrade refused because town_hall_max_price ceiling is not configured.",
        )
    if ev.price_check.price > config.town_hall_max_price:
        return (
            "town_hall_above_price_ceiling",
            f"Town Hall price ({ev.price_check.price:,}) exceeds configured ceiling "
            f"({config.town_hall_max_price:,}).",
        )

    # (iv) No higher-priority non-wall / non-deco work remaining.
    blockers = [item.row.name_de for item in all_evaluated if _row_blocks_town_hall(item, config)]
    if blockers:
        preview = ", ".join(blockers[:3])
        extra = f" (+{len(blockers) - 3} more)" if len(blockers) > 3 else ""
        return (
            "town_hall_blocked_by_upgrades",
            f"Town Hall blocked by remaining upgrades: {preview}{extra}.",
        )

    return None


def _compute_tier_rank(
    ev: _EvaluatedRow,
    config: MenuDecisionConfig,
    bottlenecks: dict[str, tuple[str, int, int]],
) -> tuple[int, int, str, str]:
    """Return ``(major_tier, sub_position, tier_name, tier_note)``."""
    assert ev.resolved is not None
    eid = ev.resolved.cocdata_id

    if ev.row.kind == "new_building":
        return (0, 0, "new_building", "new building required to unlock next Town Hall")
    if ev.row.kind == "town_hall" or eid == "town_hall":
        return (len(config.priority_tiers) + 3, 0, "town_hall", "all Town Hall gates passed")

    # Find dynamic insertion point for storage_bottleneck (right after heroes if present).
    heroes_idx = next(
        (idx for idx, (name, _) in enumerate(config.priority_tiers) if name == "heroes"),
        1,
    )
    if eid in bottlenecks:
        target_name, req_price, cap = bottlenecks[eid]
        return (
            heroes_idx + 2,
            0,
            "storage_bottleneck",
            f"storage cap ({cap:,}) blocks {target_name} ({req_price:,})",
        )

    base_idx, pos, tier_name = config.tier_rank(eid)
    # Shift tiers at/after storage_bottleneck insertion by +1 so storage_bottleneck sits cleanly.
    shifted = base_idx + 1 if base_idx <= heroes_idx else base_idx + 2
    if tier_name == "other_buildings":
        shifted = len(config.priority_tiers) + 1
    return (shifted, pos, tier_name, f"meta priority tier '{tier_name}'")


def _compute_wall_budget(
    snapshot: MenuSnapshot,
    decision: UpgradeDecision | NoDecision,
    config: MenuDecisionConfig,
) -> dict[str, int]:
    """Return remaining gold and elixir spendable on walls after ``decision`` and reserves."""
    remaining = {
        "gold": snapshot.resources.get("gold", 0),
        "elixir": snapshot.resources.get("elixir", 0),
    }
    if isinstance(decision, UpgradeDecision) and decision.resource in remaining:
        remaining[decision.resource] = max(0, remaining[decision.resource] - decision.price)
    return {res: max(0, amount - config.reserve_for(res)) for res, amount in remaining.items()}


def decide_menu_upgrade(
    snapshot: MenuSnapshot,
    *,
    game_data: GameData | None = None,
    config: MenuDecisionConfig | None = None,
) -> MenuDecisionResult:
    """Choose the single best safe upgrade from a live builder-menu snapshot.

    Also returns the complete ranked list of eligible upgrades, a skip entry
    with code and reason for every non-eligible row, and ``wall_budget``
    (remaining gold and elixir spendable on walls after the chosen upgrade).
    """
    if not isinstance(snapshot, MenuSnapshot):
        raise ValueError(f"snapshot must be a MenuSnapshot, got {type(snapshot).__name__}")
    data = _default_game_data() if game_data is None else game_data
    cfg = DEFAULT_MENU_DECISION_CONFIG if config is None else config

    if snapshot.town_hall_level not in data.town_hall_limits:
        raise ValueError(f"Unsupported town_hall_level: {snapshot.town_hall_level!r}")

    # Pass 1: resolve every row name and run price sanity checks.
    evaluated: list[_EvaluatedRow] = []
    for idx, row in enumerate(snapshot.rows):
        resolved = resolve_menu_name(row.name_de, data)
        pcheck = (
            check_row_price(row, resolved, snapshot, data, cfg) if resolved is not None else None
        )
        evaluated.append(_EvaluatedRow(idx, row, resolved, pcheck))

    available_heroes = _available_heroes_for_attacks(evaluated, snapshot, data)
    bottlenecks = _detect_bottlenecked_storages(evaluated, snapshot, cfg)

    skipped: list[SkippedRow] = []
    candidates: list[tuple[tuple[int, float, int, int, int, str, int, int], UpgradeDecision]] = []

    for ev in evaluated:
        row = ev.row
        res_id = ev.resolved.cocdata_id if ev.resolved is not None else None

        # Hard exclusions before affordability/ranking.
        if row.busy:
            skipped.append(
                SkippedRow(row, res_id, "busy", f"{row.name_de!r} is already upgrading.")
            )
            continue
        if row.locked:
            skipped.append(SkippedRow(row, res_id, "locked", f"{row.name_de!r} is locked."))
            continue
        if row.resource == "gems":
            skipped.append(
                SkippedRow(row, res_id, "gems_forbidden", f"{row.name_de!r} costs gems; forbidden.")
            )
            continue
        if row.resource == "unknown":
            skipped.append(
                SkippedRow(
                    row, res_id, "unknown_resource", f"{row.name_de!r} has an unknown resource."
                )
            )
            continue
        if ev.resolved is None:
            skipped.append(
                SkippedRow(
                    row,
                    None,
                    "unknown_name",
                    f"{row.name_de!r} did not match any cocdata name_de (no fuzzy guessing).",
                )
            )
            continue
        if row.kind == "wall" or res_id == "wall":
            skipped.append(
                SkippedRow(
                    row,
                    res_id,
                    "wall_excluded",
                    "Walls are handled by the separate wall sink, not the upgrade engine.",
                )
            )
            continue
        if res_id in cfg.deco_only_ids and row.kind != "new_building":
            skipped.append(
                SkippedRow(
                    row,
                    res_id,
                    "deco_only",
                    f"{row.name_de!r} ({res_id}) is configured as optional/deco-only.",
                )
            )
            continue

        assert ev.price_check is not None
        if not ev.price_check.ok:
            skipped.append(
                SkippedRow(
                    row,
                    res_id,
                    ev.price_check.skip_code or "price_mismatch",
                    ev.price_check.reason,
                )
            )
            continue

        if snapshot.free_builders <= 0:
            skipped.append(
                SkippedRow(
                    row,
                    res_id,
                    "no_free_builders",
                    f"No free builders (0/{snapshot.total_builders}) to start {row.name_de!r}.",
                )
            )
            continue

        if (
            ev.resolved.entity_kind == "hero"
            and row.kind != "new_building"
            and cfg.keep_one_hero_for_attacks
            and available_heroes <= 1
        ):
            skipped.append(
                SkippedRow(
                    row,
                    res_id,
                    "keep_one_hero_for_attacks",
                    f"Skipping {row.name_de!r}: only {available_heroes} hero(es) awake; "
                    f"keeping at least one hero for attacks.",
                )
            )
            continue

        if row.kind == "town_hall" or res_id == "town_hall":
            th_block = _check_town_hall_gate(ev, evaluated, snapshot, cfg)
            if th_block is not None:
                skipped.append(SkippedRow(row, res_id, th_block[0], th_block[1]))
                continue

        assert ev.price_check.price is not None
        assert ev.price_check.resource is not None
        assert ev.price_check.from_level is not None
        assert ev.price_check.to_level is not None

        price = ev.price_check.price
        spend_res = ev.price_check.resource
        if price > 0 and spend_res != "free":
            available = snapshot.resources.get(spend_res, 0)
            reserve = cfg.reserve_for(spend_res)
            if available < price:
                skipped.append(
                    SkippedRow(
                        row,
                        res_id,
                        "insufficient_resources",
                        f"{row.name_de!r} costs {price:,} {spend_res}, only {available:,} "
                        f"available.",
                    )
                )
                continue
            if available - price < reserve:
                skipped.append(
                    SkippedRow(
                        row,
                        res_id,
                        "below_reserve",
                        f"{row.name_de!r} ({price:,} {spend_res}) would leave "
                        f"{available - price:,}, below reserve {reserve:,}.",
                    )
                )
                continue

        major_tier, sub_pos, tier_name, tier_note = _compute_tier_rank(ev, cfg, bottlenecks)
        fill = _storage_fill_ratio(snapshot, spend_res)
        fill_text = f", {spend_res} storage {fill:.0%} full" if fill >= 0.0 else ""
        price_text = "free" if price == 0 else f"{price:,} {spend_res}"
        reason = (
            f"{row.name_de} ({ev.price_check.from_level} -> {ev.price_check.to_level}): "
            f"{tier_note} ({price_text}{fill_text})."
        )
        decision_item = UpgradeDecision(
            row=row,
            cocdata_id=ev.resolved.cocdata_id,
            entity_kind=ev.resolved.entity_kind,
            from_level=ev.price_check.from_level,
            to_level=ev.price_check.to_level,
            price=price,
            resource=spend_res,
            priority_tier=tier_name,
            build_time_seconds=ev.price_check.build_time_seconds,
            reason=reason,
        )
        # Within a tier: fullest storage first, then cheaper, then faster, then meta sub-order.
        sort_key = (
            major_tier,
            -round(fill, 6),
            price,
            ev.price_check.build_time_seconds,
            sub_pos,
            ev.resolved.cocdata_id,
            ev.price_check.to_level,
            ev.index,
        )
        candidates.append((sort_key, decision_item))

    candidates.sort(key=lambda pair: pair[0])
    ranked = tuple(item for _, item in candidates)

    if snapshot.free_builders <= 0:
        decision: UpgradeDecision | NoDecision = NoDecision(
            reason=f"No free builders available (0/{snapshot.total_builders})."
        )
    elif ranked:
        decision = ranked[0]
    else:
        decision = NoDecision(
            reason=(
                "No eligible upgrades found in snapshot."
                if snapshot.rows
                else "Builder menu snapshot contains no rows."
            )
        )

    wall_budget = _compute_wall_budget(snapshot, decision, cfg)
    return MenuDecisionResult(
        decision=decision,
        ranked=ranked,
        skipped=tuple(skipped),
        wall_budget=wall_budget,
    )
