"""Data models, JSON schema (``cocplan.queue/2`` + ``/1`` loader), and German renderer."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from cocdata import display_name

__all__ = [
    "QUEUE_SCHEMA_V1",
    "QUEUE_SCHEMA_VERSION",
    "SUPPORTED_QUEUE_SCHEMAS",
    "BuildQueue",
    "QueueItem",
    "QueueKind",
    "format_queue_de",
    "load_queue_json",
]

QUEUE_SCHEMA_V1 = "cocplan.queue/1"
QUEUE_SCHEMA_VERSION = "cocplan.queue/2"
SUPPORTED_QUEUE_SCHEMAS: frozenset[str] = frozenset({QUEUE_SCHEMA_V1, QUEUE_SCHEMA_VERSION})
QueueKind = Literal["building", "trap", "hero", "weapon"]
_VALID_KINDS: frozenset[str] = frozenset({"building", "trap", "hero", "weapon"})


def _fmt_iso_min(dt: datetime | None) -> str | None:
    return None if dt is None else dt.strftime("%Y-%m-%dT%H:%M")


def _parse_iso_dt(raw: object, *, field_name: str, allow_none: bool = False) -> datetime | None:
    if raw is None and allow_none:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{field_name} must be an ISO datetime string, got {raw!r}")
    return datetime.fromisoformat(raw.strip())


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

    @classmethod
    def from_dict(cls, raw: object, *, field_name: str = "item") -> "QueueItem":
        if not isinstance(raw, Mapping):
            raise ValueError(f"{field_name} must be an object")
        kind = raw.get("kind")
        if kind not in _VALID_KINDS:
            raise ValueError(f"{field_name}.kind invalid: {kind!r}")
        start_dt = _parse_iso_dt(raw.get("start"), field_name=f"{field_name}.start")
        end_dt = _parse_iso_dt(raw.get("end"), field_name=f"{field_name}.end")
        assert start_dt is not None and end_dt is not None
        return cls(
            order=int(raw["order"]),
            builder=int(raw["builder"]),
            name=str(raw["name"]),
            kind=kind,
            index=int(raw["index"]),
            from_level=int(raw["from_level"]),
            to_level=int(raw["to_level"]),
            resource=str(raw["resource"]),
            price=int(raw["price"]),
            duration_s=int(raw["duration_s"]),
            start=start_dt,
            end=end_dt,
            wait_s=int(raw["wait_s"]),
            reason=str(raw["reason"]),
        )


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
    warnings: tuple[str, ...] = ()
    busy_until: dict[str, datetime | None] = field(default_factory=dict)
    stalled: bool = False
    stalled_reason: str | None = None
    unscheduled_count: int = 0

    def _normalized_busy_until(self) -> dict[str, str | None]:
        return {
            str(b): _fmt_iso_min(self.busy_until.get(str(b))) for b in range(1, self.builders + 1)
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialize strictly to schema ``cocplan.queue/2``."""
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
            "busy_until": self._normalized_busy_until(),
            "warnings": list(self.warnings),
            "items": [item.to_dict() for item in self.items],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    @classmethod
    def from_dict(cls, raw: object) -> "BuildQueue":
        """Load a ``BuildQueue`` from ``cocplan.queue/1`` or ``cocplan.queue/2`` dicts."""
        if not isinstance(raw, Mapping):
            raise ValueError("queue payload must be a JSON object")
        schema = raw.get("schema")
        if schema not in SUPPORTED_QUEUE_SCHEMAS:
            raise ValueError(
                f"schema must be one of {sorted(SUPPORTED_QUEUE_SCHEMAS)}, got {schema!r}"
            )
        builders = raw.get("builders")
        if type(builders) is not int or builders < 1:
            raise ValueError(f"builders must be an int >= 1, got {builders!r}")
        start_dt = _parse_iso_dt(raw.get("start"), field_name="start")
        ready_dt = _parse_iso_dt(raw.get("ready_at"), field_name="ready_at", allow_none=True)
        assert start_dt is not None

        wb_raw = raw.get("wall_budget")
        if not isinstance(wb_raw, Mapping):
            raise ValueError("wall_budget must be an object with 'gold' and 'elixir'")
        wall_budget = {"gold": int(wb_raw.get("gold", 0)), "elixir": int(wb_raw.get("elixir", 0))}

        items_raw = raw.get("items")
        if not isinstance(items_raw, list):
            raise ValueError("items must be a list")
        items = tuple(
            QueueItem.from_dict(it, field_name=f"items[{i}]") for i, it in enumerate(items_raw)
        )

        if schema == QUEUE_SCHEMA_V1:
            warnings: tuple[str, ...] = ()
            busy_map: dict[str, datetime | None] = {str(b): None for b in range(1, builders + 1)}
        else:
            warn_raw = raw.get("warnings", [])
            if not isinstance(warn_raw, list) or not all(isinstance(w, str) for w in warn_raw):
                raise ValueError("warnings must be a list of strings")
            warnings = tuple(warn_raw)
            busy_raw = raw.get("busy_until")
            if not isinstance(busy_raw, Mapping):
                raise ValueError("busy_until must be a mapping of builder -> ISO datetime or null")
            busy_map = {
                str(b): _parse_iso_dt(
                    busy_raw.get(str(b)), field_name=f"busy_until[{b!r}]", allow_none=True
                )
                for b in range(1, builders + 1)
            }

        return cls(
            town_hall=int(raw["town_hall"]),
            target_town_hall=int(raw["target_town_hall"]),
            builders=builders,
            start=start_dt,
            ready_at=ready_dt,
            wall_budget=wall_budget,
            items=items,
            warnings=warnings,
            busy_until=busy_map,
            stalled=ready_dt is None,
        )

    @classmethod
    def from_json(cls, text: str) -> "BuildQueue":
        return cls.from_dict(json.loads(text))


def load_queue_json(data: str | Mapping[str, Any]) -> BuildQueue:
    """Parse a ``cocplan.queue/1`` or ``cocplan.queue/2`` JSON string or mapping."""
    if isinstance(data, str):
        return BuildQueue.from_json(data)
    return BuildQueue.from_dict(data)


def format_queue_de(queue: BuildQueue) -> str:
    """Render ``BuildQueue`` as a day-by-day German table plus totals and ready date."""
    lines: list[str] = [
        f"=== Bauplan bis Rathaus {queue.target_town_hall} "
        f"(TH{queue.town_hall} -> TH{queue.target_town_hall}, {queue.builders} Bauarbeiter) ===",
        f"Start: {queue.start.strftime('%Y-%m-%d %H:%M')}",
    ]

    active_busy = [
        f"B{b} bis {dt.strftime('%Y-%m-%d %H:%M')}"
        for b in range(1, queue.builders + 1)
        if (dt := queue.busy_until.get(str(b))) is not None
    ]
    if active_busy:
        lines.append(f"Belegt am Start: {', '.join(active_busy)}")

    if queue.warnings:
        lines.append("Hinweise:")
        lines.extend(f"  - {w}" for w in queue.warnings)

    if not queue.items and not queue.stalled:
        lines.append("")
        if queue.ready_at is not None and queue.ready_at > queue.start:
            lines.append(
                f"Rathaus {queue.target_town_hall}: bereit ab "
                f"{queue.ready_at.strftime('%Y-%m-%d %H:%M')} (nur laufende Aufträge)."
            )
        else:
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
