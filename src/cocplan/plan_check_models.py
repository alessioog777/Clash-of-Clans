"""Data models and German formatter for ``cocplan.plan_check`` (``cocplan.plancheck/1``)."""

import json
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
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
    parse_issues: tuple["PlanCheckIssue", ...] = ()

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


_MAX_EACH = 20
_MAX_POINTS = 40


def parse_plan_steps(raw_steps: object) -> tuple[tuple[PlanStep, ...], list[PlanCheckIssue]]:
    """Parse ``[[step]]`` list and collect structural bot-limit errors."""
    if not isinstance(raw_steps, list):
        return (), []
    out: list[PlanStep] = []
    issues: list[PlanCheckIssue] = []
    for idx, entry in enumerate(raw_steps, start=1):
        if not isinstance(entry, Mapping):
            continue
        unit_raw = entry.get("unit")
        unit = str(unit_raw).strip() if isinstance(unit_raw, str) and unit_raw.strip() else None
        action = str(entry.get("action", "")).strip()
        pts_raw = entry.get("points", [])
        pts: tuple[int, ...] = ()
        bad_pts = (
            not isinstance(pts_raw, list)
            or len(pts_raw) > _MAX_POINTS
            or any(type(p) is not int or not 1 <= p <= _MAX_POINTS for p in pts_raw)
        )
        if bad_pts:
            issues.append(
                PlanCheckIssue(
                    "error",
                    "invalid_points",
                    unit,
                    f"Schritt #{idx}: points müssen 1 bis {_MAX_POINTS} sein (max. {_MAX_POINTS}).",
                )
            )
            if isinstance(pts_raw, list):
                pts = tuple(p for p in pts_raw if type(p) is int)
        else:
            pts = tuple(pts_raw)
        has_each = "each" in entry
        each_raw = entry.get("each", 1)
        if action == "spells_left" and has_each:
            issues.append(
                PlanCheckIssue(
                    "error",
                    "spells_left_has_each",
                    unit,
                    f"Schritt #{idx}: 'spells_left' darf kein 'each' setzen.",
                )
            )
        elif action == "ability" and has_each:
            issues.append(
                PlanCheckIssue(
                    "error",
                    "ability_has_each",
                    unit,
                    f"Schritt #{idx}: 'ability' darf kein 'each' setzen.",
                )
            )
        if type(each_raw) is not int or not 1 <= each_raw <= _MAX_EACH:
            issues.append(
                PlanCheckIssue(
                    "error",
                    "invalid_each",
                    unit,
                    f"Schritt #{idx}: each muss zwischen 1 und {_MAX_EACH} liegen "
                    f"(erhalten: {each_raw!r}).",
                )
            )
            each = 1
        else:
            each = each_raw
        at_s = float(entry.get("at_s", 0.0))
        out.append(PlanStep(index=idx, unit=unit, action=action, points=pts, each=each, at_s=at_s))
    return tuple(out), issues


def load_attack_plans_list(path: str | Path) -> list[ParsedAttackPlan]:
    """Read top-level ``[[step]]`` and all ``[[plan]]`` entries without dropping duplicates."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Attack plan TOML not found: {path}")
    raw = tomllib.loads(p.read_text(encoding="utf-8"))
    plans: list[ParsedAttackPlan] = []
    seen_names: set[str] = set()

    top_steps, top_issues = parse_plan_steps(raw.get("step", []))
    if top_steps:
        top_name = str(raw.get("name", "")).strip() or "default"
        seen_names.add(top_name)
        plans.append(ParsedAttackPlan(top_name, (), (), top_steps, tuple(top_issues)))

    extra_plans = raw.get("plan", [])
    if isinstance(extra_plans, list):
        for p_idx, entry in enumerate(extra_plans, start=1):
            if not isinstance(entry, Mapping):
                continue
            p_issues: list[PlanCheckIssue] = []
            raw_name = entry.get("name")
            pname = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else ""
            if not pname:
                pname = f"<plan #{p_idx}>"
                p_issues.append(
                    PlanCheckIssue(
                        "error",
                        "missing_plan_name",
                        None,
                        f"[[plan]] #{p_idx} hat keinen 'name': jeder [[plan]] braucht einen Namen.",
                    )
                )
            elif pname in seen_names:
                p_issues.append(
                    PlanCheckIssue(
                        "error",
                        "duplicate_plan_name",
                        None,
                        f"Doppelter Plan-Name '{pname}': der Bot lehnt doppelte Namen ab.",
                    )
                )
            else:
                seen_names.add(pname)
            when = tuple(str(u) for u in entry.get("when", ()))
            unless = tuple(str(u) for u in entry.get("unless", ()))
            steps, step_issues = parse_plan_steps(entry.get("step", []))
            plans.append(
                ParsedAttackPlan(pname, when, unless, steps, tuple(p_issues + step_issues))
            )
    return plans
