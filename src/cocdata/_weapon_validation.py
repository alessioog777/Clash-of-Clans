"""Validation helper for Town Hall weapons and their upgrade level tables."""

from collections.abc import Callable

from cocdata.models import TownHallWeapon


def validate_weapon_entry(
    bid: str,
    weapon: TownHallWeapon,
    max_th: int,
    *,
    error_cls: type[Exception],
    valid_target_types: frozenset[str],
    validate_metadata: Callable[[str, str, str], None],
    validate_resource: Callable[[str, str, str], None],
) -> None:
    """Validate one ``TownHallWeapon`` including its level table when present."""
    ctx = f"{bid}.weapons[{weapon.id}]"
    if not weapon.id or not weapon.name:
        raise error_cls(f"{ctx}: weapon id and name must be non-empty")
    validate_metadata(ctx, weapon.source, weapon.fetched_at)
    if weapon.town_hall_level < 1 or weapon.town_hall_level > max_th:
        raise error_cls(f"{ctx}: town_hall_level {weapon.town_hall_level} out of range")
    if weapon.dps <= 0 or weapon.range_tiles <= 0 or weapon.targets <= 0:
        raise error_cls(f"{ctx}: dps, range_tiles and targets must be positive")
    if weapon.death_damage < 0:
        raise error_cls(f"{ctx}: death_damage cannot be negative")
    if weapon.target_type not in valid_target_types:
        raise error_cls(f"{ctx}: invalid target_type {weapon.target_type!r}")
    if not weapon.levels:
        raise error_cls(f"{ctx}: weapon must define at least one level")

    prev_cost: int | None = None
    prev_hp: int | None = None
    prev_dps: float | None = None
    for expected_level, lvl in enumerate(weapon.levels, start=1):
        lctx = f"{ctx} L{lvl.level}"
        if lvl.level != expected_level:
            raise error_cls(
                f"{ctx}: levels must be contiguous starting at 1 "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.cost < 0 or (lvl.level > 1 and lvl.cost <= 0):
            raise error_cls(f"{lctx}: cost must be positive for level > 1")
        validate_resource(lctx, "resource", lvl.resource)
        if lvl.build_time_seconds < 0:
            raise error_cls(f"{lctx}: build_time_seconds cannot be negative")
        if lvl.hitpoints <= 0 or lvl.dps <= 0:
            raise error_cls(f"{lctx}: hitpoints and dps must be positive")
        if lvl.death_damage < 0:
            raise error_cls(f"{lctx}: death_damage cannot be negative")
        if prev_cost is not None and lvl.cost < prev_cost:
            raise error_cls(f"{lctx}: cost ({lvl.cost}) cannot decrease below {prev_cost}")
        if prev_hp is not None and lvl.hitpoints < prev_hp:
            raise error_cls(f"{lctx}: hitpoints ({lvl.hitpoints}) cannot decrease below {prev_hp}")
        if prev_dps is not None and lvl.dps < prev_dps:
            raise error_cls(f"{lctx}: dps ({lvl.dps}) cannot decrease below {prev_dps}")
        prev_cost, prev_hp, prev_dps = lvl.cost, lvl.hitpoints, lvl.dps

    top = weapon.levels[-1]
    if top.dps != weapon.dps:
        raise error_cls(f"{ctx}: top level dps ({top.dps}) must match weapon dps ({weapon.dps})")
    if top.death_damage != weapon.death_damage:
        raise error_cls(
            f"{ctx}: top level death_damage ({top.death_damage}) must match "
            f"weapon death_damage ({weapon.death_damage})"
        )
