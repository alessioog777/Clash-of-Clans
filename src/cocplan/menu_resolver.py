"""Name mapping and price sanity validation for live builder-menu rows."""

import re
from dataclasses import dataclass

from cocdata import BuildingLevel, GameData, HeroLevel, TrapLevel
from cocplan.menu_config import MenuDecisionConfig
from cocplan.menu_models import MenuRow, MenuSnapshot, ResolvedEntity, SpendResource

_DASH_RE = re.compile(r"[-–—]+")
_SPACE_RE = re.compile(r"\s+")

LevelEntry = BuildingLevel | HeroLevel | TrapLevel


@dataclass(frozen=True, slots=True)
class PriceCheckResult:
    """Outcome of validating a resolved menu row's level and price against ``cocdata``."""

    ok: bool
    from_level: int | None = None
    to_level: int | None = None
    price: int | None = None
    resource: SpendResource | None = None
    normal_cost: int | None = None
    build_time_seconds: int = 0
    skip_code: str | None = None
    reason: str = ""


def normalize_german_name(name: str) -> str:
    """Documented deterministic normalisation for German builder-menu names.

    Steps (strictly non-fuzzy):
    1. Strip leading/trailing whitespace.
    2. Replace ``ß`` with ``ss`` and casefold.
    3. Replace hyphen/dash variants (``-``, ``–``, ``—``) with spaces.
    4. Collapse consecutive whitespace to a single space.
    """
    cleaned = name.strip().replace("ß", "ss").replace("ẞ", "ss").casefold()
    cleaned = _DASH_RE.sub(" ", cleaned)
    return _SPACE_RE.sub(" ", cleaned).strip()


def _catalog_entries(game_data: GameData) -> list[ResolvedEntity]:
    entries: list[ResolvedEntity] = []
    for bid, bdef in game_data.buildings.items():
        if bdef.name_de:
            entries.append(ResolvedEntity(bid, "building", bdef.name_de, "exact"))
    for hid, hdef in game_data.heroes.items():
        if hdef.name_de:
            entries.append(ResolvedEntity(hid, "hero", hdef.name_de, "exact"))
    for tid, tdef in game_data.traps.items():
        if tdef.name_de:
            entries.append(ResolvedEntity(tid, "trap", tdef.name_de, "exact"))
    return entries


def resolve_menu_name(name_de: str, game_data: GameData) -> ResolvedEntity | None:
    """Resolve ``name_de`` to a ``cocdata`` entity (exact first, then normalised).

    Never performs fuzzy guessing: returns ``None`` for unknown names or
    ambiguous normalised collisions.
    """
    if not name_de or not name_de.strip():
        return None
    entries = _catalog_entries(game_data)

    # Pass 1: exact match.
    for entry in entries:
        if entry.name_de == name_de:
            return entry

    # Pass 2: documented normalisation (case, ß/ss, hyphen/space).
    target_norm = normalize_german_name(name_de)
    if not target_norm:
        return None
    matches = [
        ResolvedEntity(e.cocdata_id, e.entity_kind, e.name_de, "normalized")
        for e in entries
        if normalize_german_name(e.name_de) == target_norm
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def _kind_compatible(row: MenuRow, resolved: ResolvedEntity) -> bool:
    if row.kind == "new_building":
        return True
    if row.kind == "town_hall":
        return resolved.entity_kind == "building" and resolved.cocdata_id == "town_hall"
    if row.kind == "wall":
        return resolved.entity_kind == "building" and resolved.cocdata_id == "wall"
    if row.kind == "building":
        return resolved.entity_kind == "building"
    if row.kind == "hero":
        return resolved.entity_kind == "hero"
    if row.kind == "trap":
        return resolved.entity_kind == "trap"
    return False


def _level_build_time(lvl: LevelEntry) -> int:
    if isinstance(lvl, HeroLevel):
        return lvl.upgrade_time_seconds
    return lvl.build_time_seconds


def _accepted_multipliers(snapshot: MenuSnapshot, config: MenuDecisionConfig) -> tuple[float, ...]:
    factors: list[float] = [1.0]
    if snapshot.event_discount is not None:
        mult = round(1.0 - float(snapshot.event_discount), 10)
        if mult not in factors:
            factors.append(mult)
    for disc in config.known_event_discounts:
        mult = round(1.0 - float(disc), 10)
        if mult not in factors:
            factors.append(mult)
    return tuple(factors)


def _price_matches_level(
    price: int | None,
    resource: str,
    lvl: LevelEntry,
    multipliers: tuple[float, ...],
    tolerance: float,
) -> bool:
    if lvl.cost == 0:
        if resource == "free" and price in (None, 0):
            return True
        return resource == lvl.resource and price == 0

    if price is None or price <= 0:
        return False
    allowed_resources = {lvl.resource}
    if isinstance(lvl, BuildingLevel) and lvl.alt_resource is not None:
        allowed_resources.add(lvl.alt_resource)
    if resource not in allowed_resources:
        return False

    for mult in multipliers:
        expected = lvl.cost * mult
        allowed_delta = max(1, int(round(expected * tolerance))) if mult != 1.0 else 0
        if abs(price - expected) <= allowed_delta:
            return True
    return False


def _max_level_for_th(
    resolved: ResolvedEntity,
    snapshot: MenuSnapshot,
    game_data: GameData,
) -> int:
    th_limits = game_data.town_hall_limits.get(snapshot.town_hall_level)
    if resolved.cocdata_id == "town_hall":
        return len(game_data.buildings["town_hall"].levels)
    if th_limits is not None:
        if resolved.entity_kind == "building" and resolved.cocdata_id in th_limits.buildings:
            return th_limits.buildings[resolved.cocdata_id].max_level
        if resolved.entity_kind == "trap" and resolved.cocdata_id in th_limits.traps:
            return th_limits.traps[resolved.cocdata_id].max_level
        if resolved.entity_kind == "hero" and resolved.cocdata_id in th_limits.heroes:
            return th_limits.heroes[resolved.cocdata_id].max_level
    if resolved.entity_kind == "building":
        return len(game_data.buildings[resolved.cocdata_id].levels)
    if resolved.entity_kind == "hero":
        return len(game_data.heroes[resolved.cocdata_id].levels)
    return len(game_data.traps[resolved.cocdata_id].levels)


def _get_entity_levels(resolved: ResolvedEntity, game_data: GameData) -> tuple[LevelEntry, ...]:
    if resolved.entity_kind == "building":
        return game_data.buildings[resolved.cocdata_id].levels
    if resolved.entity_kind == "hero":
        return game_data.heroes[resolved.cocdata_id].levels
    return game_data.traps[resolved.cocdata_id].levels


def check_row_price(
    row: MenuRow,
    resolved: ResolvedEntity,
    snapshot: MenuSnapshot,
    game_data: GameData,
    config: MenuDecisionConfig,
) -> PriceCheckResult:
    """Validate row kind, resource, target level, and price against ``cocdata``."""
    if not _kind_compatible(row, resolved):
        return PriceCheckResult(
            ok=False,
            skip_code="kind_mismatch",
            reason=(
                f"{row.name_de!r} resolved to {resolved.entity_kind}:{resolved.cocdata_id}, "
                f"incompatible with row kind {row.kind!r}."
            ),
        )

    if row.resource == "gems":
        return PriceCheckResult(
            ok=False,
            skip_code="gems_forbidden",
            reason=f"{row.name_de!r} costs gems; gem upgrades are forbidden.",
        )
    if resolved.entity_kind == "building" and game_data.buildings[resolved.cocdata_id].gem_priced:
        return PriceCheckResult(
            ok=False,
            skip_code="gems_forbidden",
            reason=f"{row.name_de!r} ({resolved.cocdata_id}) is gem-priced in cocdata.",
        )
    if row.resource == "unknown":
        return PriceCheckResult(
            ok=False,
            skip_code="unknown_resource",
            reason=f"{row.name_de!r} has unknown resource; refusing to spend.",
        )

    levels = _get_entity_levels(resolved, game_data)
    multipliers = _accepted_multipliers(snapshot, config)
    tolerance = float(config.price_rounding_tolerance)

    # Determine target level when explicit, new build, or Town Hall.
    explicit_level = row.target_level
    if explicit_level is None and row.kind == "new_building":
        explicit_level = 1
    elif explicit_level is None and resolved.cocdata_id == "town_hall":
        explicit_level = snapshot.town_hall_level + 1

    if explicit_level is not None:
        if explicit_level < 1 or explicit_level > len(levels):
            return PriceCheckResult(
                ok=False,
                skip_code="price_mismatch",
                reason=(
                    f"{row.name_de!r} target level {explicit_level} is outside cocdata range "
                    f"1..{len(levels)}."
                ),
            )
        lvl = levels[explicit_level - 1]
        if not _price_matches_level(row.price, row.resource, lvl, multipliers, tolerance):
            return PriceCheckResult(
                ok=False,
                skip_code="price_mismatch",
                reason=(
                    f"{row.name_de!r} L{explicit_level} read price {row.price} ({row.resource}) "
                    f"does not match cocdata cost {lvl.cost:,} ({lvl.resource}) "
                    f"with multipliers {multipliers}."
                ),
            )
        effective_price = 0 if lvl.cost == 0 else int(row.price or 0)
        return PriceCheckResult(
            ok=True,
            from_level=explicit_level - 1,
            to_level=explicit_level,
            price=effective_price,
            resource=row.resource,  # type: ignore[arg-type]
            normal_cost=lvl.cost,
            build_time_seconds=_level_build_time(lvl),
        )

    # No level badge shown (e.g. traps): match read price against TH-allowed levels.
    max_lvl = min(len(levels), _max_level_for_th(resolved, snapshot, game_data))
    matching_levels = [
        lvl
        for lvl in levels[:max_lvl]
        if lvl.town_hall_required <= snapshot.town_hall_level
        and _price_matches_level(row.price, row.resource, lvl, multipliers, tolerance)
    ]
    if not matching_levels:
        return PriceCheckResult(
            ok=False,
            skip_code="price_mismatch",
            reason=(
                f"{row.name_de!r} (no level badge) read price {row.price} ({row.resource}) "
                f"matches no cocdata level allowed at TH{snapshot.town_hall_level}."
            ),
        )
    # Pick the lowest matching level deterministically (costs are strictly monotonic for traps
    # and almost all buildings).
    chosen_lvl = matching_levels[0]
    effective_price = 0 if chosen_lvl.cost == 0 else int(row.price or 0)
    return PriceCheckResult(
        ok=True,
        from_level=chosen_lvl.level - 1,
        to_level=chosen_lvl.level,
        price=effective_price,
        resource=row.resource,  # type: ignore[arg-type]
        normal_cost=chosen_lvl.cost,
        build_time_seconds=_level_build_time(chosen_lvl),
    )
