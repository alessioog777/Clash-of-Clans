"""Data models and German formatter for Town Hall readiness analysis."""

import json
from dataclasses import dataclass
from typing import Any

__all__ = [
    "CATEGORY_ORDER",
    "CategoryProgress",
    "MissingUpgrade",
    "Readiness",
    "RequiredPlacement",
    "format_readiness_de",
]

CATEGORY_ORDER: tuple[str, ...] = (
    "Verteidigung",
    "Fallen",
    "Ressourcen",
    "Armee",
    "Helden",
    "Labor",
    "Mauern",
)


@dataclass(frozen=True, slots=True)
class MissingUpgrade:
    """One entity group (building, trap, hero, wall level, or lab unit) below TH max."""

    entity_id: str
    display_name: str
    category: str
    count: int
    from_level: int
    to_level: int
    remaining_levels: int
    cost_gold: int
    cost_elixir: int
    cost_dark_elixir: int
    wall_cost: int
    time_seconds: int
    needs_placement: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "display_name": self.display_name,
            "category": self.category,
            "count": self.count,
            "from_level": self.from_level,
            "to_level": self.to_level,
            "remaining_levels": self.remaining_levels,
            "cost_gold": self.cost_gold,
            "cost_elixir": self.cost_elixir,
            "cost_dark_elixir": self.cost_dark_elixir,
            "wall_cost": self.wall_cost,
            "time_seconds": self.time_seconds,
            "needs_placement": self.needs_placement,
        }


@dataclass(frozen=True, slots=True)
class RequiredPlacement:
    """A mandatory building not yet placed on the current Town Hall."""

    entity_id: str
    display_name: str
    missing_count: int
    placement_cost: int
    placement_resource: str
    placement_time_seconds: int
    max_level: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "display_name": self.display_name,
            "missing_count": self.missing_count,
            "placement_cost": self.placement_cost,
            "placement_resource": self.placement_resource,
            "placement_time_seconds": self.placement_time_seconds,
            "max_level": self.max_level,
        }


@dataclass(frozen=True, slots=True)
class CategoryProgress:
    """Completion progress for one readiness category."""

    category: str
    completed_levels: int
    total_levels: int
    percent: float | None
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "completed_levels": self.completed_levels,
            "total_levels": self.total_levels,
            "percent": None if self.percent is None else round(self.percent, 1),
            "note": self.note,
        }


@dataclass(frozen=True, slots=True)
class Readiness:
    """Complete Town Hall readiness analysis for an ``AccountProfile``."""

    current_th: int
    next_th: int
    ready: bool
    only_walls_remaining: bool
    verdict: str
    top_blockers: tuple[str, ...]
    required_placements: tuple[RequiredPlacement, ...]
    missing_items: tuple[MissingUpgrade, ...]
    costs: dict[str, int]
    wall_cost: int
    total_builder_time_seconds: int
    builder_wall_clock_seconds: int
    builders_used: int
    total_lab_time_seconds: int
    scheduling_note: str
    loot_per_hour: dict[str, float] | None
    farm_hours: dict[str, float | None] | None
    estimated_days: float
    categories: tuple[CategoryProgress, ...]
    lab_scanned: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "current_th": self.current_th,
            "next_th": self.next_th,
            "ready": self.ready,
            "only_walls_remaining": self.only_walls_remaining,
            "verdict": self.verdict,
            "top_blockers": list(self.top_blockers),
            "required_placements": [p.to_dict() for p in self.required_placements],
            "missing_items": [m.to_dict() for m in self.missing_items],
            "costs": dict(self.costs),
            "wall_cost": self.wall_cost,
            "total_builder_time_seconds": self.total_builder_time_seconds,
            "builder_wall_clock_seconds": self.builder_wall_clock_seconds,
            "builders_used": self.builders_used,
            "total_lab_time_seconds": self.total_lab_time_seconds,
            "scheduling_note": self.scheduling_note,
            "loot_per_hour": None if self.loot_per_hour is None else dict(self.loot_per_hour),
            "farm_hours": None if self.farm_hours is None else dict(self.farm_hours),
            "estimated_days": round(self.estimated_days, 2),
            "categories": [c.to_dict() for c in self.categories],
            "lab_scanned": self.lab_scanned,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)


def _fmt_num(val: int | float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


def _fmt_days_hours(seconds: int) -> str:
    if seconds <= 0:
        return "0h"
    days, rem = divmod(seconds, 86_400)
    hours = rem // 3_600
    if days and hours:
        return f"{days}d {hours}h"
    if days:
        return f"{days}d"
    return f"{hours}h"


def rank_top_blockers(
    missing_items: list[MissingUpgrade],
    de_to_gold_equiv: int,
    limit: int = 3,
) -> tuple[str, ...]:
    """Return German labels for the top ``limit`` largest remaining TH-readiness chunks."""
    grouped: dict[str, list[MissingUpgrade]] = {}
    for item in missing_items:
        grouped.setdefault(item.entity_id, []).append(item)
    scored: list[tuple[float, str, str]] = []
    for eid, grp in grouped.items():
        tot_t = sum(x.time_seconds for x in grp)
        tot_c_eq = sum(
            x.cost_gold + x.cost_elixir + x.cost_dark_elixir * de_to_gold_equiv + x.wall_cost
            for x in grp
        )
        tot_cnt = sum(x.count for x in grp)
        tot_lvls = sum(x.remaining_levels for x in grp)
        weight = (tot_t / 86_400.0) * 2_000_000.0 + tot_c_eq * 0.08
        dname = grp[0].display_name
        dur_txt = _fmt_days_hours(tot_t)
        if eid == "wall":
            w_sum = _fmt_num(sum(x.wall_cost for x in grp))
            label = f"Mauern ({tot_cnt} Stück, {tot_lvls} Stufen, {w_sum} Gold/Elixier)"
        elif tot_cnt > 1:
            label = f"{dname} ({tot_cnt}×, {tot_lvls} Stufen, {dur_txt})"
        else:
            label = f"{dname} (L{grp[0].from_level}→L{grp[0].to_level}, {dur_txt})"
        scored.append((-weight, eid, label))
    scored.sort()
    return tuple(lbl for _, _, lbl in scored[:limit])


def format_readiness_de(r: Readiness) -> str:
    """Render ``Readiness`` as a German human-readable report."""
    lines: list[str] = [f"=== Rathaus-Reife: TH{r.current_th} -> TH{r.next_th} ==="]
    lines.append(r.verdict)

    if r.top_blockers:
        lines.extend(["", "3 grösste Brocken:"])
        for idx, b in enumerate(r.top_blockers, start=1):
            lines.append(f"  {idx}. {b}")

    if r.required_placements:
        lines.extend(["", "--- Pflichtgebäude (muss vorher platziert werden) ---"])
        for p in r.required_placements:
            lines.append(
                f"  - {p.display_name} ({p.missing_count}×): muss vorher platziert werden "
                f"(Bau L1: {_fmt_num(p.placement_cost)} {p.placement_resource}, "
                f"{_fmt_days_hours(p.placement_time_seconds)}; TH{r.current_th}-Max L{p.max_level})"
            )

    lines.extend(["", "--- Fortschritt je Kategorie ---"])
    for c in r.categories:
        if c.percent is None:
            lines.append(f"  {c.category:14s}: n/a ({c.note or 'nicht erfasst'})")
        else:
            lines.append(
                f"  {c.category:14s}: {c.percent:5.1f}% "
                f"({c.completed_levels}/{c.total_levels} Stufen)"
            )

    lines.extend(["", "--- Verbleibende Kosten & Bauzeit ---"])
    lines.append(
        f"  Reguläre Kosten: {_fmt_num(r.costs['gold'])} Gold | "
        f"{_fmt_num(r.costs['elixir'])} Elixier | {_fmt_num(r.costs['dark_elixir'])} DE"
    )
    lines.append(f"  Mauern (getrennt, Gold/Elixier): {_fmt_num(r.wall_cost)}")
    lines.append(
        f"  Bauzeit Summe (Bauarbeiter): {_fmt_days_hours(r.total_builder_time_seconds)} | "
        f"Parallel ({r.builders_used} Bauarbeiter): {_fmt_days_hours(r.builder_wall_clock_seconds)}"
    )
    lines.append(f"  Labor-Zeit (1 Slot separat): {_fmt_days_hours(r.total_lab_time_seconds)}")
    lines.append(f"  Planung: {r.scheduling_note}")

    if r.loot_per_hour is not None and r.farm_hours is not None:
        lph = r.loot_per_hour
        fh = r.farm_hours
        lines.extend(["", "--- Farm-Schätzung (aus Beute/Stunde) ---"])
        lines.append(
            f"  Rate: {_fmt_num(lph['gold'])} Gold/h | "
            f"{_fmt_num(lph['elixir'])} Elixier/h | {_fmt_num(lph['dark_elixir'])} DE/h"
        )

        def _fmt_h(val: float | None) -> str:
            return "∞" if val is None else f"{val:.1f} h"

        lines.append(
            f"  Farm-Stunden: Gold {_fmt_h(fh['gold'])} | Elixier {_fmt_h(fh['elixir'])} | "
            f"DE {_fmt_h(fh['dark_elixir'])} | Mauern {_fmt_h(fh['walls'])}"
        )
    lines.append(f"  Geschätzte Restdauer bis TH{r.next_th}-Reife: ca. {r.estimated_days:.1f} Tage")

    if r.missing_items:
        lines.extend(
            ["", f"--- Offene Upgrades unter TH{r.current_th}-Max ({len(r.missing_items)}) ---"]
        )
        for m in r.missing_items:
            cost_parts: list[str] = []
            if m.cost_gold:
                cost_parts.append(f"{_fmt_num(m.cost_gold)} Gold")
            if m.cost_elixir:
                cost_parts.append(f"{_fmt_num(m.cost_elixir)} Elixier")
            if m.cost_dark_elixir:
                cost_parts.append(f"{_fmt_num(m.cost_dark_elixir)} DE")
            if m.wall_cost:
                cost_parts.append(f"{_fmt_num(m.wall_cost)} Gold/Elixier")
            cost_txt = ", ".join(cost_parts) if cost_parts else "0"
            time_txt = f" | {_fmt_days_hours(m.time_seconds)}" if m.time_seconds else ""
            place_txt = " [muss vorher platziert werden]" if m.needs_placement else ""
            lines.append(
                f"  - [{m.category}] {m.display_name}: {m.count}× L{m.from_level} -> L{m.to_level} "
                f"({cost_txt}{time_txt}){place_txt}"
            )

    return "\n".join(lines)
