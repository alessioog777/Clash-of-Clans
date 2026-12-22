"""Event discount detection and real-price resolution for builder-menu scans and advisor."""

import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from cocdata import GameData, load_game_data
from cocplan.menu_scan import resolve_scan_entity

__all__ = [
    "DE_TO_GOLD_EQUIV",
    "DiscountWarning",
    "PricingAnalysis",
    "RowPriceComparison",
    "analyze_pricing",
    "apply_discount",
    "detect_discount",
    "discount_priority_key",
    "discount_savings_value",
    "resolve_effective_cost",
]

# Normalises Dark Elixir savings onto the Gold/Elixir scale (1 DE ≈ 100 Gold/Elixir).
DE_TO_GOLD_EQUIV = 100

_HIGH_VALUE_DISCOUNT_TIERS: frozenset[str] = frozenset(
    {
        "heroes",
        "core_offense",
        "storage_bottleneck",
        "new_building",
        "offense_buildings",
        "key_defenses",
    }
)


class DiscountWarning(UserWarning):
    """Warning emitted when menu prices show mixed or inconsistent discount factors."""


@dataclass(frozen=True, slots=True)
class RowPriceComparison:
    """Comparison of one builder-menu row's displayed price against ``cocdata``."""

    entity_id: str
    target_level: int
    menu_price: int
    normal_cost: int
    factor: float
    resource: str


@dataclass(frozen=True, slots=True)
class PricingAnalysis:
    """Result of analysing menu row prices against ``cocdata`` normal costs."""

    discount_factor: float | None
    is_mixed: bool
    price_overrides: dict[tuple[str, int], int]
    comparisons: tuple[RowPriceComparison, ...]
    warnings: tuple[str, ...]


def _resolve_pricing_entity(name: str, gd: GameData) -> tuple[str, str] | None:
    resolved = resolve_scan_entity(name, gd)
    if resolved is not None:
        return resolved
    th_def = gd.buildings.get("town_hall")
    if th_def is not None:
        norm = name.strip().lower().replace(" ", "_")
        low = name.strip().casefold()
        for wp in th_def.weapons:
            if norm == wp.id or low in (wp.name.casefold(), wp.name_de.casefold()):
                return wp.id, "weapon"
    return None


def _cocdata_level_cost(
    entity_id: str,
    kind: str,
    target_level: int,
    gd: GameData,
) -> tuple[int, str] | None:
    if target_level < 1:
        return None
    if kind == "building":
        levels = gd.buildings[entity_id].levels
    elif kind == "trap":
        levels = gd.traps[entity_id].levels
    elif kind == "hero":
        levels = gd.heroes[entity_id].levels
    elif kind == "weapon":
        th_def = gd.buildings.get("town_hall")
        wp = next((w for w in th_def.weapons if w.id == entity_id), None) if th_def else None
        if wp is None:
            return None
        levels = wp.levels
    else:
        return None
    if target_level > len(levels):
        return None
    lv = levels[target_level - 1]
    return lv.cost, lv.resource


def _parse_menu_price(raw_price: object) -> int | None:
    if raw_price is None:
        return None
    if isinstance(raw_price, str):
        cleaned = raw_price.strip().upper().replace(" ", "").replace(",", "")
        if not cleaned or cleaned in ("FREE", "-"):
            return 0
        if cleaned.isdigit():
            return int(cleaned)
        raise ValueError(f"row.price must be an int, 'FREE', or None, got {raw_price!r}")
    if type(raw_price) is int:
        if raw_price < 0:
            raise ValueError(f"row.price must be >= 0, got {raw_price!r}")
        return raw_price
    raise ValueError(f"row.price must be an int, 'FREE', or None, got {raw_price!r}")


def analyze_pricing(
    rows: Sequence[Mapping[str, Any]],
    *,
    game_data: GameData | None = None,
    tolerance: float = 0.01,
) -> PricingAnalysis:
    """Compare builder-menu prices against ``cocdata`` and detect any uniform event discount."""
    if isinstance(rows, (str, bytes)) or not isinstance(rows, Sequence):
        raise ValueError("rows must be a sequence of row dicts")
    if type(tolerance) not in (int, float) or not (0.0 <= float(tolerance) <= 0.2):
        raise ValueError(f"tolerance must be in [0.0, 0.2], got {tolerance!r}")

    gd = load_game_data() if game_data is None else game_data
    tol = float(tolerance)
    overrides: dict[tuple[str, int], int] = {}
    comparisons: list[RowPriceComparison] = []
    warn_list: list[str] = []

    for idx, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"rows[{idx}] must be a mapping")
        if row.get("in_progress"):
            continue
        name = row.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        resolved = _resolve_pricing_entity(name, gd)
        if resolved is None:
            continue
        eid, kind = resolved

        target_raw = row.get("target_level")
        if isinstance(target_raw, str) and target_raw.strip().lower() == "new":
            to_level = 1
        elif type(target_raw) is int:
            to_level = target_raw
        else:
            continue

        menu_price = _parse_menu_price(row.get("price"))
        if menu_price is None:
            continue

        overrides[(eid, to_level)] = menu_price
        cost_info = _cocdata_level_cost(eid, kind, to_level, gd)
        if cost_info is None:
            continue
        normal_cost, normal_res = cost_info
        if normal_cost == 0:
            if menu_price > 0:
                warn_list.append(
                    f"{eid} L{to_level}: Listenpreis {menu_price:,} erwartet 0 laut cocdata."
                )
            continue
        if menu_price == 0:
            warn_list.append(
                f"{eid} L{to_level}: Listenpreis 0 (FREE), aber cocdata erwartet {normal_cost:,}."
            )
            continue

        factor = round(menu_price / normal_cost, 6)
        comparisons.append(
            RowPriceComparison(
                entity_id=eid,
                target_level=to_level,
                menu_price=menu_price,
                normal_cost=normal_cost,
                factor=factor,
                resource=str(row.get("resource") or normal_res),
            )
        )

    if not comparisons:
        return PricingAnalysis(
            discount_factor=None,
            is_mixed=False,
            price_overrides=overrides,
            comparisons=(),
            warnings=tuple(warn_list),
        )

    factors = [c.factor for c in comparisons]
    min_f, max_f = min(factors), max(factors)
    if max_f - min_f > tol:
        distinct = sorted({round(f, 3) for f in factors})
        warn_list.append(
            f"Gemischte Preisfaktoren erkannt ({distinct}): kein einheitlicher Event-Rabatt "
            f"(Spanne {min_f:.3f}..{max_f:.3f} > Toleranz {tol:.3f})."
        )
        return PricingAnalysis(
            discount_factor=None,
            is_mixed=True,
            price_overrides=overrides,
            comparisons=tuple(comparisons),
            warnings=tuple(warn_list),
        )

    avg_factor = round(sum(factors) / len(factors), 4)
    if avg_factor > 1.0 + tol:
        warn_list.append(
            f"Listenpreise liegen über cocdata-Normalpreisen (Faktor {avg_factor:.3f})."
        )
        return PricingAnalysis(
            discount_factor=None,
            is_mixed=False,
            price_overrides=overrides,
            comparisons=tuple(comparisons),
            warnings=tuple(warn_list),
        )

    if abs(avg_factor - 1.0) <= tol:
        return PricingAnalysis(
            discount_factor=None,
            is_mixed=False,
            price_overrides=overrides,
            comparisons=tuple(comparisons),
            warnings=tuple(warn_list),
        )

    return PricingAnalysis(
        discount_factor=avg_factor,
        is_mixed=False,
        price_overrides=overrides,
        comparisons=tuple(comparisons),
        warnings=tuple(warn_list),
    )


def detect_discount(
    rows: Sequence[Mapping[str, Any]],
    *,
    game_data: GameData | None = None,
    tolerance: float = 0.01,
    warnings_out: list[str] | None = None,
) -> float | None:
    """Detect a uniform event discount factor (e.g. ``0.5``) from builder-menu rows.

    Returns ``None`` when prices are normal (1.0), no paid rows can be compared, or mixed
    factors are found (emitting ``DiscountWarning`` on mixed/anomalous prices).
    """
    analysis = analyze_pricing(rows, game_data=game_data, tolerance=tolerance)
    for msg in analysis.warnings:
        warnings.warn(msg, DiscountWarning, stacklevel=2)
        if warnings_out is not None:
            warnings_out.append(msg)
    return analysis.discount_factor


def apply_discount(normal_cost: int, discount_factor: float | None) -> int:
    """Apply ``discount_factor`` in ``(0, 1]`` to ``normal_cost`` (rounded to nearest int)."""
    if type(normal_cost) is not int or normal_cost < 0:
        raise ValueError(f"normal_cost must be an int >= 0, got {normal_cost!r}")
    if discount_factor is None:
        return normal_cost
    if type(discount_factor) not in (int, float) or not (0.0 < float(discount_factor) <= 1.0):
        raise ValueError(
            f"discount_factor must be a float in (0.0, 1.0] or None, got {discount_factor!r}"
        )
    return int(round(normal_cost * float(discount_factor)))


def resolve_effective_cost(
    entity_id: str,
    to_level: int,
    normal_cost: int,
    *,
    price_overrides: Mapping[tuple[str, int], int] | None = None,
    discount_factor: float | None = None,
) -> int:
    """Return real scanned menu price if available, otherwise apply ``discount_factor``."""
    if price_overrides is not None and (entity_id, to_level) in price_overrides:
        return price_overrides[(entity_id, to_level)]
    return apply_discount(normal_cost, discount_factor)


def discount_savings_value(normal_cost: int, effective_cost: int, resource: str) -> int:
    """Return absolute savings in Gold/Elixir-equivalent units (``DE * 100``)."""
    raw_saved = max(0, normal_cost - effective_cost)
    if resource == "dark_elixir":
        return raw_saved * DE_TO_GOLD_EQUIV
    return raw_saved


def discount_priority_key(
    entity_id: str,
    to_level: int,
    normal_cost: int,
    effective_cost: int,
    resource: str,
    tier_idx: int,
    pos_in_tier: int,
    tier_name: str,
    build_time_seconds: int,
) -> tuple[int, int, int, int, int, int, str]:
    """Sort key during a discount event: expensive high-value upgrades rank first.

    Absolute savings are highest on heroes, Town-Hall-level buildings, and expensive upgrades;
    free upgrades (0 savings) are deferred behind paid discounted upgrades.
    """
    savings_equiv = discount_savings_value(normal_cost, effective_cost, resource)
    if savings_equiv == 0:
        bucket = 3
    elif tier_name in _HIGH_VALUE_DISCOUNT_TIERS:
        bucket = 0
    elif tier_name == "traps":
        bucket = 2
    else:
        bucket = 1
    return (
        bucket,
        -savings_equiv,
        -to_level,
        tier_idx,
        pos_in_tier,
        build_time_seconds,
        entity_id,
    )
