"""Data models and German formatter for ``cocplan.plan_check`` (``cocplan.plancheck/1``)."""

import json
from dataclasses import dataclass
from typing import Any, Literal

__all__ = [
    "PLANCHECK_SCHEMA_VERSION",
    "IssueSeverity",
    "ParsedAttackPlan",
    "PlanCheckIssue",
    "PlanCheckReport",
    "PlanCheckResult",
    "PlanStep",
    "format_plan_check_de",
]

PLANCHECK_SCHEMA_VERSION = "cocplan.plancheck/1"
IssueSeverity = Literal["error", "warning", "info"]


@dataclass(frozen=True, slots=True)
class PlanStep:
    """One parsed step from ``config/attack_plan.toml``."""

    index: int
    unit: str | None
    action: str
    points: tuple[int, ...] = ()
    each: int = 1
    at_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "unit": self.unit,
            "action": self.action,
            "points": list(self.points),
            "each": self.each,
            "at_s": self.at_s,
        }


@dataclass(frozen=True, slots=True)
class ParsedAttackPlan:
    """One named attack plan parsed from ``config/attack_plan.toml``."""

    name: str
    when: tuple[str, ...]
    unless: tuple[str, ...]
    steps: tuple[PlanStep, ...]

    def hero_steps(self, hero_id: str) -> tuple[PlanStep, ...]:
        return tuple(s for s in self.steps if s.unit == hero_id)


@dataclass(frozen=True, slots=True)
class PlanCheckIssue:
    """One error, warning, or info finding on an attack plan."""

    severity: IssueSeverity
    code: str
    unit: str | None
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "unit": self.unit,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class PlanCheckResult:
    """Validation result for one named plan against a Town Hall meta army."""

    plan_name: str
    archetype: str | None
    town_hall: int
    issues: tuple[PlanCheckIssue, ...]

    @property
    def ok(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "warning")

    @property
    def info_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "info")

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_name": self.plan_name,
            "archetype": self.archetype,
            "town_hall": self.town_hall,
            "ok": self.ok,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "info_count": self.info_count,
            "issues": [i.to_dict() for i in self.issues],
        }


@dataclass(frozen=True, slots=True)
class PlanCheckReport:
    """Top-level report for ``python -m cocplan plan-check`` (``cocplan.plancheck/1``)."""

    plan_file: str
    town_hall: int
    plans: tuple[PlanCheckResult, ...]
    warnings: tuple[str, ...] = ()

    @property
    def error_count(self) -> int:
        return sum(p.error_count for p in self.plans)

    @property
    def warning_count(self) -> int:
        return sum(p.warning_count for p in self.plans) + len(self.warnings)

    @property
    def info_count(self) -> int:
        return sum(p.info_count for p in self.plans)

    @property
    def ok(self) -> bool:
        return self.error_count == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": PLANCHECK_SCHEMA_VERSION,
            "plan_file": self.plan_file,
            "town_hall": self.town_hall,
            "ok": self.ok,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "info_count": self.info_count,
            "warnings": list(self.warnings),
            "plans": [p.to_dict() for p in self.plans],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)


def format_plan_check_de(report: PlanCheckReport) -> str:
    """Render ``PlanCheckReport`` as a German human-readable summary."""
    status = "OK" if report.ok else "FEHLER"
    lines: list[str] = [
        f"=== Angriffsplan-Prüfung (TH{report.town_hall}, {report.plan_file}) ===",
        f"Ergebnis: {status} | {report.error_count} Fehler | "
        f"{report.warning_count} Warnungen | {report.info_count} Hinweise",
    ]
    for w in report.warnings:
        lines.append(f"  [WARNUNG] {w}")

    for pres in report.plans:
        tag = "OK" if pres.ok else "FEHLER"
        lines.extend(["", f"--- Plan '{pres.plan_name}' (Archetyp: {pres.archetype}) [{tag}] ---"])
        if not pres.issues:
            lines.append("  Keine Auffälligkeiten.")
            continue
        labels = {"error": "FEHLER", "warning": "WARNUNG", "info": "HINWEIS"}
        for iss in pres.issues:
            lines.append(f"  [{labels[iss.severity]}] {iss.message}")
    return "\n".join(lines)
