"""Reconstruct and merge ``AccountProfile`` snapshots from English/German builder-menu rows."""

import re
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from cocdata import GameData, id_for_name, load_game_data
from cocplan.account import (
    HV_RESOURCES,
    AccountProfile,
    BuildersState,
    HeroState,
    InProgressUpgrade,
    StorageState,
)
from cocplan.menu_resolver import resolve_menu_name

__all__ = [
    "MenuScanResult",
    "MenuScanWarning",
    "merge_profile",
    "parse_duration_seconds",
    "profile_from_menu",
    "resolve_scan_entity",
    "scan_menu",
]

_DURATION_PART_RE = re.compile(r"(\d+)\s*([dhms])", re.IGNORECASE)
_DURATION_UNITS: dict[str, int] = {"d": 86_400, "h": 3_600, "m": 60, "s": 1}

_SCANNED_ESTIMATE_ROOTS: frozenset[str] = frozenset(
    "town_hall_level buildings traps walls heroes storages builders max_unlisted".split()
)


class MenuScanWarning(UserWarning):
    """Warning emitted when builder-menu rows contradict ``cocdata`` rules."""


@dataclass(frozen=True, slots=True)
class MenuScanResult:
    """Full outcome of converting builder-menu rows into an ``AccountProfile``."""

    profile: AccountProfile
    warnings: tuple[str, ...]
    unlisted_max: dict[str, str]
    not_built: tuple[str, ...]
    in_progress: tuple[str, ...]


def parse_duration_seconds(raw: object) -> int | None:
    """Parse duration strings like ``'2d 22h'`` or ``'12h'`` into seconds, or ``None``."""
    if raw is None:
        return None
    if type(raw) is int:
        if raw < 0:
            raise ValueError(f"duration must be >= 0, got {raw!r}")
        return raw
    if not isinstance(raw, str):
        raise ValueError(f"duration must be str, int, or None, got {raw!r}")
    text = raw.strip()
    if not text or text == "-":
        return None
    matches = _DURATION_PART_RE.findall(text)
    if not matches:
        raise ValueError(f"Unparseable duration string: {raw!r}")
    return sum(int(num) * _DURATION_UNITS[unit.lower()] for num, unit in matches)


def resolve_scan_entity(
    name: str,
    game_data: GameData,
) -> tuple[str, Literal["building", "trap", "hero"]] | None:
    """Resolve an English (preferred) or German menu row name to ``(entity_id, kind)``."""
    if not isinstance(name, str) or not name.strip():
        return None
    eid = id_for_name(name)
    if eid is None:
        resolved = resolve_menu_name(name, game_data)
        if resolved is None:
            return None
        return resolved.cocdata_id, resolved.entity_kind
    if eid in game_data.buildings:
        return eid, "building"
    if eid in game_data.traps:
        return eid, "trap"
    if eid in game_data.heroes:
        return eid, "hero"
    return None


def _normalize_storages(storages: object) -> dict[str, StorageState]:
    if not isinstance(storages, Mapping):
        raise ValueError("storages must be a mapping of resource -> StorageState/dict/int")
    out: dict[str, StorageState] = {}
    for res in HV_RESOURCES:
        if res not in storages:
            raise ValueError(f"storages is missing required resource {res!r}")
        val = storages[res]
        if isinstance(val, StorageState):
            out[res] = val
        elif isinstance(val, Mapping):
            out[res] = StorageState.from_dict(val, field_name=f"storages[{res!r}]")
        elif type(val) is int:
            out[res] = StorageState(amount=val, capacity=val)
        else:
            raise ValueError(f"storages[{res!r}] invalid type {type(val).__name__}")
    for res in storages:
        if res not in HV_RESOURCES:
            raise ValueError(f"storages contains unknown Home Village resource {res!r}")
    return out


def _normalize_builders(builders: object) -> BuildersState:
    if isinstance(builders, BuildersState):
        return builders
    if isinstance(builders, Mapping):
        return BuildersState.from_dict(builders, field_name="builders")
    if isinstance(builders, tuple) and len(builders) == 2:
        return BuildersState(free=builders[0], total=builders[1])
    raise ValueError("builders must be BuildersState, {'free', 'total'} mapping, or (free, total)")


def _infer_min_level_from_time(
    entity_id: str,
    kind: Literal["building", "trap", "hero"],
    remaining_seconds: int | None,
    max_level: int,
    gd: GameData,
) -> int:
    if remaining_seconds is None or remaining_seconds <= 0:
        return 1
    if kind == "hero":
        levels = gd.heroes[entity_id].levels
        cands = [lv.level for lv in levels if lv.upgrade_time_seconds >= remaining_seconds]
    else:
        pool = gd.buildings if kind == "building" else gd.traps
        levels = pool[entity_id].levels
        cands = [lv.level for lv in levels if lv.build_time_seconds >= remaining_seconds]
    if not cands:
        return max(1, min(max_level, len(levels) - 1)) if max_level > 0 else 1
    inferred = max(1, min(cands) - 1)
    return min(inferred, max_level) if max_level > 0 else inferred


def _is_new_marker(target_level: object) -> bool:
    return isinstance(target_level, str) and target_level.strip().lower() == "new"


def _fill_unlisted_pool(
    label: str,
    limit_table: Mapping[str, Any],
    placed_map: dict[str, list[int]],
    new_counts: Mapping[str, int],
    town_hall: int,
    builders_total: int,
    warn_list: list[str],
    unlisted_max: dict[str, str],
) -> None:
    for eid, lim in sorted(limit_table.items()):
        if eid in ("town_hall", "wall") or lim.max_count == 0:
            continue
        placed = placed_map.get(eid, [])
        n_new = new_counts.get(eid, 0)
        total_seen = len(placed) + n_new
        if total_seen > lim.max_count:
            warn_list.append(
                f"{label} {eid!r}: Anzahl {total_seen} (gebaut={len(placed)}, neu={n_new}) "
                f"überschreitet TH{town_hall}-Limit ({lim.max_count})."
            )
            continue
        expected = lim.max_count
        if eid == "bobs_hut" and builders_total < 6:
            expected = 0
        elif eid == "builder_hut":
            expected = min(lim.max_count, builders_total)
        missing = expected - total_seen
        if missing > 0:
            placed_map.setdefault(eid, []).extend([lim.max_level] * missing)
            unlisted_max[eid] = (
                "max (nicht gelistet)"
                if total_seen == 0
                else f"max (nicht gelistet, {missing}/{expected})"
            )


def scan_menu(
    rows: Sequence[Mapping[str, Any]],
    town_hall: int,
    storages: Mapping[str, StorageState | Mapping[str, int] | int],
    builders: BuildersState | Mapping[str, int] | tuple[int, int],
    *,
    game_data: GameData | None = None,
) -> MenuScanResult:
    """Reconstruct an ``AccountProfile`` from builder-menu rows without silent corrections."""
    gd = load_game_data() if game_data is None else game_data
    if type(town_hall) is not int or town_hall not in gd.town_hall_limits:
        raise ValueError(
            f"town_hall must be a valid TH int in cocdata "
            f"({min(gd.town_hall_limits)}..{max(gd.town_hall_limits)}), got {town_hall!r}"
        )
    if isinstance(rows, (str, bytes)) or not isinstance(rows, Sequence):
        raise ValueError("rows must be a sequence of row dicts")

    norm_storages = _normalize_storages(storages)
    norm_builders = _normalize_builders(builders)
    limits = gd.town_hall_limits[town_hall]

    warn_list: list[str] = []
    buildings_map: dict[str, list[int]] = {}
    traps_map: dict[str, list[int]] = {}
    walls_map: dict[int, int] = {}
    heroes_map: dict[str, HeroState] = {}
    new_counts: dict[str, int] = {}
    in_progress_ids: set[str] = set()
    in_progress_items: list[InProgressUpgrade] = []
    estimated: dict[str, str] = {}
    in_progress_total = 0

    for idx, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"rows[{idx}] must be a mapping")
        name = row.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"rows[{idx}].name must be a non-empty str, got {name!r}")
        count = row.get("count", 1)
        if type(count) is not int or count < 1:
            raise ValueError(f"rows[{idx}].count must be an int >= 1, got {count!r}")
        in_prog = bool(row.get("in_progress", False))
        target_raw = row.get("target_level")
        time_sec = parse_duration_seconds(row.get("time"))

        resolved = resolve_scan_entity(name, gd)
        if resolved is None:
            warn_list.append(f"rows[{idx}]: Unbekannter Eintrag {name!r} (nicht in cocdata).")
            continue
        eid, kind = resolved
        if in_prog:
            in_progress_ids.add(eid)
            in_progress_total += count

        # Town Hall row
        if eid == "town_hall":
            if in_prog:
                tgt_th = target_raw if type(target_raw) is int else town_hall + 1
                item = InProgressUpgrade(eid, kind, time_sec, tgt_th, target_raw is None)
                in_progress_items.extend([item] * count)
            if type(target_raw) is int and target_raw != town_hall + 1:
                warn_list.append(
                    f"Town Hall: Ziel-Level {target_raw} widerspricht aktuellem TH{town_hall} "
                    f"(erwartet {town_hall + 1})."
                )
            continue

        # Wall rows
        if eid == "wall":
            if in_prog:
                tgt_w = target_raw if type(target_raw) is int else None
                in_progress_items.extend([InProgressUpgrade(eid, kind, time_sec, tgt_w)] * count)
            wall_lim = limits.buildings.get("wall")
            max_w_lvl = 0 if wall_lim is None else wall_lim.max_level
            if _is_new_marker(target_raw):
                new_counts["wall"] = new_counts.get("wall", 0) + count
                continue
            if type(target_raw) is not int:
                warn_list.append(f"Wall: ungültiges target_level={target_raw!r}.")
                continue
            if target_raw > max_w_lvl:
                warn_list.append(
                    f"Wall: Ziel-Level {target_raw} überschreitet TH{town_hall}-Max ({max_w_lvl})."
                )
            if target_raw < 2:
                warn_list.append(f"Wall: Ziel-Level {target_raw} ist kleiner als 2.")
                continue
            walls_map[target_raw - 1] = walls_map.get(target_raw - 1, 0) + count
            continue

        # Hero, building, and trap rows share identical TH-limit and target-level handling.
        lim_table = (
            limits.heroes
            if kind == "hero"
            else (limits.buildings if kind == "building" else limits.traps)
        )
        label = kind.capitalize()
        lim = lim_table.get(eid)
        max_cnt, max_lvl = (0, 0) if lim is None else (lim.max_count, lim.max_level)
        if max_cnt == 0:
            warn_list.append(f"{label} {eid!r}: nicht freigeschaltet auf TH{town_hall}.")
        if kind == "hero" and count > max(1, max_cnt):
            warn_list.append(
                f"Hero {eid!r}: Anzahl {count} überschreitet TH{town_hall}-Limit ({max_cnt})."
            )
        if _is_new_marker(target_raw):
            if in_prog:
                in_progress_items.extend([InProgressUpgrade(eid, kind, time_sec, 1)] * count)
            new_counts[eid] = new_counts.get(eid, 0) + count
            continue
        if in_prog and target_raw is None:
            inferred = _infer_min_level_from_time(eid, kind, time_sec, max_lvl, gd)
            est_target = inferred + 1
            in_progress_items.extend(
                [InProgressUpgrade(eid, kind, time_sec, est_target, True)] * count
            )
            if kind == "hero":
                heroes_map[eid] = HeroState(
                    level=inferred, status="upgrading", remaining_s=time_sec
                )
            else:
                (buildings_map if kind == "building" else traps_map).setdefault(eid, []).extend(
                    [inferred] * count
                )
            time_txt = f" (Restzeit {row.get('time')})" if row.get("time") else ""
            est_prefix = "heroes" if kind == "hero" else f"{kind}s"
            estimated[f"{est_prefix}.{eid}"] = (
                f"im Ausbau{time_txt}: Ziel-Level {est_target} geschätzt "
                f"(Mindestlevel {inferred} aus Restzeit abgeleitet)"
            )
            continue
        if in_prog:
            tgt = target_raw if type(target_raw) is int else None
            in_progress_items.extend([InProgressUpgrade(eid, kind, time_sec, tgt)] * count)
        if type(target_raw) is not int or target_raw < 2:
            warn_list.append(f"{label} {eid!r}: ungültiges target_level={target_raw!r}.")
            continue
        if max_lvl > 0 and target_raw > max_lvl:
            warn_list.append(
                f"{label} {eid!r}: Ziel-Level {target_raw} überschreitet "
                f"TH{town_hall}-Maximum ({max_lvl})."
            )
        if kind == "hero":
            heroes_map[eid] = HeroState(
                level=target_raw - 1,
                status="upgrading" if in_prog else "ready",
                remaining_s=time_sec if in_prog else None,
            )
        else:
            (buildings_map if kind == "building" else traps_map).setdefault(eid, []).extend(
                [target_raw - 1] * count
            )

    if in_progress_total > norm_builders.busy:
        warn_list.append(
            f"Bauarbeiter-Widerspruch: {in_progress_total} laufende Upgrades, aber nur "
            f"{norm_builders.busy} Bauarbeiter beschäftigt "
            f"({norm_builders.free}/{norm_builders.total} frei)."
        )
    unlisted_max: dict[str, str] = {}
    for label, tbl, store in (
        ("Building", limits.buildings, buildings_map),
        ("Trap", limits.traps, traps_map),
    ):
        _fill_unlisted_pool(
            label, tbl, store, new_counts, town_hall, norm_builders.total, warn_list, unlisted_max
        )
    for hid, lim in sorted(limits.heroes.items()):
        if lim.max_count > 0 and hid not in heroes_map and hid not in new_counts:
            heroes_map[hid] = HeroState(level=lim.max_level, status="ready")
            unlisted_max[hid] = "max (nicht gelistet)"
    wall_lim = limits.buildings.get("wall")
    if wall_lim is not None and wall_lim.max_count > 0:
        total_walls = sum(walls_map.values()) + new_counts.get("wall", 0)
        if total_walls > wall_lim.max_count:
            warn_list.append(
                f"Wall: Anzahl {total_walls} überschreitet "
                f"TH{town_hall}-Limit ({wall_lim.max_count})."
            )
        elif total_walls < wall_lim.max_count:
            missing_walls = wall_lim.max_count - total_walls
            walls_map[wall_lim.max_level] = walls_map.get(wall_lim.max_level, 0) + missing_walls
            unlisted_max["wall"] = (
                f"max (nicht gelistet, {missing_walls}x Level {wall_lim.max_level})"
            )
    if unlisted_max:
        estimated["max_unlisted"] = "max (nicht gelistet) — " + "; ".join(
            f"{k}: {v}" for k, v in sorted(unlisted_max.items())
        )

    from cocplan.pricing import analyze_pricing

    pricing = analyze_pricing(rows, game_data=gd)
    menu_prices = {
        f"{c.entity_id}:{c.target_level}": c.menu_price
        for c in pricing.comparisons
        if c.menu_price < c.normal_cost
    }
    profile = AccountProfile(
        town_hall,
        {k: tuple(sorted(v, reverse=True)) for k, v in sorted(buildings_map.items()) if v},
        {k: v for k, v in sorted(walls_map.items()) if v > 0},
        dict(sorted(heroes_map.items())),
        {},
        {},
        {},
        norm_storages,
        norm_builders,
        traps={k: tuple(sorted(v, reverse=True)) for k, v in sorted(traps_map.items()) if v},
        estimated=estimated,
        in_progress=tuple(in_progress_items),
        menu_prices=menu_prices,
    )
    return MenuScanResult(
        profile,
        tuple(warn_list),
        unlisted_max,
        tuple(sorted(new_counts)),
        tuple(sorted(in_progress_ids)),
    )


def profile_from_menu(
    rows: Sequence[Mapping[str, Any]],
    town_hall: int,
    storages: Mapping[str, StorageState | Mapping[str, int] | int],
    builders: BuildersState | Mapping[str, int] | tuple[int, int],
    *,
    warnings_out: list[str] | None = None,
    game_data: GameData | None = None,
) -> AccountProfile:
    """Build an ``AccountProfile`` from menu rows and emit ``MenuScanWarning`` on conflicts."""
    result = scan_menu(rows, town_hall, storages, builders, game_data=game_data)
    for msg in result.warnings:
        warnings.warn(msg, MenuScanWarning, stacklevel=2)
        if warnings_out is not None:
            warnings_out.append(msg)
    return result.profile


def merge_profile(old: AccountProfile, scan: AccountProfile) -> AccountProfile:
    """Merge a menu ``scan`` into ``old``, overwriting estimates and shrinking ``estimated``."""
    if not isinstance(old, AccountProfile) or not isinstance(scan, AccountProfile):
        raise ValueError("merge_profile requires two AccountProfile instances")

    merged_heroes = dict(scan.heroes)
    resolved_hero_estimates: set[str] = set()
    for hid, hstate in scan.heroes.items():
        est_key = f"heroes.{hid}"
        if (
            est_key in scan.estimated
            and hstate.status == "upgrading"
            and hid in old.heroes
            and est_key not in old.estimated
            and "heroes" not in old.estimated
        ):
            merged_heroes[hid] = HeroState(old.heroes[hid].level, "upgrading", hstate.remaining_s)
            resolved_hero_estimates.add(est_key)

    troops = scan.troops or dict(old.troops)
    spells = scan.spells or dict(old.spells)
    siege = scan.siege_machines or dict(old.siege_machines)
    equipment = scan.equipment or dict(old.equipment)
    builder_base = scan.builder_base if scan.builder_base is not None else old.builder_base
    overwritten = {
        k
        for k in ("troops", "spells", "siege_machines", "equipment", "builder_base")
        if getattr(scan, k)
    }
    merged_estimated = {
        k: v
        for k, v in old.estimated.items()
        if k.split(".", 1)[0] not in _SCANNED_ESTIMATE_ROOTS and k not in overwritten
    }
    merged_estimated.update(
        {k: v for k, v in scan.estimated.items() if k not in resolved_hero_estimates}
    )
    merged_in_progress = tuple(
        InProgressUpgrade(u.name, u.kind, u.remaining_s, merged_heroes[u.name].level + 1, False)
        if u.kind == "hero" and f"heroes.{u.name}" in resolved_hero_estimates
        else u
        for u in scan.in_progress
    )
    return AccountProfile(
        scan.town_hall_level,
        dict(scan.buildings),
        dict(scan.walls),
        merged_heroes,
        troops,
        spells,
        siege,
        dict(scan.storages),
        scan.builders,
        traps=dict(scan.traps),
        equipment=equipment,
        builder_base=builder_base,
        estimated=dict(sorted(merged_estimated.items())),
        in_progress=merged_in_progress,
        menu_prices=dict(scan.menu_prices),
    )
