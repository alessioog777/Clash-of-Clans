"""Parser and validator for ``config/attack_plan.toml`` (schema ``cocplan.plancheck/1``)."""

import tomllib
from collections.abc import Mapping
from pathlib import Path

from cocdata import GameData, display_name, load_game_data
from cocplan.meta import DEFAULT_META_TOML, MetaArmy, get_meta_army
from cocplan.plan_check_models import (
    PLANCHECK_SCHEMA_VERSION,
    IssueSeverity,
    ParsedAttackPlan,
    PlanCheckIssue,
    PlanCheckReport,
    PlanCheckResult,
    PlanStep,
    format_plan_check_de,
)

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

DEFAULT_ATTACK_PLAN_PATH = Path("config/attack_plan.toml")
_DRAGON_ARCHETYPES: frozenset[str] = frozenset({"dragons", "zap_dragons"})


def _safe_display(entity_id: str) -> str:
    try:
        return display_name(entity_id)
    except ValueError:
        return entity_id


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
        top_name = str(raw.get("name", "")).strip() or "default"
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


_VALID_ACTIONS: frozenset[str] = frozenset({"deploy", "spell", "ability", "spells_left"})


def _check_plan_basics(
    plan: ParsedAttackPlan,
    th: int,
    gd: GameData,
) -> tuple[list[PlanCheckIssue], dict[str, int], dict[str, int], bool]:
    """Run archetype-independent checks (step semantics, heroes, spells) on any plan."""
    issues: list[PlanCheckIssue] = []
    deploy_counts: dict[str, int] = {}
    spell_counts: dict[str, int] = {}
    hero_deploys: dict[str, list[PlanStep]] = {}
    hero_abilities: dict[str, list[PlanStep]] = {}
    has_spells_left = False

    if plan.steps and plan.steps[0].action != "deploy":
        issues.append(
            PlanCheckIssue(
                "error",
                "first_step_not_deploy",
                plan.steps[0].unit,
                f"Erster Schritt in Plan '{plan.name}' muss 'deploy' sein "
                f"(gefunden: '{plan.steps[0].action}').",
            )
        )

    prev_at_s = 0.0
    for step in plan.steps:
        if step.at_s < prev_at_s:
            issues.append(
                PlanCheckIssue(
                    "error",
                    "unordered_step_time",
                    step.unit,
                    f"Schritt #{step.index} in Plan '{plan.name}': at_s={step.at_s} liegt vor "
                    f"vorherigem Schritt ({prev_at_s}).",
                )
            )
        prev_at_s = max(prev_at_s, step.at_s)
        if step.action not in _VALID_ACTIONS:
            issues.append(
                PlanCheckIssue(
                    "error",
                    "invalid_action",
                    step.unit,
                    f"Schritt #{step.index} in Plan '{plan.name}': unbekannte Aktion "
                    f"'{step.action}'.",
                )
            )
            continue
        if step.action == "spells_left":
            has_spells_left = True
            if step.unit is not None:
                issues.append(
                    PlanCheckIssue(
                        "error",
                        "spells_left_has_unit",
                        step.unit,
                        f"Schritt #{step.index}: 'spells_left' darf keine unit setzen.",
                    )
                )
            if not step.points:
                issues.append(
                    PlanCheckIssue(
                        "error",
                        "missing_points",
                        None,
                        f"Schritt #{step.index}: 'spells_left' braucht mindestens einen Punkt.",
                    )
                )
            continue
        if step.unit is None:
            issues.append(
                PlanCheckIssue(
                    "error",
                    "missing_unit",
                    None,
                    f"Schritt #{step.index} ('{step.action}') hat keine unit.",
                )
            )
            continue
        if step.action == "deploy":
            if not step.points:
                issues.append(
                    PlanCheckIssue(
                        "error",
                        "missing_points",
                        step.unit,
                        f"Schritt #{step.index} ('deploy' {step.unit}) hat keine points.",
                    )
                )
            if (
                step.unit not in gd.troops
                and step.unit not in gd.heroes
                and step.unit not in gd.siege_machines
            ):
                issues.append(
                    PlanCheckIssue(
                        "error",
                        "unknown_unit",
                        step.unit,
                        f"Unbekannte Einheit '{step.unit}' in Schritt #{step.index}.",
                    )
                )
            qty = max(1, len(step.points)) * max(1, step.each)
            deploy_counts[step.unit] = deploy_counts.get(step.unit, 0) + qty
            if step.unit in gd.heroes:
                hero_deploys.setdefault(step.unit, []).append(step)
        elif step.action == "spell":
            if not step.points:
                issues.append(
                    PlanCheckIssue(
                        "error",
                        "missing_points",
                        step.unit,
                        f"Schritt #{step.index} ('spell' {step.unit}) hat keine points.",
                    )
                )
            if step.unit not in gd.spells:
                issues.append(
                    PlanCheckIssue(
                        "error",
                        "unknown_spell",
                        step.unit,
                        f"Unbekannter Zauber '{step.unit}' in Schritt #{step.index}.",
                    )
                )
            qty = max(1, len(step.points)) * max(1, step.each)
            spell_counts[step.unit] = spell_counts.get(step.unit, 0) + qty
        elif step.action == "ability":
            if step.points:
                issues.append(
                    PlanCheckIssue(
                        "error",
                        "ability_has_points",
                        step.unit,
                        f"Schritt #{step.index} ('ability' {step.unit}) darf keine points haben.",
                    )
                )
            if step.unit not in gd.heroes:
                issues.append(
                    PlanCheckIssue(
                        "error",
                        "unknown_hero",
                        step.unit,
                        f"Schritt #{step.index}: 'ability' gilt nur für Helden, nicht "
                        f"'{step.unit}'.",
                    )
                )
            else:
                hero_abilities.setdefault(step.unit, []).append(step)

    # Heroes (all unlocked heroes for this TH, including substitutes): deploy + ability check.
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
        elif not any(ab.index > first_dep.index and ab.at_s >= first_dep.at_s for ab in abilities):
            issues.append(
                PlanCheckIssue(
                    "error",
                    "ability_before_deploy",
                    hid,
                    f"Held '{hid}': ability-Schritt liegt nicht nach dem deploy-Schritt.",
                )
            )

    if th >= 5 and not spell_counts and not has_spells_left:
        issues.append(
            PlanCheckIssue(
                "warning",
                "no_spells_in_plan",
                None,
                f"Plan '{plan.name}' enthält keinen Zauber-Schritt und kein 'spells_left'.",
            )
        )

    return issues, deploy_counts, spell_counts, has_spells_left


def check_attack_plan(
    plan: ParsedAttackPlan,
    meta_army: MetaArmy | None = None,
    *,
    town_hall: int | None = None,
    archetype: str | None = None,
    game_data: GameData | None = None,
) -> PlanCheckResult:
    """Validate ``plan``: always check steps/heroes/spells; compare quantities if meta matches."""
    gd = load_game_data() if game_data is None else game_data
    th = meta_army.town_hall if meta_army is not None else town_hall
    if th is None or th not in gd.town_hall_limits:
        raise ValueError(f"town_hall must be a valid TH int, got {th!r}")

    issues, deploy_counts, spell_counts, has_spells_left = _check_plan_basics(plan, th, gd)

    if meta_army is not None:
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
                issues.append(
                    PlanCheckIssue(
                        "warning",
                        "troop_underdeployed",
                        tid,
                        f"{army_cnt - planned} {label} bleiben übrig "
                        f"(Plan setzt {planned}/{army_cnt}).",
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
                issues.append(
                    PlanCheckIssue(
                        "warning",
                        "spell_underdeployed",
                        sid,
                        f"{army_cnt - planned} {label} bleiben übrig "
                        f"(Plan setzt {planned}/{army_cnt}).",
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
        archetype=meta_army.archetype if meta_army is not None else archetype,
        town_hall=th,
        issues=tuple(issues),
    )


def check_plan_file(
    plan_path: str | Path = DEFAULT_ATTACK_PLAN_PATH,
    *,
    th: int = 12,
    game_data: GameData | None = None,
) -> PlanCheckReport:
    """Validate every plan in ``plan_path`` (meta quantities only for matching TH archetype)."""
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
        else:
            arch = pname.lower() if pname.lower() in known_archetypes else None
            base_res = check_attack_plan(plan, None, town_hall=th, archetype=arch, game_data=gd)
            skip_info = PlanCheckIssue(
                "info",
                "archetype_not_th_meta",
                None,
                f"Plan '{pname}' ist nicht die TH{th}-Meta-Armee "
                f"({meta_army.archetype}); Mengenprüfung übersprungen.",
            )
            results.append(
                PlanCheckResult(
                    plan_name=base_res.plan_name,
                    archetype=base_res.archetype,
                    town_hall=base_res.town_hall,
                    issues=(skip_info, *base_res.issues),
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
