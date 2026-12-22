"""Parser and validator for ``config/attack_plan.toml`` (schema ``cocplan.plancheck/1``)."""

import json
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from cocdata import GameData, display_name, load_game_data
from cocplan.meta import DEFAULT_META_TOML, MetaArmy, get_meta_army

__all__ = [
    "DEFAULT_ATTACK_PLAN_PATH",
    "PLANCHECK_SCHEMA_VERSION",
    "IssueSeverity",
    "ParsedAttackPlan",
    "PlanCheckIssue",
    "PlanCheckReport",
    "PlanCheckResult",
    "PlanStep",
    "check_attack_plan",
    "check_plan_file",
    "format_plan_check_de",
    "load_attack_plans",
]

PLANCHECK_SCHEMA_VERSION = "cocplan.plancheck/1"
DEFAULT_ATTACK_PLAN_PATH = Path("config/attack_plan.toml")
IssueSeverity = Literal["error", "warning", "info"]

_DRAGON_ARCHETYPES: frozenset[str] = frozenset({"dragons", "zap_dragons"})


def _safe_display(entity_id: str) -> str:
    try:
        return display_name(entity_id)
    except ValueError:
        return entity_id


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


def _parse_steps(raw_steps: object) -> tuple[PlanStep, ...]:
    if not isinstance(raw_steps, list):
        return ()
    out: list[PlanStep] = []
    for idx, entry in enumerate(raw_steps, start=1):
        if not isinstance(entry, Mapping):
            continue
        unit_raw = entry.get("unit")
        unit = str(unit_raw).strip() if isinstance(unit_raw, str) and unit_raw.strip() else None
        action = str(entry.get("action", "")).strip()
        pts_raw = entry.get("points", ())
        pts = tuple(int(p) for p in pts_raw) if isinstance(pts_raw, list) else ()
        each = int(entry.get("each", 1))
        at_s = float(entry.get("at_s", 0.0))
        out.append(PlanStep(index=idx, unit=unit, action=action, points=pts, each=each, at_s=at_s))
    return tuple(out)


def load_attack_plans(path: str | Path = DEFAULT_ATTACK_PLAN_PATH) -> dict[str, ParsedAttackPlan]:
    """Read top-level ``[[step]]`` and all ``[[plan]]`` entries from ``attack_plan.toml``."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Attack plan TOML not found: {path}")
    raw = tomllib.loads(p.read_text(encoding="utf-8"))
    plans: dict[str, ParsedAttackPlan] = {}

    top_steps = _parse_steps(raw.get("step", []))
    if top_steps:
        top_name = str(raw.get("name", "")).strip()
        if not top_name:
            units_seen = {s.unit for s in top_steps if s.unit}
            top_name = "pekka" if "pekka" in units_seen else "default"
        plans[top_name] = ParsedAttackPlan(name=top_name, when=(), unless=(), steps=top_steps)

    extra_plans = raw.get("plan", [])
    if isinstance(extra_plans, list):
        for entry in extra_plans:
            if not isinstance(entry, Mapping):
                continue
            pname = str(entry.get("name", "")).strip()
            if not pname:
                continue
            when = tuple(str(u) for u in entry.get("when", ()))
            unless = tuple(str(u) for u in entry.get("unless", ()))
            steps = _parse_steps(entry.get("step", []))
            plans[pname] = ParsedAttackPlan(name=pname, when=when, unless=unless, steps=steps)

    return plans


def _archetypes_in_meta() -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    raw = tomllib.loads(DEFAULT_META_TOML.read_text(encoding="utf-8"))
    out: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {}
    for name, cfg in raw.get("archetypes", {}).items():
        prim = tuple(str(h) for h in cfg.get("heroes", ()))
        subs = tuple(str(h) for h in cfg.get("substitutes", ()))
        out[str(name).strip().lower()] = (prim, subs)
    return out


def _plan_matches_meta(plan_name: str, meta_army: MetaArmy) -> bool:
    pn = plan_name.strip().lower()
    ma = meta_army.archetype.strip().lower()
    if pn == ma:
        return True
    return pn in _DRAGON_ARCHETYPES and ma in _DRAGON_ARCHETYPES


def check_attack_plan(
    plan: ParsedAttackPlan,
    meta_army: MetaArmy,
    *,
    game_data: GameData | None = None,
) -> PlanCheckResult:
    """Validate one ``ParsedAttackPlan`` against ``meta_army`` (units, siege, heroes, spells)."""
    gd = load_game_data() if game_data is None else game_data
    th = meta_army.town_hall
    issues: list[PlanCheckIssue] = []

    deploy_counts: dict[str, int] = {}
    spell_counts: dict[str, int] = {}
    hero_deploys: dict[str, list[PlanStep]] = {}
    hero_abilities: dict[str, list[PlanStep]] = {}
    has_spells_left = False

    for step in plan.steps:
        if step.action == "spells_left":
            has_spells_left = True
            continue
        if step.unit is None:
            continue
        if step.action == "deploy":
            qty = max(1, len(step.points)) * max(1, step.each)
            deploy_counts[step.unit] = deploy_counts.get(step.unit, 0) + qty
            if step.unit in gd.heroes:
                hero_deploys.setdefault(step.unit, []).append(step)
        elif step.action == "spell":
            qty = max(1, len(step.points)) * max(1, step.each)
            spell_counts[step.unit] = spell_counts.get(step.unit, 0) + qty
        elif step.action == "ability" and step.unit in gd.heroes:
            hero_abilities.setdefault(step.unit, []).append(step)

    # 1. Troops: every meta troop must be deployed; compare points * each against army count.
    for tid, army_cnt in meta_army.troops.items():
        planned = deploy_counts.get(tid, 0)
        label = _safe_display(tid)
        if planned == 0:
            issues.append(
                PlanCheckIssue(
                    "error",
                    "missing_troop",
                    tid,
                    f"{label} ({tid}, {army_cnt}× in Armee) fehlt im Plan '{plan.name}'.",
                )
            )
        elif planned < army_cnt:
            leftover = army_cnt - planned
            issues.append(
                PlanCheckIssue(
                    "warning",
                    "troop_underdeployed",
                    tid,
                    f"{leftover} {label} bleiben übrig (Plan setzt {planned}/{army_cnt}).",
                )
            )
        elif planned > army_cnt:
            issues.append(
                PlanCheckIssue(
                    "info",
                    "troop_overdeployed",
                    tid,
                    f"Plan setzt {planned} {label}, Armee hat {army_cnt}.",
                )
            )

    # 2. Siege machines: every configured siege option must have a deploy step.
    for smid in meta_army.siege:
        if deploy_counts.get(smid, 0) == 0:
            issues.append(
                PlanCheckIssue(
                    "error",
                    "missing_siege",
                    smid,
                    f"Belagerungsmaschine '{smid}' hat keinen Schritt im Plan '{plan.name}'.",
                )
            )

    # 3. Heroes (all unlocked heroes for this TH, including substitutes!): deploy + ability check.
    unlocked_heroes = sorted(
        hid for hid, lim in gd.town_hall_limits[th].heroes.items() if lim.max_count > 0
    )
    for hid in unlocked_heroes:
        deploys = hero_deploys.get(hid, [])
        abilities = hero_abilities.get(hid, [])
        if not deploys:
            pronoun = "sie" if hid in ("archer_queen", "royal_champion") else "er"
            issues.append(
                PlanCheckIssue(
                    "error",
                    "missing_hero",
                    hid,
                    f"{hid} hat keinen Schritt im Plan {plan.name}: "
                    f"{pronoun} würde im Kampf nicht gesetzt",
                )
            )
            continue
        first_dep = deploys[0]
        if not abilities:
            issues.append(
                PlanCheckIssue(
                    "warning",
                    "missing_hero_ability",
                    hid,
                    f"Held '{hid}' hat keinen ability-Schritt nach deploy im Plan '{plan.name}'.",
                )
            )
        else:
            valid_after = any(
                ab.index > first_dep.index and ab.at_s >= first_dep.at_s for ab in abilities
            )
            if not valid_after:
                issues.append(
                    PlanCheckIssue(
                        "error",
                        "ability_before_deploy",
                        hid,
                        f"Held '{hid}': ability-Schritt liegt nicht nach dem deploy-Schritt.",
                    )
                )

    # 4. Spells: every spell in the army must be used (and count checked).
    for sid, army_cnt in meta_army.spells.items():
        planned = spell_counts.get(sid, 0)
        label = _safe_display(sid)
        if planned == 0:
            if has_spells_left:
                issues.append(
                    PlanCheckIssue(
                        "warning",
                        "spell_only_via_spells_left",
                        sid,
                        f"{label} ({sid}) hat keinen eigenen Schritt (nur über spells_left).",
                    )
                )
            else:
                issues.append(
                    PlanCheckIssue(
                        "error",
                        "missing_spell",
                        sid,
                        f"Zauber '{sid}' ({army_cnt}× in Armee) wird im Plan '{plan.name}' "
                        f"nicht verwendet.",
                    )
                )
        elif planned < army_cnt and not has_spells_left:
            leftover = army_cnt - planned
            issues.append(
                PlanCheckIssue(
                    "warning",
                    "spell_underdeployed",
                    sid,
                    f"{leftover} {label} bleiben übrig (Plan setzt {planned}/{army_cnt}).",
                )
            )
        elif planned > army_cnt:
            issues.append(
                PlanCheckIssue(
                    "info",
                    "spell_overdeployed",
                    sid,
                    f"Plan setzt {planned} {label}, Armee hat {army_cnt}.",
                )
            )

    return PlanCheckResult(
        plan_name=plan.name,
        archetype=meta_army.archetype,
        town_hall=th,
        issues=tuple(issues),
    )


def check_plan_file(
    plan_path: str | Path = DEFAULT_ATTACK_PLAN_PATH,
    *,
    th: int = 12,
    game_data: GameData | None = None,
) -> PlanCheckReport:
    """Validate matching plans in ``plan_path`` against the ``meta.toml`` army for ``th``."""
    gd = load_game_data() if game_data is None else game_data
    plans = load_attack_plans(plan_path)
    meta_army = get_meta_army(th, game_data=gd)
    known_archetypes = _archetypes_in_meta()

    results: list[PlanCheckResult] = []
    warnings: list[str] = []
    matched_meta = False

    for pname, plan in plans.items():
        if _plan_matches_meta(pname, meta_army):
            matched_meta = True
            results.append(check_attack_plan(plan, meta_army, game_data=gd))
        elif pname.lower() in known_archetypes:
            # Known archetype in meta.toml without a TH-specific unit list here: report as info.
            results.append(
                PlanCheckResult(
                    plan_name=pname,
                    archetype=pname.lower(),
                    town_hall=th,
                    issues=(
                        PlanCheckIssue(
                            "info",
                            "archetype_not_th_meta",
                            None,
                            f"Plan '{pname}' ist nicht die TH{th}-Meta-Armee "
                            f"({meta_army.archetype}); Mengenprüfung übersprungen.",
                        ),
                    ),
                )
            )

    if not matched_meta:
        found = ", ".join(sorted(plans)) or "keine"
        warnings.append(
            f"Kein Plan für TH{th}-Meta-Archetyp '{meta_army.archetype}' in {plan_path} "
            f"gefunden (vorhandene Pläne: {found})."
        )

    return PlanCheckReport(
        plan_file=str(plan_path),
        town_hall=th,
        plans=tuple(results),
        warnings=tuple(warnings),
    )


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
