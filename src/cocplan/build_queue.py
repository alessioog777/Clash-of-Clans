"""Deterministic time-and-resource upgrade queue simulator up to next Town Hall readiness."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from cocdata import GameData, load_game_data
from cocplan._account_validation import assert_valid_account_profile
from cocplan.account import HV_RESOURCES, AccountProfile
from cocplan.build_queue_models import (
    QUEUE_SCHEMA_VERSION,
    BuildQueue,
    QueueItem,
    QueueKind,
    format_queue_de,
)
from cocplan.menu_config import DEFAULT_DECO_ONLY_IDS, DEFAULT_MENU_PRIORITY_TIERS
from cocplan.pricing import apply_discount

__all__ = [
    "QUEUE_SCHEMA_VERSION",
    "BuildQueue",
    "QueueItem",
    "QueueKind",
    "build_queue",
    "format_queue_de",
]


_EPS = 1e-6


@dataclass
class _SimInstance:
    """Mutable state of one building, trap, or hero instance during simulation."""

    name: str
    kind: QueueKind
    index: int
    current_level: int
    max_level: int
    is_required_th: bool
    busy_until: float = 0.0


def _pr37_tier_lookup() -> dict[str, tuple[int, int, str]]:
    """Map entity IDs to their PR 37 (``cocplan.menu_config``) priority rank."""
    table: dict[str, tuple[int, int, str]] = {}
    for t_idx, (tier_name, members) in enumerate(DEFAULT_MENU_PRIORITY_TIERS):
        for p_idx, eid in enumerate(members):
            table[eid] = (t_idx, p_idx, tier_name)
    return table


def _priority_key(
    inst: _SimInstance,
    target_th: int,
    pr37: Mapping[str, tuple[int, int, str]],
    gd: GameData,
) -> tuple[tuple[int, int, int, int, str, int], str]:
    """Compute deterministic priority rank and short English reason for ``inst``."""
    # Rule 1: Required new buildings for next Town Hall always first (placement + maxing).
    if inst.is_required_th:
        return (
            (0, 0, 0, inst.current_level, inst.name, inst.index),
            f"required for town hall {target_th}",
        )

    # Rule 2/3: PR 37 priority tiers from cocplan.menu_config when present.
    if inst.name in pr37:
        t_idx, p_idx, tier_name = pr37[inst.name]
        reason = "hero upgrade" if inst.kind == "hero" else f"priority {tier_name}"
        return ((1, t_idx, p_idx, inst.current_level, inst.name, inst.index), reason)

    # Rule 3 fallback: splash defense > other defense > army > traps > resources.
    if inst.kind == "trap":
        return ((2, 3, 0, inst.current_level, inst.name, inst.index), "fallback trap")
    if inst.kind == "hero":
        return ((2, 0, 0, inst.current_level, inst.name, inst.index), "hero upgrade")
    bdef = gd.buildings[inst.name]
    if bdef.category == "defense":
        if bdef.defense is not None and bdef.defense.splash_damage:
            return ((2, 0, 0, inst.current_level, inst.name, inst.index), "fallback splash_defense")
        return ((2, 1, 0, inst.current_level, inst.name, inst.index), "fallback defense")
    if bdef.category == "army":
        return ((2, 2, 0, inst.current_level, inst.name, inst.index), "fallback army")
    if bdef.category == "resource":
        return ((2, 4, 0, inst.current_level, inst.name, inst.index), "fallback resource")
    return ((2, 5, 0, inst.current_level, inst.name, inst.index), "fallback other")


def _next_step_spec(
    inst: _SimInstance,
    gd: GameData,
    discount_factor: float | None,
) -> tuple[int, str, int]:
    """Return ``(price, resource, duration_s)`` for ``inst.current_level + 1``."""
    next_lvl = inst.current_level + 1
    if inst.kind == "building":
        lv = gd.buildings[inst.name].get_level(next_lvl)
        dur = lv.build_time_seconds
    elif inst.kind == "trap":
        lv = gd.traps[inst.name].get_level(next_lvl)
        dur = lv.build_time_seconds
    else:
        lv = gd.heroes[inst.name].get_level(next_lvl)
        dur = lv.upgrade_time_seconds
    price = apply_discount(lv.cost, discount_factor)
    resource = "free" if price == 0 else lv.resource
    return price, resource, dur


def _collect_instances(profile: AccountProfile, gd: GameData) -> list[_SimInstance]:
    """Collect every non-deco, non-wall, non-TH instance below TH maximum."""
    th = profile.town_hall_level
    limits = gd.town_hall_limits[th]
    instances: list[_SimInstance] = []

    for bid, lim in sorted(limits.buildings.items()):
        if bid in ("town_hall", "wall") or bid in DEFAULT_DECO_ONLY_IDS or lim.max_count == 0:
            continue
        bdef = gd.buildings[bid]
        expected = (
            min(lim.max_count, profile.builders.total) if bid == "builder_hut" else lim.max_count
        )
        placed = list(profile.buildings.get(bid, ()))
        l1 = bdef.get_level(1)
        is_paid_new = l1.cost > 0
        # Sort placed ascending so lowest levels get index 1..k deterministically.
        placed_sorted = sorted(placed)
        idx = 0
        for _ in range(max(0, expected - len(placed))):
            # Skip optional 0-cost/0-time single-level buildings (e.g. Crafting Station FREE).
            if l1.cost == 0 and l1.build_time_seconds == 0 and lim.max_level == 1:
                continue
            idx += 1
            instances.append(_SimInstance(bid, "building", idx, 0, lim.max_level, is_paid_new))
        for cur in placed_sorted:
            idx += 1
            if cur < lim.max_level:
                instances.append(_SimInstance(bid, "building", idx, cur, lim.max_level, False))

    for tid, lim in sorted(limits.traps.items()):
        if lim.max_count == 0:
            continue
        placed_sorted = sorted(profile.traps.get(tid, ()))
        idx = 0
        for _ in range(max(0, lim.max_count - len(placed_sorted))):
            idx += 1
            instances.append(_SimInstance(tid, "trap", idx, 0, lim.max_level, False))
        for cur in placed_sorted:
            idx += 1
            if cur < lim.max_level:
                instances.append(_SimInstance(tid, "trap", idx, cur, lim.max_level, False))

    for hid, lim in sorted(limits.heroes.items()):
        if lim.max_count == 0:
            continue
        hstate = profile.heroes.get(hid)
        cur = 0 if hstate is None else hstate.level
        if cur < lim.max_level:
            instances.append(_SimInstance(hid, "hero", 1, cur, lim.max_level, False))

    return instances


def _normalize_res_map(
    raw: Mapping[str, int | float] | None,
    fallback: Mapping[str, int | float],
    *,
    field_name: str,
    allow_zero: bool = True,
) -> dict[str, float]:
    out: dict[str, float] = {}
    src = fallback if raw is None else raw
    for res in HV_RESOURCES:
        key_alt = "dark" if res == "dark_elixir" else res
        val = src.get(res, src.get(key_alt, fallback[res]))
        if type(val) not in (int, float) or (val < 0 if allow_zero else val <= 0):
            raise ValueError(f"{field_name}[{res!r}] must be valid number, got {val!r}")
        out[res] = float(val)
    return out


def build_queue(
    profile: AccountProfile,
    *,
    builders: int = 5,
    loot_per_hour: Mapping[str, int | float] | None = None,
    start: datetime | None = None,
    stock: Mapping[str, int | float] | None = None,
    cap: Mapping[str, int | float] | None = None,
    discount_factor: float | None = None,
    game_data: GameData | None = None,
) -> BuildQueue:
    """Simulate a deterministic upgrade build queue up to ``town_hall_level + 1`` readiness."""
    gd = load_game_data() if game_data is None else game_data
    assert_valid_account_profile(profile, gd)
    if type(builders) is not int or builders < 1:
        raise ValueError(f"builders must be an int >= 1, got {builders!r}")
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

    caps = _normalize_res_map(cap, default_caps, field_name="cap", allow_zero=False)
    cur_stock = _normalize_res_map(stock, default_stock, field_name="stock", allow_zero=True)
    for r in HV_RESOURCES:
        cur_stock[r] = min(cur_stock[r], caps[r])
    lph = _normalize_res_map(loot_per_hour, default_lph, field_name="loot_per_hour")
    rate_per_s = {r: lph[r] / 3_600.0 for r in HV_RESOURCES}

    instances = _collect_instances(profile, gd)
    if not instances:
        return BuildQueue(
            town_hall=th,
            target_town_hall=target_th,
            builders=builders,
            start=start_dt,
            ready_at=start_dt,
            wall_budget={"gold": 0, "elixir": 0},
            items=(),
        )

    pr37 = _pr37_tier_lookup()
    now = 0.0
    builder_free_at = [0.0] * builders
    hero_busy_until = 0.0
    wall_budget = {"gold": 0.0, "elixir": 0.0}
    scheduled: list[QueueItem] = []
    stalled = False
    stalled_reason: str | None = None

    def _advance(target_t: float) -> None:
        nonlocal now
        dt = target_t - now
        if dt > 0.0:
            for r in HV_RESOURCES:
                nxt_val = cur_stock[r] + rate_per_s[r] * dt
                if nxt_val > caps[r]:
                    overflow = nxt_val - caps[r]
                    if r in wall_budget:
                        wall_budget[r] += overflow
                    nxt_val = caps[r]
                cur_stock[r] = nxt_val
            now = target_t

    def _next_future_completion() -> float | None:
        times = [t for t in builder_free_at if t > now + _EPS]
        times.extend(i.busy_until for i in instances if i.busy_until > now + _EPS)
        if hero_busy_until > now + _EPS:
            times.append(hero_busy_until)
        return min(times) if times else None

    while any(i.current_level < i.max_level for i in instances):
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

        # Evaluate priority and affordability for every eligible instance.
        affordable: list[tuple[tuple[Any, ...], _SimInstance, int, str, int, str]] = []
        waiting: list[tuple[float, tuple[Any, ...], _SimInstance, int, str, int, str]] = []
        cap_blocked = False

        for inst in eligible:
            price, res, dur = _next_step_spec(inst, gd, discount_factor)
            pkey, reason = _priority_key(inst, target_th, pr37, gd)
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
            scheduled.append(
                QueueItem(
                    order=len(scheduled) + 1,
                    builder=b_idx + 1,
                    name=inst.name,
                    kind=inst.kind,
                    index=inst.index,
                    from_level=inst.current_level,
                    to_level=inst.current_level + 1,
                    resource=res,
                    price=price,
                    duration_s=dur,
                    start=start_dt + timedelta(seconds=start_t),
                    end=start_dt + timedelta(seconds=end_t),
                    wait_s=wait_s,
                    reason=reason,
                )
            )
            inst.current_level += 1
            inst.busy_until = end_t
            builder_free_at[b_idx] = end_t
            if inst.kind == "hero":
                hero_busy_until = end_t
            continue

        # None affordable now: advance to earliest of (earliest affordable, next completion).
        nxt_comp = _next_future_completion()
        if not waiting:
            if nxt_comp is not None:
                _advance(nxt_comp)
                continue
            stalled = True
            stalled_reason = (
                "Lagergrenze zu klein für verbleibende Upgrades."
                if cap_blocked
                else "Keine Beute pro Stunde und Bestand deckt keines der offenen Upgrades."
            )
            break

        # Rule 5: earliest affordable time first, tie-broken by highest priority.
        waiting.sort(key=lambda x: (round(x[0], 6), x[1]))
        earliest_afford_t = waiting[0][0]
        if nxt_comp is not None and nxt_comp < earliest_afford_t - 1e-6:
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

    remaining_lvls = sum(max(0, i.max_level - i.current_level) for i in instances)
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
        stalled=stalled,
        stalled_reason=stalled_reason,
        unscheduled_count=remaining_lvls,
    )
