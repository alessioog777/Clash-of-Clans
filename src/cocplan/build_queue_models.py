"""Data models, exact JSON schema (``cocplan.queue/1``), and German day-table renderer."""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from cocdata import display_name

__all__ = [
    "QUEUE_SCHEMA_VERSION",
    "BuildQueue",
    "QueueItem",
    "QueueKind",
    "format_queue_de",
]

QUEUE_SCHEMA_VERSION = "cocplan.queue/1"
QueueKind = Literal["building", "trap", "hero"]


def _fmt_iso_min(dt: datetime | None) -> str | None:
    return None if dt is None else dt.strftime("%Y-%m-%dT%H:%M")


def _fmt_num(val: int | float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


def _fmt_wait(seconds: int) -> str:
    if seconds <= 0:
        return "-"
    hours, rem = divmod(seconds, 3_600)
    mins = rem // 60
    if hours:
        return f"{hours}h {mins:02d}m"
    return f"{mins}m"


def _safe_display(entity_id: str) -> str:
    try:
        return display_name(entity_id)
    except ValueError:
        return entity_id


@dataclass(frozen=True, slots=True)
class QueueItem:
    """One scheduled upgrade in a Town Hall build queue."""

    order: int
    builder: int
    name: str
    kind: QueueKind
    index: int
    from_level: int
    to_level: int
    resource: str
    price: int
    duration_s: int
    start: datetime
    end: datetime
    wait_s: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "order": self.order,
            "builder": self.builder,
            "name": self.name,
            "kind": self.kind,
            "index": self.index,
            "from_level": self.from_level,
            "to_level": self.to_level,
            "resource": self.resource,
            "price": self.price,
            "duration_s": self.duration_s,
            "start": _fmt_iso_min(self.start),
            "end": _fmt_iso_min(self.end),
            "wait_s": self.wait_s,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class BuildQueue:
    """Complete deterministic upgrade schedule up to ``target_town_hall`` readiness."""

    town_hall: int
    target_town_hall: int
    builders: int
    start: datetime
    ready_at: datetime | None
    wall_budget: dict[str, int]
    items: tuple[QueueItem, ...]
    stalled: bool = False
    stalled_reason: str | None = None
    unscheduled_count: int = 0
    total_costs: dict[str, int] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize strictly to schema ``cocplan.queue/1``."""
        return {
            "schema": QUEUE_SCHEMA_VERSION,
            "town_hall": self.town_hall,
            "target_town_hall": self.target_town_hall,
            "builders": self.builders,
            "start": _fmt_iso_min(self.start),
            "ready_at": _fmt_iso_min(self.ready_at),
            "wall_budget": {
                "gold": int(self.wall_budget.get("gold", 0)),
                "elixir": int(self.wall_budget.get("elixir", 0)),
            },
            "items": [item.to_dict() for item in self.items],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)


def format_queue_de(queue: BuildQueue) -> str:
    """Render ``BuildQueue`` as a day-by-day German table plus totals and ready date."""
    lines: list[str] = [
        f"=== Bauplan bis Rathaus {queue.target_town_hall} "
        f"(TH{queue.town_hall} -> TH{queue.target_town_hall}, {queue.builders} Bauarbeiter) ===",
        f"Start: {queue.start.strftime('%Y-%m-%d %H:%M')}",
    ]

    if not queue.items and not queue.stalled:
        lines.append("")
        lines.append(f"Rathaus {queue.target_town_hall}: bereit (keine offenen Upgrades).")
        lines.append(
            f"für Mauern frei: {_fmt_num(queue.wall_budget.get('gold', 0))} Gold / "
            f"{_fmt_num(queue.wall_budget.get('elixir', 0))} Elixier"
        )
        return "\n".join(lines)

    if queue.items:
        by_day: dict[str, list[QueueItem]] = {}
        for item in queue.items:
            day_key = item.start.strftime("%Y-%m-%d")
            by_day.setdefault(day_key, []).append(item)

        headers = ("Datum", "B", "Upgrade", "Preis", "Wartezeit", "Ende")
        for day, day_items in by_day.items():
            lines.extend(["", f"--- {day} ---"])
            rows: list[tuple[str, str, str, str, str, str]] = []
            for it in day_items:
                res_short = {"gold": "Gold", "elixir": "Elixier", "dark_elixir": "DE"}.get(
                    it.resource, it.resource
                )
                upg_lbl = f"{_safe_display(it.name)} #{it.index} L{it.from_level}->{it.to_level}"
                rows.append(
                    (
                        it.start.strftime("%Y-%m-%d %H:%M"),
                        f"B{it.builder}",
                        upg_lbl,
                        f"{_fmt_num(it.price)} {res_short}",
                        _fmt_wait(it.wait_s),
                        it.end.strftime("%Y-%m-%d %H:%M"),
                    )
                )
            widths = [max(len(headers[i]), *(len(r[i]) for r in rows)) for i in range(6)]
            sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"

            def _row_line(cols: tuple[str, ...], col_widths: list[int] = widths) -> str:
                return "| " + " | ".join(cols[i].ljust(col_widths[i]) for i in range(6)) + " |"

            lines.extend([sep, _row_line(headers), sep, *(_row_line(r) for r in rows), sep])

    costs = {"gold": 0, "elixir": 0, "dark_elixir": 0}
    total_wait = 0
    for it in queue.items:
        if it.resource in costs:
            costs[it.resource] += it.price
        total_wait += it.wait_s

    lines.extend(["", "--- Zusammenfassung ---"])
    lines.append(
        f"  Geplante Upgrades: {len(queue.items)} | "
        f"Kosten: {_fmt_num(costs['gold'])} Gold | {_fmt_num(costs['elixir'])} Elixier | "
        f"{_fmt_num(costs['dark_elixir'])} DE"
    )
    lines.append(f"  Gesamte Bauarbeiter-Wartezeit: {_fmt_wait(total_wait)}")
    lines.append(
        f"  für Mauern frei: {_fmt_num(queue.wall_budget.get('gold', 0))} Gold / "
        f"{_fmt_num(queue.wall_budget.get('elixir', 0))} Elixier"
    )

    if queue.stalled:
        lines.append(
            f"  ABGEBROCHEN ({queue.unscheduled_count} offene Upgrades nicht finanzierbar): "
            f"{queue.stalled_reason or 'Bestand und Beute/h reichen nicht aus.'}"
        )
    elif queue.ready_at is not None:
        lines.append(
            f"  Rathaus {queue.target_town_hall} bereit am "
            f"{queue.ready_at.strftime('%Y-%m-%d %H:%M')}"
        )
    return "\n".join(lines)
