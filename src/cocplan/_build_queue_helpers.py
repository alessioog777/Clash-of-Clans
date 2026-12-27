"""Internal helpers for ``cocplan.build_queue`` (busy specs, priority, capacity deltas)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from cocdata import GameData, TownHallWeapon, load_game_data
from cocplan.account import HV_RESOURCES, AccountProfile
from cocplan.build_queue_models import QueueKind
from cocplan.menu_config import DEFAULT_DECO_ONLY_IDS, DEFAULT_MENU_PRIORITY_TIERS
from cocplan.menu_scan import parse_duration_seconds, resolve_scan_entity
from cocplan.pricing import apply_discount

__all__ = [
    "EPS",
    "STORAGE_CAPACITY_MAP",
    "SimInstance",
    "collect_initial_busy",
    "collect_instances",
    "next_step_spec",
    "normalize_res_map",
    "parse_busy_spec",
    "pr37_tier_lookup",
    "priority_key",
    "resolve_price_overrides",
    "storage_cap_delta",
]

EPS = 1e-6
STORAGE_CAPACITY_MAP: dict[str, tuple[str, str]] = {
    "gold_storage": ("gold", "storage_capacity"),
    "elixir_storage": ("elixir", "storage_capacity"),
    "dark_elixir_storage": ("dark_elixir", "dark_elixir_capacity"),
}


@dataclass
class SimInstance:
    """Mutable state of one building, trap, hero, or TH weapon instance during simulation."""

    name: str
    kind: QueueKind
    index: int
    current_level: int
    max_level: int
    is_required_th: bool
    busy_until: float = 0.0
    pending_level: int | None = None


def _weapon_by_id(wid: str, gd: GameData) -> TownHallWeapon | None:
    th_def = gd.buildings.get("town_hall")
    if th_def is None:
        return None
    for w in th_def.weapons:
        if w.id == wid:
            return w
    return None


def _weapon_for_th(th: int, gd: GameData) -> TownHallWeapon | None:
    th_def = gd.buildings.get("town_hall")
    if th_def is None:
        return None
    for w in th_def.weapons:
        if w.town_hall_level == th:
            return w
    return None


def pr37_tier_lookup() -> dict[str, tuple[int, int, str]]:
    """Map entity IDs to their PR 37 (``cocplan.menu_config``) priority rank."""
    table: dict[str, tuple[int, int, str]] = {}
    for t_idx, (tier_name, members) in enumerate(DEFAULT_MENU_PRIORITY_TIERS):
        for p_idx, eid in enumerate(members):
            table[eid] = (t_idx, p_idx, tier_name)
    return table


def _resolve_entity_kind(name: str, gd: GameData) -> tuple[str, QueueKind] | None:
    norm = name.strip().lower().replace(" ", "_")
    if norm in gd.heroes:
        return norm, "hero"
    if norm in gd.buildings:
        return norm, "building"
    if norm in gd.traps:
        return norm, "trap"
    th_def = gd.buildings.get("town_hall")
    if th_def is not None:
        low = name.strip().casefold()
        for w in th_def.weapons:
            if norm == w.id or low in (w.name.casefold(), w.name_de.casefold()):
                return w.id, "weapon"
    return resolve_scan_entity(name.strip(), gd)


def parse_busy_spec(spec: str, game_data: GameData | None = None) -> tuple[str, QueueKind, int]:
    """Parse ``'name=2d22h'`` (or seconds) into ``(entity_id, kind, remaining_seconds)``."""
    if not isinstance(spec, str) or "=" not in spec:
        raise ValueError(f"busy spec must be 'name=duration', got {spec!r}")
    raw_name, raw_dur = spec.split("=", 1)
    gd = load_game_data() if game_data is None else game_data
    resolved = _resolve_entity_kind(raw_name, gd)
    if resolved is None:
        raise ValueError(f"busy spec has unknown entity {raw_name!r}")
    dur_txt = raw_dur.strip()
    if dur_txt.isdigit():
        rem_s = int(dur_txt)
    else:
        parsed = parse_duration_seconds(dur_txt)
        if parsed is None:
            raise ValueError(f"busy spec has empty duration for {raw_name!r}")
        rem_s = parsed
    return resolved[0], resolved[1], rem_s


def storage_cap_delta(bid: str, from_lvl: int, to_lvl: int, gd: GameData) -> tuple[str, int] | None:
    """Return ``(resource, delta_capacity)`` gained when a storage finishes upgrading."""
    info = STORAGE_CAPACITY_MAP.get(bid)
    if info is None:
        return None
    res, attr = info
    bdef = gd.buildings[bid]
    new_cap = int(getattr(bdef.get_level(to_lvl), attr) or 0)
    old_cap = 0 if from_lvl <= 0 else int(getattr(bdef.get_level(from_lvl), attr) or 0)
    delta = max(0, new_cap - old_cap)
    return (res, delta) if delta > 0 else None


def priority_key(
    inst: SimInstance,
    target_th: int,
    pr37: Mapping[str, tuple[int, int, str]],
    gd: GameData,
    blocked_resources: frozenset[str] = frozenset(),
) -> tuple[tuple[int, int, int, int, str, int], str]:
    """Compute deterministic priority rank and short English reason for ``inst``."""
    if inst.is_required_th:
        return (
            (0, 0, 0, inst.current_level, inst.name, inst.index),
            f"required for town hall {target_th}",
        )

    if blocked_resources and inst.kind == "building" and inst.name in STORAGE_CAPACITY_MAP:
        cap_res = STORAGE_CAPACITY_MAP[inst.name][0]
        if cap_res in blocked_resources:
            return (
                (0, 1, 0, inst.current_level, inst.name, inst.index),
                f"storage capacity for {cap_res}",
            )

    if inst.name in pr37:
        t_idx, p_idx, tier_name = pr37[inst.name]
        reason = "hero upgrade" if inst.kind == "hero" else f"priority {tier_name}"
        return ((1, t_idx, p_idx, inst.current_level, inst.name, inst.index), reason)

    if inst.kind == "trap":
        return ((2, 3, 0, inst.current_level, inst.name, inst.index), "fallback trap")
    if inst.kind == "hero":
        return ((2, 0, 0, inst.current_level, inst.name, inst.index), "hero upgrade")
    if inst.kind == "weapon":
        return (
            (0, 0, 0, inst.current_level, inst.name, inst.index),
            f"required for town hall {target_th}",
        )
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


def resolve_price_overrides(
    profile: AccountProfile,
    explicit: Mapping[tuple[str, int], int] | None,
) -> dict[tuple[str, int], int]:
    """Merge menu-scanned prices from ``profile.menu_prices`` with explicit overrides."""
    out: dict[tuple[str, int], int] = {}
    for key, price in profile.menu_prices.items():
        if ":" in key:
            eid, lvl_s = key.rsplit(":", 1)
            if lvl_s.isdigit():
                out[(eid, int(lvl_s))] = int(price)
    if explicit:
        for (eid, lvl), price in explicit.items():
            if type(lvl) is not int or lvl < 1:
                raise ValueError(f"price_overrides level must be int >= 1, got {lvl!r}")
            if type(price) is not int or price < 0:
                raise ValueError(f"price_overrides price must be int >= 0, got {price!r}")
            out[(eid, lvl)] = price
    return out


def next_step_spec(
    inst: SimInstance,
    gd: GameData,
    discount_factor: float | None,
    price_overrides: Mapping[tuple[str, int], int] | None = None,
    *,
    from_level: int | None = None,
) -> tuple[int, str, int]:
    """Return ``(price, resource, duration_s)`` for ``(from_level or current_level) + 1``."""
    base_lvl = inst.current_level if from_level is None else from_level
    next_lvl = base_lvl + 1
    if inst.kind == "building":
        lv = gd.buildings[inst.name].get_level(next_lvl)
        dur = lv.build_time_seconds
    elif inst.kind == "trap":
        lv = gd.traps[inst.name].get_level(next_lvl)
        dur = lv.build_time_seconds
    elif inst.kind == "weapon":
        weapon = _weapon_by_id(inst.name, gd)
        if weapon is None:
            raise KeyError(f"Unknown Town Hall weapon {inst.name!r}")
        lv = weapon.get_level(next_lvl)
        dur = lv.build_time_seconds
    else:
        lv = gd.heroes[inst.name].get_level(next_lvl)
        dur = lv.upgrade_time_seconds
    base_price = apply_discount(lv.cost, discount_factor)
    override = price_overrides.get((inst.name, next_lvl)) if price_overrides else None
    if override is not None and override < lv.cost:
        price = override if discount_factor is None else min(base_price, override)
    else:
        price = base_price
    resource = "free" if price == 0 else lv.resource
    return price, resource, dur


def collect_instances(profile: AccountProfile, gd: GameData) -> list[SimInstance]:
    """Collect every non-deco, non-wall, non-TH instance below TH maximum."""
    th = profile.town_hall_level
    limits = gd.town_hall_limits[th]
    instances: list[SimInstance] = []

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
        placed_sorted = sorted(placed)
        idx = 0
        for _ in range(max(0, expected - len(placed))):
            if l1.cost == 0 and l1.build_time_seconds == 0 and lim.max_level == 1:
                continue
            idx += 1
            instances.append(SimInstance(bid, "building", idx, 0, lim.max_level, is_paid_new))
        for cur in placed_sorted:
            idx += 1
            if cur < lim.max_level:
                instances.append(SimInstance(bid, "building", idx, cur, lim.max_level, False))

    for tid, lim in sorted(limits.traps.items()):
        if lim.max_count == 0:
            continue
        placed_sorted = sorted(profile.traps.get(tid, ()))
        idx = 0
        for _ in range(max(0, lim.max_count - len(placed_sorted))):
            idx += 1
            instances.append(SimInstance(tid, "trap", idx, 0, lim.max_level, False))
        for cur in placed_sorted:
            idx += 1
            if cur < lim.max_level:
                instances.append(SimInstance(tid, "trap", idx, cur, lim.max_level, False))

    for hid, lim in sorted(limits.heroes.items()):
        if lim.max_count == 0:
            continue
        hstate = profile.heroes.get(hid)
        cur = 0 if hstate is None else hstate.level
        if cur < lim.max_level:
            instances.append(SimInstance(hid, "hero", 1, cur, lim.max_level, False))

    weapon = _weapon_for_th(th, gd)
    if weapon is not None and len(weapon.levels) > 1:
        placed_w = profile.buildings.get(weapon.id, ())
        cur_w = placed_w[0] if placed_w else 1
        if cur_w < len(weapon.levels):
            instances.append(SimInstance(weapon.id, "weapon", 1, cur_w, len(weapon.levels), True))

    return instances


def _entity_max_level(eid: str, kind: QueueKind, th: int, gd: GameData) -> int:
    limits = gd.town_hall_limits[th]
    if kind == "building":
        lim = limits.buildings.get(eid)
        return 0 if lim is None else lim.max_level
    if kind == "trap":
        lim = limits.traps.get(eid)
        return 0 if lim is None else lim.max_level
    if kind == "hero":
        lim = limits.heroes.get(eid)
        return 0 if lim is None else lim.max_level
    weapon = _weapon_by_id(eid, gd)
    return len(weapon.levels) if weapon is not None else 0


def _pick_busy_instance(
    instances: list[SimInstance],
    eid: str,
    kind: QueueKind,
    target_level: int | None,
    marked: set[int],
    max_level: int,
    warnings: list[str],
) -> tuple[int, SimInstance] | None:
    if target_level is not None:
        if max_level > 0 and target_level > max_level:
            return None
        for idx_i, inst in enumerate(instances):
            if (
                inst.name == eid
                and inst.kind == kind
                and idx_i not in marked
                and inst.current_level == target_level - 1
            ):
                return idx_i, inst
        return None
    cands = [
        (idx_i, inst)
        for idx_i, inst in enumerate(instances)
        if inst.name == eid and inst.kind == kind and idx_i not in marked
    ]
    if not cands:
        return None
    built = [c for c in cands if c[1].current_level > 0]
    pool = built if built else cands
    levels = sorted({inst.current_level for _, inst in pool})
    if len(levels) > 1:
        warnings.append(
            f"Laufender Auftrag '{eid}' ohne Ziel-Level: Instanzwahl nicht eindeutig "
            f"(Level {', '.join(str(lv) for lv in levels)})."
        )
    return pool[0]


def _full_upgrade_duration(eid: str, kind: QueueKind, target_lvl: int | None, gd: GameData) -> int:
    if target_lvl is None or target_lvl < 1:
        return 0
    try:
        if kind == "building":
            return gd.buildings[eid].get_level(target_lvl).build_time_seconds
        if kind == "trap":
            return gd.traps[eid].get_level(target_lvl).build_time_seconds
        if kind == "hero":
            return gd.heroes[eid].get_level(target_lvl).upgrade_time_seconds
        weapon = _weapon_by_id(eid, gd)
        return weapon.get_level(target_lvl).build_time_seconds if weapon is not None else 0
    except KeyError:
        return 0


def collect_initial_busy(
    profile: AccountProfile,
    busy: Sequence[str | tuple[str, int]] | None,
    builders: int,
    start_dt: datetime,
    instances: list[SimInstance],
    gd: GameData,
) -> tuple[list[float], dict[str, datetime | None], float, list[str]]:
    """Initialize builder/hero busy timers and warnings from profile + ``--busy`` flags."""
    jobs: list[tuple[str, QueueKind, int | None, int | None]] = [
        (u.name, u.kind, u.remaining_s, u.target_level) for u in profile.in_progress
    ]
    seen_in_prog = {u.name for u in profile.in_progress}
    for hid, hstate in sorted(profile.heroes.items()):
        if hstate.status == "upgrading" and hid not in seen_in_prog:
            jobs.append((hid, "hero", hstate.remaining_s, hstate.level + 1))

    overridden: set[int] = set()
    for entry in busy or ():
        if isinstance(entry, str):
            eid, kind, rem_s = parse_busy_spec(entry, gd)
        elif isinstance(entry, tuple) and len(entry) == 2:
            resolved = _resolve_entity_kind(entry[0], gd)
            if resolved is None:
                raise ValueError(f"busy entry has unknown entity {entry[0]!r}")
            if type(entry[1]) is not int or entry[1] < 0:
                raise ValueError(f"busy duration must be int >= 0, got {entry[1]!r}")
            eid, kind, rem_s = resolved[0], resolved[1], entry[1]
        else:
            raise ValueError(f"busy entry must be 'name=dur' or (name, seconds), got {entry!r}")

        match_idx = next(
            (i for i, (n, _, _, _) in enumerate(jobs) if n == eid and i not in overridden), None
        )
        if match_idx is not None:
            old_target = jobs[match_idx][3]
            jobs[match_idx] = (eid, kind, rem_s, old_target)
            overridden.add(match_idx)
        else:
            jobs.append((eid, kind, rem_s, None))

    warnings: list[str] = []
    if profile.builders.busy > len(jobs):
        extra = profile.builders.busy - len(jobs)
        warnings.append(
            f"{extra} belegte(r) Bauarbeiter ohne bekannte Restzeit: wird als frei angenommen."
        )

    builder_free_at = [0.0] * builders
    busy_until: dict[str, datetime | None] = {str(b): None for b in range(1, builders + 1)}
    hero_busy_until = 0.0
    marked_insts: set[int] = set()

    for eid, kind, rem_s, target_level in jobs:
        max_lvl = _entity_max_level(eid, kind, profile.town_hall_level, gd)
        picked = _pick_busy_instance(
            instances, eid, kind, target_level, marked_insts, max_lvl, warnings
        )
        inst = picked[1] if picked is not None else None
        idx_i = picked[0] if picked is not None else None
        if inst is not None:
            eff_target: int | None = min(
                inst.max_level, target_level if target_level is not None else inst.current_level + 1
            )
        elif eid == "town_hall" and target_level is None:
            eff_target = profile.town_hall_level + 1
        else:
            eff_target = target_level
        if rem_s is None:
            est_s = _full_upgrade_duration(eid, kind, eff_target, gd)
            warnings.append(
                f"Laufender Auftrag '{eid}' ({kind}) ohne bekannte Restzeit: "
                f"volle Bauzeit als belegt angenommen."
            )
            rem_s = est_s
        if rem_s == 0:
            if inst is not None and eff_target is not None and idx_i is not None:
                inst.current_level = max(inst.current_level, eff_target)
                marked_insts.add(idx_i)
            continue
        if kind == "hero":
            hero_busy_until = max(hero_busy_until, float(rem_s))
        if inst is not None and idx_i is not None:
            inst.busy_until = max(inst.busy_until, float(rem_s))
            inst.pending_level = eff_target
            marked_insts.add(idx_i)
        slot = next((b for b, t in enumerate(builder_free_at) if t <= EPS), None)
        if slot is None:
            warnings.append(
                f"Mehr laufende Aufträge als Bauarbeiter ({builders}); "
                f"'{eid}' konnte keinem Bauarbeiter zugewiesen werden."
            )
            continue
        builder_free_at[slot] = float(rem_s)
        busy_until[str(slot + 1)] = start_dt + timedelta(seconds=rem_s)

    return builder_free_at, busy_until, hero_busy_until, warnings


def normalize_res_map(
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
