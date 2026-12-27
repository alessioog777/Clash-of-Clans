"""Deterministic time-and-resource upgrade queue simulator up to next Town Hall readiness."""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from cocdata import GameData, load_game_data
from cocplan._account_validation import assert_valid_account_profile
from cocplan._build_queue_helpers import (
    EPS as _EPS,
)
from cocplan._build_queue_helpers import (
    SimInstance as _SimInstance,
)
from cocplan._build_queue_helpers import (
    collect_initial_busy,
    collect_instances,
    next_step_spec,
    normalize_res_map,
    parse_busy_spec,
    pr37_tier_lookup,
    resolve_price_overrides,
    storage_cap_delta,
)
from cocplan._build_queue_helpers import (
    priority_key as _priority_key,
)
from cocplan.account import HV_RESOURCES, AccountProfile
from cocplan.build_queue_models import (
    QUEUE_SCHEMA_V1,
    QUEUE_SCHEMA_VERSION,
    SUPPORTED_QUEUE_SCHEMAS,
    BuildQueue,
    QueueItem,
    QueueKind,
    format_queue_de,
    load_queue_json,
)

__all__ = [
    "QUEUE_SCHEMA_V1",
    "QUEUE_SCHEMA_VERSION",
    "SUPPORTED_QUEUE_SCHEMAS",
    "BuildQueue",
    "QueueItem",
    "QueueKind",
    "build_queue",
    "format_queue_de",
    "load_queue_json",
    "parse_busy_spec",
]


def build_queue(
    profile: AccountProfile,
    *,
    builders: int | None = None,
    loot_per_hour: Mapping[str, int | float] | None = None,
    start: datetime | None = None,
    stock: Mapping[str, int | float] | None = None,
    cap: Mapping[str, int | float] | None = None,
    busy: Sequence[str | tuple[str, int]] | None = None,
    discount_factor: float | None = None,
    price_overrides: Mapping[tuple[str, int], int] | None = None,
    game_data: GameData | None = None,
) -> BuildQueue:
    """Simulate a deterministic upgrade build queue up to ``town_hall_level + 1`` readiness."""
    gd = load_game_data() if game_data is None else game_data
    assert_valid_account_profile(profile, gd)
    eff_builders = profile.builders.total if builders is None else builders
    if type(eff_builders) is not int or eff_builders < 1:
        raise ValueError(f"builders must be an int >= 1, got {eff_builders!r}")
    builders = eff_builders
    if discount_factor is not None and (
        type(discount_factor) not in (int, float) or not (0.0 < float(discount_factor) <= 1.0)
    ):
        raise ValueError(f"discount_factor must be in (0.0, 1.0] or None, got {discount_factor!r}")

    start_dt = (
        datetime.now().replace(second=0, microsecond=0)
        if start is None
        else start.replace(second=0, microsecond=0)
    )
    th = profile.town_hall_level
    target_th = th + 1

    default_caps = {r: float(profile.storages[r].capacity) for r in HV_RESOURCES}
    default_stock = {r: float(profile.storages[r].amount) for r in HV_RESOURCES}
    default_lph = {"gold": 0.0, "elixir": 0.0, "dark_elixir": 0.0}

    caps = normalize_res_map(cap, default_caps, field_name="cap", allow_zero=False)
    cur_stock = normalize_res_map(stock, default_stock, field_name="stock", allow_zero=True)
    for r in HV_RESOURCES:
        cur_stock[r] = min(cur_stock[r], caps[r])
    lph = normalize_res_map(loot_per_hour, default_lph, field_name="loot_per_hour")
    rate_per_s = {r: lph[r] / 3_600.0 for r in HV_RESOURCES}

    instances = collect_instances(profile, gd)
    overrides = resolve_price_overrides(profile, price_overrides)
    builder_free_at, initial_busy, hero_busy_until, warnings = collect_initial_busy(
        profile, busy, builders, start_dt, instances, gd
    )

    if overrides:
        discount_pcts: list[int] = []
        for inst in instances:
            if inst.pending_level is not None:
                continue
            nxt_lvl = inst.current_level + 1
            if (inst.name, nxt_lvl) not in overrides:
                continue
            ov_price = overrides[(inst.name, nxt_lvl)]
            if inst.kind == "building":
                normal_cost = gd.buildings[inst.name].get_level(nxt_lvl).cost
            elif inst.kind == "trap":
                normal_cost = gd.traps[inst.name].get_level(nxt_lvl).cost
            elif inst.kind == "weapon":
                wp = next((w for w in gd.buildings["town_hall"].weapons if w.id == inst.name), None)
                if wp is None:
                    continue
                normal_cost = wp.get_level(nxt_lvl).cost
            else:
                normal_cost = gd.heroes[inst.name].get_level(nxt_lvl).cost
            if normal_cost > 0 and ov_price < normal_cost:
                discount_pcts.append(round((1.0 - ov_price / normal_cost) * 100))
        if discount_pcts:
            lo, hi = min(discount_pcts), max(discount_pcts)
            if hi - lo <= 1:
                warnings.append(
                    f"Rabatt erkannt: {round(sum(discount_pcts) / len(discount_pcts))} %"
                )
            else:
                warnings.append(f"Rabatt erkannt: {lo}–{hi} %")

    if not instances:
        final_t = max(builder_free_at, default=0.0)
        return BuildQueue(
            town_hall=th,
            target_town_hall=target_th,
            builders=builders,
            start=start_dt,
            ready_at=start_dt + timedelta(seconds=final_t),
            wall_budget={"gold": 0, "elixir": 0},
            items=(),
            warnings=tuple(warnings),
            busy_until=initial_busy,
        )

    pr37 = pr37_tier_lookup()
    now = 0.0
    wall_budget = {"gold": 0.0, "elixir": 0.0}
    pending_cap_increases: list[tuple[float, str, float]] = []
    for inst in instances:
        if inst.kind == "building" and inst.pending_level is not None and inst.busy_until > _EPS:
            cap_delta = storage_cap_delta(inst.name, inst.current_level, inst.pending_level, gd)
            if cap_delta is not None:
                pending_cap_increases.append((inst.busy_until, cap_delta[0], float(cap_delta[1])))
    scheduled: list[QueueItem] = []
    stalled = False
    stalled_reason: str | None = None

    def _complete_pending() -> None:
        for inst in instances:
            if inst.pending_level is not None and inst.busy_until <= now + _EPS:
                inst.current_level = max(inst.current_level, inst.pending_level)
                inst.pending_level = None

    def _accrue_until(t_next: float) -> None:
        nonlocal now
        dt = t_next - now
        if dt > 0.0:
            for r in HV_RESOURCES:
                nxt_val = cur_stock[r] + rate_per_s[r] * dt
                if nxt_val > caps[r]:
                    if r in wall_budget:
                        wall_budget[r] += nxt_val - caps[r]
                    nxt_val = caps[r]
                cur_stock[r] = nxt_val
            now = t_next

    def _advance(target_t: float) -> None:
        nonlocal pending_cap_increases
        if target_t <= now:
            _complete_pending()
            return
        due = sorted(x for x in pending_cap_increases if x[0] <= target_t + _EPS)
        if due:
            pending_cap_increases = [x for x in pending_cap_increases if x[0] > target_t + _EPS]
            for inc_t, inc_res, delta in due:
                _accrue_until(max(now, min(inc_t, target_t)))
                caps[inc_res] += delta
        _accrue_until(target_t)
        _complete_pending()

    def _next_future_completion() -> float | None:
        times = [t for t in builder_free_at if t > now + _EPS]
        times.extend(i.busy_until for i in instances if i.busy_until > now + _EPS)
        times.extend(t for t, _, _ in pending_cap_increases if t > now + _EPS)
        if hero_busy_until > now + _EPS:
            times.append(hero_busy_until)
        return min(times) if times else None

    _complete_pending()
    while any(i.current_level < i.max_level for i in instances):
        _complete_pending()
        if not any(i.current_level < i.max_level for i in instances):
            break
        free_builders = [b for b, t in enumerate(builder_free_at) if t <= now + _EPS]
        eligible = [
            i
            for i in instances
            if i.current_level < i.max_level
            and i.busy_until <= now + _EPS
            and (i.kind != "hero" or hero_busy_until <= now + _EPS)
        ]

        if not free_builders or not eligible:
            nxt_t = _next_future_completion()
            if nxt_t is None:
                stalled = True
                stalled_reason = "Keine weiteren startbaren Upgrades gefunden."
                break
            _advance(nxt_t)
            continue

        blocked_res: set[str] = set()
        for inst in instances:
            eff_lvl = max(inst.current_level, inst.pending_level or inst.current_level)
            if eff_lvl < inst.max_level:
                p_chk, r_chk, _ = next_step_spec(
                    inst, gd, discount_factor, overrides, from_level=eff_lvl
                )
                if r_chk in caps and p_chk > caps[r_chk]:
                    blocked_res.add(r_chk)
        blocked_frozen = frozenset(blocked_res)

        affordable: list[tuple[tuple[Any, ...], _SimInstance, int, str, int, str]] = []
        waiting: list[tuple[float, tuple[Any, ...], _SimInstance, int, str, int, str]] = []
        cap_blocked = False

        for inst in eligible:
            price, res, dur = next_step_spec(inst, gd, discount_factor, overrides)
            pkey, reason = _priority_key(inst, target_th, pr37, gd, blocked_frozen)
            if price == 0 or res == "free" or cur_stock[res] + _EPS >= price:
                affordable.append((pkey, inst, price, res, dur, reason))
            elif price > caps[res]:
                cap_blocked = True
            elif rate_per_s[res] > 0.0:
                t_aff = now + (price - cur_stock[res]) / rate_per_s[res]
                waiting.append((t_aff, pkey, inst, price, res, dur, reason))

        if affordable:
            affordable.sort(key=lambda x: x[0])
            _, inst, price, res, dur, reason = affordable[0]
            b_idx = min(free_builders, key=lambda b: (builder_free_at[b], b))
            wait_s = max(0, int(round(now - builder_free_at[b_idx])))
            if res in cur_stock and price > 0:
                cur_stock[res] = max(0.0, cur_stock[res] - price)
            start_t = now
            end_t = now + dur
            from_lvl = inst.current_level
            to_lvl = from_lvl + 1
            scheduled.append(
                QueueItem(
                    order=len(scheduled) + 1,
                    builder=b_idx + 1,
                    name=inst.name,
                    kind=inst.kind,
                    index=inst.index,
                    from_level=from_lvl,
                    to_level=to_lvl,
                    resource=res,
                    price=price,
                    duration_s=dur,
                    start=start_dt + timedelta(seconds=start_t),
                    end=start_dt + timedelta(seconds=end_t),
                    wait_s=wait_s,
                    reason=reason,
                )
            )
            inst.current_level = to_lvl
            inst.busy_until = end_t
            builder_free_at[b_idx] = end_t
            if inst.kind == "hero":
                hero_busy_until = end_t
            if inst.kind == "building":
                cap_delta = storage_cap_delta(inst.name, from_lvl, to_lvl, gd)
                if cap_delta is not None:
                    pending_cap_increases.append((end_t, cap_delta[0], float(cap_delta[1])))
            continue

        nxt_comp = _next_future_completion()
        if not waiting:
            if nxt_comp is not None:
                _advance(nxt_comp)
                continue
            stalled = True
            if cap_blocked:
                stalled_reason = "Lagergrenze zu klein für verbleibende Upgrades."
            elif scheduled:
                stalled_reason = "Rest braucht Beute pro Stunde"
            else:
                stalled_reason = (
                    "Keine Beute pro Stunde und Bestand deckt keines der offenen Upgrades. "
                    "Rest braucht Beute pro Stunde."
                )
            break

        waiting.sort(key=lambda x: (round(x[0], 6), x[1]))
        earliest_afford_t = waiting[0][0]
        if nxt_comp is not None and nxt_comp < earliest_afford_t - _EPS:
            _advance(nxt_comp)
        else:
            _advance(earliest_afford_t)

    if not stalled:
        final_t = max(builder_free_at, default=now)
        if final_t > now:
            _advance(final_t)
        ready_at: datetime | None = start_dt + timedelta(seconds=final_t)
    else:
        ready_at = None

    remaining_lvls = sum(
        max(0, i.max_level - max(i.current_level, i.pending_level or i.current_level))
        for i in instances
    )
    return BuildQueue(
        town_hall=th,
        target_town_hall=target_th,
        builders=builders,
        start=start_dt,
        ready_at=ready_at,
        wall_budget={
            "gold": int(round(wall_budget["gold"])),
            "elixir": int(round(wall_budget["elixir"])),
        },
        items=tuple(scheduled),
        warnings=tuple(warnings),
        busy_until=initial_busy,
        stalled=stalled,
        stalled_reason=stalled_reason,
        unscheduled_count=remaining_lvls,
    )
