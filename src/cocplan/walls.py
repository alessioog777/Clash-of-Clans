"""Wall upgrade cost, Wall Ring allocation, and farming-time calculator (``cocplan.walls/1``)."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from cocdata import GameData, load_game_data
from cocplan.menu_scan import resolve_scan_entity
from cocplan.pricing import apply_discount

__all__ = [
    "WALLS_SCHEMA_VERSION",
    "WallPlan",
    "WallStep",
    "format_walls_de",
    "parse_walls_spec",
    "plan_walls",
    "walls_from_menu_rows",
]

WALLS_SCHEMA_VERSION = "cocplan.walls/1"


def _fmt_num(val: int | float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


def parse_walls_spec(spec: str) -> dict[int, int]:
    """Parse ``'9=2,10=268,13=22'`` into ``{level: count}`` (zero counts omitted)."""
    if not isinstance(spec, str) or not spec.strip():
        raise ValueError(f"walls spec must be a non-empty string, got {spec!r}")
    out: dict[int, int] = {}
    for raw_part in spec.split(","):
        part = raw_part.strip()
        if not part:
            continue
        if "=" not in part:
            raise ValueError(f"walls spec expects 'level=count', got {part!r}")
        lvl_s, cnt_s = part.split("=", 1)
        try:
            lvl = int(lvl_s.strip())
            cnt = int(cnt_s.strip())
        except ValueError as exc:
            raise ValueError(f"walls spec has non-integer pair {part!r}") from exc
        if lvl < 0:
            raise ValueError(f"walls level must be >= 0, got {lvl!r}")
        if cnt < 0:
            raise ValueError(f"walls count for level {lvl} must be >= 0, got {cnt!r}")
        if cnt > 0:
            out[lvl] = out.get(lvl, 0) + cnt
    return dict(sorted(out.items()))


def walls_from_menu_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    town_hall: int,
    game_data: GameData | None = None,
) -> dict[int, int]:
    """Extract wall counts by current level from builder-menu scan rows (unlisted = TH max)."""
    gd = load_game_data() if game_data is None else game_data
    if type(town_hall) is not int or town_hall not in gd.town_hall_limits:
        raise ValueError(f"town_hall={town_hall!r} is not in cocdata")
    wall_lim = gd.town_hall_limits[town_hall].buildings.get("wall")
    if wall_lim is None or wall_lim.max_count == 0:
        return {}

    walls: dict[int, int] = {}
    for idx, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"rows[{idx}] must be a mapping")
        name = row.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        resolved = resolve_scan_entity(name, gd)
        if resolved is None or resolved[0] != "wall":
            continue
        cnt = row.get("count", 1)
        if type(cnt) is not int or cnt < 1:
            raise ValueError(f"rows[{idx}].count must be int >= 1, got {cnt!r}")
        target = row.get("target_level")
        if isinstance(target, str) and target.strip().lower() == "new":
            cur_lvl = 0
        elif type(target) is int and target >= 2:
            cur_lvl = target - 1
        else:
            raise ValueError(f"rows[{idx}].target_level invalid for wall: {target!r}")
        walls[cur_lvl] = walls.get(cur_lvl, 0) + cnt

    listed_total = sum(walls.values())
    if listed_total < wall_lim.max_count:
        missing = wall_lim.max_count - listed_total
        walls[wall_lim.max_level] = walls.get(wall_lim.max_level, 0) + missing
    return dict(sorted(walls.items()))


@dataclass(frozen=True, slots=True)
class WallStep:
    """Cost and Wall Ring breakdown for one single-level wall transition ``L -> L+1``."""

    from_level: int
    to_level: int
    count: int
    unit_cost: int
    normal_unit_cost: int
    total_cost: int
    rings_applied: int
    net_cost: int
    accepts_elixir: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "from_level": self.from_level,
            "to_level": self.to_level,
            "count": self.count,
            "unit_cost": self.unit_cost,
            "normal_unit_cost": self.normal_unit_cost,
            "total_cost": self.total_cost,
            "rings_applied": self.rings_applied,
            "net_cost": self.net_cost,
            "accepts_elixir": self.accepts_elixir,
        }


@dataclass(frozen=True, slots=True)
class WallPlan:
    """Complete wall upgrade cost, Wall Ring, and farming-time plan (``cocplan.walls/1``)."""

    town_hall: int
    max_wall_level: int
    max_wall_count: int
    total_walls: int
    walls_by_level: dict[int, int]
    discount: float | None
    rings: int
    rings_used: int
    ring_savings: int
    gross_cost: int
    net_cost: int
    gold_only_cost: int
    gold_or_elixir_cost: int
    share: float
    loot_per_hour: dict[str, float] | None
    wall_loot_per_hour: float | None
    farm_hours: float | None
    steps: tuple[WallStep, ...]
    order_recommendation: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": WALLS_SCHEMA_VERSION,
            "town_hall": self.town_hall,
            "max_wall_level": self.max_wall_level,
            "max_wall_count": self.max_wall_count,
            "total_walls": self.total_walls,
            "walls_by_level": {str(k): v for k, v in sorted(self.walls_by_level.items())},
            "discount": self.discount,
            "rings": self.rings,
            "rings_used": self.rings_used,
            "ring_savings": self.ring_savings,
            "gross_cost": self.gross_cost,
            "net_cost": self.net_cost,
            "gold_only_cost": self.gold_only_cost,
            "gold_or_elixir_cost": self.gold_or_elixir_cost,
            "share": self.share,
            "loot_per_hour": None
            if self.loot_per_hour is None
            else {k: round(v, 1) for k, v in self.loot_per_hour.items()},
            "wall_loot_per_hour": None
            if self.wall_loot_per_hour is None
            else round(self.wall_loot_per_hour, 1),
            "farm_hours": self.farm_hours,
            "steps": [s.to_dict() for s in self.steps],
            "order_recommendation": list(self.order_recommendation),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)


def plan_walls(
    walls_by_level: Mapping[int, int],
    *,
    town_hall: int = 12,
    discount_factor: float | None = None,
    rings: int = 0,
    loot_per_hour: Mapping[str, int | float] | None = None,
    share: float = 0.5,
    game_data: GameData | None = None,
) -> WallPlan:
    """Compute wall upgrade costs, Wall Ring allocation, and farming hours to TH max."""
    gd = load_game_data() if game_data is None else game_data
    if type(town_hall) is not int or town_hall not in gd.town_hall_limits:
        raise ValueError(f"town_hall={town_hall!r} is not in cocdata")
    if discount_factor is not None and (
        type(discount_factor) not in (int, float) or not (0.0 < float(discount_factor) <= 1.0)
    ):
        raise ValueError(f"discount_factor must be in (0.0, 1.0] or None, got {discount_factor!r}")
    if type(rings) is not int or rings < 0:
        raise ValueError(f"rings must be an int >= 0, got {rings!r}")
    if type(share) not in (int, float) or not (0.0 < float(share) <= 1.0):
        raise ValueError(f"share must be in (0.0, 1.0], got {share!r}")

    wall_lim = gd.town_hall_limits[town_hall].buildings.get("wall")
    max_lvl = 0 if wall_lim is None else wall_lim.max_level
    max_cnt = 0 if wall_lim is None else wall_lim.max_count

    clean_walls: dict[int, int] = {}
    for lvl, cnt in sorted(walls_by_level.items()):
        if type(lvl) is not int or lvl < 0 or lvl > max_lvl:
            raise ValueError(f"walls level must be in 0..{max_lvl} for TH{town_hall}, got {lvl!r}")
        if type(cnt) is not int or cnt < 0:
            raise ValueError(f"walls count for level {lvl} must be int >= 0, got {cnt!r}")
        if cnt > 0:
            clean_walls[lvl] = cnt
    total_walls = sum(clean_walls.values())
    if total_walls > max_cnt:
        raise ValueError(f"total wall count {total_walls} exceeds TH{town_hall} limit of {max_cnt}")

    wall_def = gd.buildings["wall"]
    raw_steps: list[tuple[int, int, int, int, int, bool]] = []
    for from_lvl in range(0, max_lvl):
        to_lvl = from_lvl + 1
        cnt = sum(c for w_lvl, c in clean_walls.items() if w_lvl <= from_lvl)
        if cnt <= 0:
            continue
        lv_def = wall_def.get_level(to_lvl)
        normal_unit = lv_def.cost
        eff_unit = apply_discount(normal_unit, discount_factor)
        accepts_elixir = lv_def.alt_resource == "elixir"
        raw_steps.append((from_lvl, to_lvl, cnt, eff_unit, normal_unit, accepts_elixir))

    # Allocate Wall Rings to the most expensive transitions first (highest unit cost, then level).
    ring_alloc: dict[int, int] = {to_lvl: 0 for _, to_lvl, *_ in raw_steps}
    rem_rings = rings
    for _, to_lvl, cnt, eff_unit, _, _ in sorted(raw_steps, key=lambda s: (-s[3], -s[1])):
        if rem_rings <= 0 or eff_unit <= 0:
            break
        used = min(rem_rings, cnt)
        ring_alloc[to_lvl] = used
        rem_rings -= used

    steps: list[WallStep] = []
    for from_lvl, to_lvl, cnt, eff_unit, normal_unit, accepts_elixir in raw_steps:
        r_used = ring_alloc[to_lvl]
        gross = cnt * eff_unit
        net = (cnt - r_used) * eff_unit
        steps.append(
            WallStep(
                from_level=from_lvl,
                to_level=to_lvl,
                count=cnt,
                unit_cost=eff_unit,
                normal_unit_cost=normal_unit,
                total_cost=gross,
                rings_applied=r_used,
                net_cost=net,
                accepts_elixir=accepts_elixir,
            )
        )

    gross_total = sum(s.total_cost for s in steps)
    net_total = sum(s.net_cost for s in steps)
    rings_used = sum(s.rings_applied for s in steps)
    ring_savings = gross_total - net_total
    gold_only_cost = sum(s.net_cost for s in steps if not s.accepts_elixir)
    gold_or_elixir_cost = sum(s.net_cost for s in steps if s.accepts_elixir)

    norm_lph: dict[str, float] | None = None
    wall_rate: float | None = None
    farm_hours: float | None = None
    if loot_per_hour is not None:
        g_rate = max(0.0, float(loot_per_hour.get("gold", 0.0)))
        e_rate = max(0.0, float(loot_per_hour.get("elixir", 0.0)))
        d_rate = max(0.0, float(loot_per_hour.get("dark_elixir", loot_per_hour.get("dark", 0.0))))
        norm_lph = {"gold": g_rate, "elixir": e_rate, "dark_elixir": d_rate}
        share_f = float(share)
        gold_wall_rate = g_rate * share_f
        flex_wall_rate = (g_rate + e_rate) * share_f
        wall_rate = flex_wall_rate
        if net_total == 0:
            farm_hours = 0.0
        elif (gold_only_cost > 0 and gold_wall_rate <= 0.0) or (
            gold_or_elixir_cost > 0 and flex_wall_rate <= 0.0
        ):
            farm_hours = None
        else:
            hrs = 0.0
            if gold_only_cost > 0:
                hrs += gold_only_cost / gold_wall_rate
            if gold_or_elixir_cost > 0:
                hrs += gold_or_elixir_cost / flex_wall_rate
            farm_hours = round(hrs, 2)

    rec: list[str] = []
    if steps:
        paid_steps = [s for s in steps if s.count > s.rings_applied]
        if paid_steps:
            order_txt = " -> ".join(
                f"L{s.from_level}->L{s.to_level} "
                f"({s.count - s.rings_applied}× à {_fmt_num(s.unit_cost)})"
                for s in paid_steps
            )
            rec.append(f"Beute-Reihenfolge (niedrigste/günstigste Stufe zuerst): {order_txt}")
        ring_steps = [s for s in reversed(steps) if s.rings_applied > 0]
        if ring_steps:
            ring_txt = ", ".join(
                f"{s.rings_applied}× auf L{s.from_level}->L{s.to_level} "
                f"(spart {_fmt_num(s.rings_applied * s.unit_cost)})"
                for s in ring_steps
            )
            rec.append(f"Wall Rings auf teuerste Stufe: {ring_txt}")
        else:
            top = max(steps, key=lambda s: (s.unit_cost, s.to_level))
            rec.append(
                f"Wall Rings für teuerste Stufe L{top.from_level}->L{top.to_level} "
                f"({_fmt_num(top.unit_cost)}/Stück) aufsparen."
            )
    else:
        rec.append(f"Alle erfassten Mauern sind bereits auf TH{town_hall}-Maximum (L{max_lvl}).")

    return WallPlan(
        town_hall=town_hall,
        max_wall_level=max_lvl,
        max_wall_count=max_cnt,
        total_walls=total_walls,
        walls_by_level=clean_walls,
        discount=None if discount_factor is None else float(discount_factor),
        rings=rings,
        rings_used=rings_used,
        ring_savings=ring_savings,
        gross_cost=gross_total,
        net_cost=net_total,
        gold_only_cost=gold_only_cost,
        gold_or_elixir_cost=gold_or_elixir_cost,
        share=float(share),
        loot_per_hour=norm_lph,
        wall_loot_per_hour=wall_rate,
        farm_hours=farm_hours,
        steps=tuple(steps),
        order_recommendation=tuple(rec),
    )


def format_walls_de(plan: WallPlan) -> str:
    """Render ``WallPlan`` as a readable German summary."""
    disc_txt = f", Rabatt-Faktor {plan.discount:g}" if plan.discount is not None else ""
    lines: list[str] = [
        f"=== Mauerplan Rathaus {plan.town_hall} "
        f"(Max L{plan.max_wall_level}, {plan.total_walls}/{plan.max_wall_count}{disc_txt}) ===",
        "Bestand: "
        + (
            ", ".join(f"{cnt}× L{lvl}" for lvl, cnt in sorted(plan.walls_by_level.items()))
            if plan.walls_by_level
            else "keine Mauern angegeben"
        ),
    ]

    if plan.steps:
        lines.extend(["", "--- Kosten je Stufe (Gold ODER Elixier ab L5 / L9+) ---"])
        for s in plan.steps:
            pay = "Gold/Elixier" if s.accepts_elixir else "nur Gold"
            ring_note = f", -{s.rings_applied} Ringe" if s.rings_applied else ""
            lines.append(
                f"  L{s.from_level:2d} -> L{s.to_level:2d}: {s.count:3d}× à "
                f"{_fmt_num(s.unit_cost)} ({pay}) = {_fmt_num(s.net_cost)}{ring_note}"
            )

    lines.extend(["", "--- Zusammenfassung ---"])
    lines.append(
        f"  Gesamtkosten (brutto): {_fmt_num(plan.gross_cost)} Gold/Elixier"
        if plan.gold_only_cost == 0
        else f"  Gesamtkosten (brutto): {_fmt_num(plan.gross_cost)} "
        f"(davon nur Gold: {_fmt_num(plan.gold_only_cost)})"
    )
    if plan.rings > 0:
        lines.append(
            f"  Wall Rings: {plan.rings_used}/{plan.rings} genutzt "
            f"(Ersparnis: {_fmt_num(plan.ring_savings)}) -> Restkosten: {_fmt_num(plan.net_cost)}"
        )
    else:
        lines.append(f"  Restkosten: {_fmt_num(plan.net_cost)} Gold oder Elixier")

    if plan.loot_per_hour is not None:
        share_pct = int(round(plan.share * 100))
        rate_txt = _fmt_num(plan.wall_loot_per_hour or 0.0)
        if plan.farm_hours is None:
            lines.append(
                f"  Farm-Zeit ({share_pct} % Anteil = {rate_txt}/h): nicht berechenbar (Rate 0)"
            )
        else:
            lines.append(
                f"  Farm-Zeit ({share_pct} % Anteil = {rate_txt} Gold+Elixier/h): "
                f"{plan.farm_hours:.1f} h ({plan.farm_hours / 24.0:.1f} Tage)"
            )

    lines.extend(["", "--- Empfehlung ---"])
    lines.extend(f"  - {r}" for r in plan.order_recommendation)
    return "\n".join(lines)
