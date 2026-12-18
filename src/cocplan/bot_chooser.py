"""Bot-compatible builder-menu chooser using duck-typing/Protocols (zero cocbot imports).

Couples to the bot solely through the field names of ``MenuRow`` and ``MenuSnapshot``
(see ``src/cocbot/upgrade_menu_snapshot.py`` on branch ``feature/menu-upgrade``).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Protocol

from cocdata import BuildingLevel, GameData, HeroLevel, TrapLevel, id_for_name, load_game_data
from cocplan.advisor_models import (
    VALID_ADVISOR_MODES,
    AdvisorMode,
    config_for_mode,
    tier_sort_key,
)
from cocplan.menu_config import DEFAULT_MENU_DECISION_CONFIG, MenuDecisionConfig
from cocplan.menu_resolver import resolve_menu_name
from cocplan.pricing import discount_priority_key

__all__ = [
    "BotChooserConfig",
    "BotMenuRowProtocol",
    "BotMenuSnapshotProtocol",
    "ChooserDecision",
    "CocplanChooser",
]

_PAID_RESOURCES: frozenset[str] = frozenset({"gold", "elixir", "dark_elixir"})
_WALL_RESOURCES: tuple[str, str] = ("gold", "elixir")


class BotMenuRowProtocol(Protocol):
    """Duck-typed contract for a single builder-menu row from the bot."""

    kind: str
    count: int | None
    target_level: int | None
    price: int | None
    resource: str
    busy: bool | None
    locked: bool | None


class BotMenuSnapshotProtocol(Protocol):
    """Duck-typed contract for a builder-menu snapshot from the bot."""

    rows: tuple[Any, ...]
    complete: bool
    resources: Mapping[str, int | None]
    storage_caps: Mapping[str, int | None]
    free_builders: int | None
    total_builders: int | None
    town_hall_level: int
    event_discount: float | None


@dataclass(frozen=True, slots=True)
class BotChooserConfig:
    """Configuration for ``CocplanChooser``."""

    menu_walls: bool = False
    reserve: Mapping[str, int] = field(
        default_factory=lambda: {"gold": 0, "elixir": 0, "dark_elixir": 0}
    )
    mode: AdvisorMode = "farm"
    menu_config: MenuDecisionConfig = DEFAULT_MENU_DECISION_CONFIG

    def __post_init__(self) -> None:
        if type(self.menu_walls) is not bool:
            raise ValueError(f"BotChooserConfig.menu_walls must be a bool, got {self.menu_walls!r}")
        if self.mode not in VALID_ADVISOR_MODES:
            raise ValueError(f"BotChooserConfig.mode must be 'farm' or 'war', got {self.mode!r}")
        if not isinstance(self.reserve, Mapping):
            raise ValueError("BotChooserConfig.reserve must be a mapping of resource -> int")
        for res, amount in self.reserve.items():
            if res not in _PAID_RESOURCES:
                raise ValueError(f"BotChooserConfig.reserve has invalid resource {res!r}")
            if type(amount) is not int or amount < 0:
                raise ValueError(
                    f"BotChooserConfig.reserve[{res!r}] must be an int >= 0, got {amount!r}"
                )

    def reserve_for(self, resource: str) -> int:
        return int(self.reserve.get(resource, 0))


@dataclass(frozen=True, slots=True)
class ChooserDecision:
    """``MenuDecision``-compatible result returned to the bot."""

    index: int | None
    item: str | None
    reason: str
    rejected: tuple[tuple[int, str], ...] = ()
    disable: bool = False
    pay: str | None = None


def _row_name(row: Any) -> str:
    """Read ``row.name`` (English snapshot) or fallback ``row.name_de`` (German snapshot)."""
    raw = getattr(row, "name", None)
    if raw is None:
        raw = getattr(row, "name_de", "")
    return raw if isinstance(raw, str) else ""


def _resolve_entity(name: str, gd: GameData) -> tuple[str, str] | None:
    if not name or not name.strip():
        return None
    eid = id_for_name(name)
    if eid is not None:
        if eid in gd.buildings:
            return eid, "building"
        if eid in gd.traps:
            return eid, "trap"
        if eid in gd.heroes:
            return eid, "hero"
        return None
    resolved = resolve_menu_name(name, gd)
    if resolved is None:
        return None
    return resolved.cocdata_id, resolved.entity_kind


def _level_entry(
    eid: str,
    entity_kind: str,
    target_level: int,
    gd: GameData,
) -> BuildingLevel | TrapLevel | HeroLevel | None:
    if entity_kind == "building":
        levels = gd.buildings[eid].levels
    elif entity_kind == "trap":
        levels = gd.traps[eid].levels
    elif entity_kind == "hero":
        levels = gd.heroes[eid].levels
    else:
        return None
    return levels[target_level - 1] if 1 <= target_level <= len(levels) else None


def _expected_discounted_price(normal_cost: int, event_discount: float) -> Fraction:
    return Fraction(normal_cost) * (Fraction(1) - Fraction(str(event_discount)))


def _exact_price_matches(
    price: int | None,
    resource: str,
    level: BuildingLevel | TrapLevel | HeroLevel,
    event_discount: float | None,
    *,
    allow_wall_full_or_discounted: bool = False,
) -> bool:
    """Check strict zero-tolerance price plausibility against ``cocdata``."""
    if level.cost == 0:
        return resource == "free" and price in (None, 0)
    if price is None or type(price) is not int or price <= 0:
        return False

    allowed_res = {level.resource}
    if isinstance(level, BuildingLevel) and level.alt_resource is not None:
        allowed_res.add(level.alt_resource)
    if resource not in allowed_res:
        return False

    if event_discount is None:
        return allow_wall_full_or_discounted and price == level.cost

    expected = _expected_discounted_price(level.cost, event_discount)
    if Fraction(price) == expected:
        return True
    if allow_wall_full_or_discounted and price == level.cost:
        return True
    return False


def _config_reserve(cfg: Any, resource: str) -> int:
    """Read reserve for ``resource`` from either ``BotChooserConfig`` or duck-typed config."""
    res_attr = getattr(cfg, "reserve", None)
    if callable(res_attr):
        return int(res_attr(resource))
    if isinstance(res_attr, Mapping):
        return int(res_attr.get(resource, 0))
    return 0


def _pick_wall_pay_resource(
    price: int,
    snapshot: BotMenuSnapshotProtocol,
    effective_reserves: Mapping[str, int],
) -> str | None:
    """Pick the fuller storage (gold or elixir) that stays at or above its effective reserve."""
    options: list[tuple[float, int, str]] = []
    for res in _WALL_RESOURCES:
        held = snapshot.resources.get(res)
        if held is None:
            continue
        reserve = effective_reserves.get(res, 0)
        if held - price < reserve:
            continue
        cap = snapshot.storage_caps.get(res)
        spendable = held - reserve
        fill = (spendable / cap) if (cap is not None and cap > 0) else float(spendable)
        options.append((fill, spendable, res))
    if not options:
        return None
    # Higher fill ratio first, then higher spendable amount, deterministic tie-break: gold.
    options.sort(key=lambda item: (-item[0], -item[1], 0 if item[2] == "gold" else 1))
    return options[0][2]


class CocplanChooser:
    """Deterministic builder-menu chooser implementing the owner's safety and priority rules."""

    def __init__(
        self,
        config: Any | None = None,
        *,
        game_data: GameData | None = None,
    ) -> None:
        self._cfg: Any = BotChooserConfig() if config is None else config
        self._gd: GameData = load_game_data() if game_data is None else game_data

    def _menu_walls(self) -> bool:
        return bool(getattr(self._cfg, "menu_walls", False))

    def _advisor_cfg(self) -> MenuDecisionConfig:
        mode: AdvisorMode = getattr(self._cfg, "mode", "farm")
        base: MenuDecisionConfig = getattr(self._cfg, "menu_config", DEFAULT_MENU_DECISION_CONFIG)
        return config_for_mode(mode, base)

    def choose(self, snapshot: BotMenuSnapshotProtocol) -> ChooserDecision:
        """Select one upgrade row index from ``snapshot`` or ``None`` with full rejection log."""
        if not snapshot.complete:
            return ChooserDecision(None, None, "incomplete menu", disable=False, pay=None)

        # Town Hall level sanity check: any mismatch disables the menu path for this run.
        th_indices: list[int] = []
        for idx, row in enumerate(snapshot.rows):
            name = _row_name(row)
            resolved = _resolve_entity(name, self._gd)
            is_th = row.kind == "town_hall" or (resolved is not None and resolved[0] == "town_hall")
            if is_th:
                th_indices.append(idx)
                if (
                    row.target_level is not None
                    and row.target_level != snapshot.town_hall_level + 1
                ):
                    return ChooserDecision(
                        None,
                        None,
                        f"town hall mismatch: menu level {row.target_level}, "
                        f"expected {snapshot.town_hall_level + 1}",
                        disable=True,
                        pay=None,
                    )
        if len(th_indices) > 1:
            return ChooserDecision(None, None, "multiple town hall rows in menu", disable=True)

        adv_cfg = self._advisor_cfg()
        discount = snapshot.event_discount
        if discount is not None and not (0.0 <= float(discount) < 1.0):
            return ChooserDecision(None, None, f"invalid event_discount {discount!r}", disable=True)

        # Pre-pass: hero busy/unknown status, new-building reservations, storage bottlenecks.
        hero_blocked_reason: str | None = None
        new_reserved: dict[str, int] = {"gold": 0, "elixir": 0, "dark_elixir": 0}
        bottlenecks: set[str] = set()
        storage_id_by_res = {
            "gold": "gold_storage",
            "elixir": "elixir_storage",
            "dark_elixir": "dark_elixir_storage",
        }
        for row in snapshot.rows:
            resolved = _resolve_entity(_row_name(row), self._gd)
            if row.kind == "hero" or (resolved is not None and resolved[1] == "hero"):
                if row.busy is True:
                    hero_blocked_reason = "hero already upgrading"
                elif row.busy is None and hero_blocked_reason is None:
                    hero_blocked_reason = "hero busy status unknown"
            if row.kind == "new" and resolved is not None:
                eid, ekind = resolved
                lvl = _level_entry(eid, ekind, row.target_level or 1, self._gd)
                if (
                    eid not in adv_cfg.deco_only_ids
                    and row.resource in _PAID_RESOURCES
                    and lvl is not None
                    and lvl.cost > 0
                    and _exact_price_matches(row.price, row.resource, lvl, discount)
                    and row.price is not None
                ):
                    new_reserved[row.resource] += row.price
            if row.resource in _PAID_RESOURCES and row.price is not None:
                cap = snapshot.storage_caps.get(row.resource)
                if cap is not None and row.price > cap:
                    bottlenecks.add(storage_id_by_res[row.resource])

        effective_reserves = {
            res: _config_reserve(self._cfg, res) + new_reserved[res] for res in _PAID_RESOURCES
        }
        has_free_builder = snapshot.free_builders is not None and snapshot.free_builders >= 1
        discount_active = discount is not None and float(discount) > 0.0
        frozen_bn = frozenset(bottlenecks)

        regular_candidates: list[tuple[tuple[Any, ...], int, str, str]] = []
        wall_candidates: list[tuple[tuple[int, int], int, str, str]] = []
        rejected: list[tuple[int, str]] = []

        for idx, row in enumerate(snapshot.rows):
            name = _row_name(row)
            if idx in th_indices:
                rejected.append((idx, "town hall disabled"))
                continue
            if not name.strip():
                rejected.append((idx, "unreadable name"))
                continue
            if row.busy is True:
                rejected.append((idx, "busy"))
                continue
            if row.busy is None:
                rejected.append((idx, "busy status unknown"))
                continue
            if row.locked is True:
                rejected.append((idx, "locked"))
                continue
            if row.resource == "gem":
                rejected.append((idx, "gem forbidden"))
                continue
            if row.resource == "unknown":
                rejected.append((idx, "unknown resource"))
                continue
            if row.kind == "unknown":
                rejected.append((idx, "unknown kind"))
                continue
            if row.kind == "new":
                resolved = _resolve_entity(name, self._gd)
                reserved_note = (
                    resolved is not None
                    and resolved[0] not in adv_cfg.deco_only_ids
                    and row.resource in _PAID_RESOURCES
                    and row.price is not None
                    and row.price > 0
                )
                why = (
                    "new building not supported (price reserved)"
                    if reserved_note
                    else "new building not supported"
                )
                rejected.append((idx, why))
                continue

            resolved = _resolve_entity(name, self._gd)
            if resolved is None:
                rejected.append((idx, "unknown entity"))
                continue
            eid, ekind = resolved

            if row.target_level is None:
                rejected.append((idx, "missing target level"))
                continue
            lvl = _level_entry(eid, ekind, row.target_level, self._gd)
            if lvl is None:
                rejected.append((idx, "price mismatch"))
                continue

            # Walls: sink only, do not require a free builder.
            if row.kind == "wall" or eid == "wall":
                if not self._menu_walls():
                    rejected.append((idx, "walls disabled"))
                    continue
                if not _exact_price_matches(
                    row.price,
                    row.resource,
                    lvl,
                    discount,
                    allow_wall_full_or_discounted=True,
                ):
                    rejected.append((idx, "price mismatch"))
                    continue
                assert row.price is not None
                pay_res = _pick_wall_pay_resource(row.price, snapshot, effective_reserves)
                if pay_res is None:
                    rejected.append((idx, "insufficient resources or below reserve"))
                    continue
                wall_candidates.append(((row.target_level, idx), idx, name, pay_res))
                continue

            # Non-wall upgrades require a free builder.
            if not has_free_builder:
                why = "builders unknown" if snapshot.free_builders is None else "no free builder"
                rejected.append((idx, why))
                continue

            # Heroes: at most 1 hero upgrading at a time.
            if row.kind == "hero" or ekind == "hero":
                if hero_blocked_reason is not None:
                    rejected.append((idx, hero_blocked_reason))
                    continue

            # Strict zero-tolerance price plausibility check.
            if not _exact_price_matches(row.price, row.resource, lvl, discount):
                rejected.append((idx, "price mismatch"))
                continue

            # Resource & reserve check (including reserved price for required new buildings).
            eff_price = 0 if row.resource == "free" else int(row.price or 0)
            if row.resource in _PAID_RESOURCES:
                held = snapshot.resources.get(row.resource)
                if held is None:
                    rejected.append((idx, "resource unknown"))
                    continue
                if held - eff_price < effective_reserves[row.resource]:
                    why = (
                        "below reserve (new building)"
                        if held - eff_price >= _config_reserve(self._cfg, row.resource)
                        else "insufficient resources or below reserve"
                    )
                    rejected.append((idx, why))
                    continue

            t_idx, p_idx, t_name = tier_sort_key(eid, False, frozen_bn, adv_cfg)
            dur = lvl.upgrade_time_seconds if isinstance(lvl, HeroLevel) else lvl.build_time_seconds
            if discount_active:
                sort_key: tuple[Any, ...] = (
                    *discount_priority_key(
                        eid,
                        row.target_level,
                        lvl.cost,
                        eff_price,
                        row.resource,
                        t_idx,
                        p_idx,
                        t_name,
                        dur,
                    ),
                    idx,
                )
            else:
                sort_key = (t_idx, p_idx, row.target_level - 1, eff_price, dur, eid, idx)
            regular_candidates.append((sort_key, idx, name, t_name))

        if regular_candidates:
            regular_candidates.sort(key=lambda c: c[0])
            _, chosen_idx, chosen_name, chosen_tier = regular_candidates[0]
            for _, other_idx, _, _ in regular_candidates[1:]:
                rejected.append((other_idx, "lower priority"))
            for _, w_idx, _, _ in wall_candidates:
                rejected.append((w_idx, "wall sink (regular upgrade available)"))
            rejected.sort()
            tag = "discount priority" if discount_active else "priority"
            return ChooserDecision(
                index=chosen_idx,
                item=chosen_name,
                reason=f"{tag} {chosen_tier}: {chosen_name}",
                rejected=tuple(rejected),
                disable=False,
                pay=None,
            )

        if wall_candidates:
            wall_candidates.sort(key=lambda c: c[0])
            (w_lvl, _), chosen_idx, chosen_name, pay_res = wall_candidates[0]
            for _, other_idx, _, _ in wall_candidates[1:]:
                rejected.append((other_idx, "lower priority"))
            rejected.sort()
            return ChooserDecision(
                index=chosen_idx,
                item=chosen_name,
                reason=f"wall sink: {chosen_name} L{w_lvl} via {pay_res}",
                rejected=tuple(rejected),
                disable=False,
                pay=pay_res,
            )

        rejected.sort()
        no_pick_reason = (
            "no free builder"
            if not has_free_builder and snapshot.free_builders == 0
            else "nothing eligible"
        )
        return ChooserDecision(
            index=None,
            item=None,
            reason=no_pick_reason,
            rejected=tuple(rejected),
            disable=False,
            pay=None,
        )
