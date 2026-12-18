"""Command-line interface for ``python -m cocplan advise``."""

import argparse
import json
import sys
from collections.abc import Sequence

from cocdata import display_name
from cocplan.account import AccountProfile, load_account_profile
from cocplan.advisor import (
    DEFAULT_DARK_ELIXIR_RATE_PER_HOUR,
    DEFAULT_FARM_RATE_PER_HOUR,
    Advice,
    AdvisorMode,
    advise,
)

_RESOURCE_DE: dict[str, str] = {
    "gold": "Gold",
    "elixir": "Elixier",
    "dark_elixir": "Dunkles Elixier",
    "builder_gold": "Bauarbeiter-Gold",
    "builder_elixir": "Bauarbeiter-Elixier",
}

_MODE_DE: dict[str, str] = {
    "farm": "Farm",
    "war": "Krieg",
}


def _fmt_num(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def _fmt_duration(seconds: int) -> str:
    if seconds <= 0:
        return "sofort"
    days, rem = divmod(seconds, 86_400)
    hours, rem = divmod(rem, 3_600)
    mins = rem // 60
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if mins and not days:
        parts.append(f"{mins}m")
    return " ".join(parts) if parts else f"{seconds}s"


def _safe_display(entity_id: str) -> str:
    try:
        return display_name(entity_id)
    except ValueError:
        return entity_id


def format_advice_de(profile: AccountProfile, advice: Advice) -> str:
    """Render a German human-readable report (with English in-game entity names)."""
    lines: list[str] = []
    mode_label = _MODE_DE.get(advice.mode, advice.mode)
    lines.append(
        f"=== Clash of Clans Berater — Town Hall {advice.town_hall_level} (Modus: {mode_label}) ==="
    )
    lines.append(f"Bauarbeiter: {advice.free_builders}/{advice.total_builders} frei")

    gold = profile.storages["gold"]
    elixir = profile.storages["elixir"]
    de = profile.storages["dark_elixir"]
    lines.append(
        f"Lager: Gold {_fmt_num(gold.amount)} / {_fmt_num(gold.capacity)} "
        f"({gold.fill_ratio * 100:.0f}%) | "
        f"Elixier {_fmt_num(elixir.amount)} / {_fmt_num(elixir.capacity)} "
        f"({elixir.fill_ratio * 100:.0f}%) | "
        f"Dunkles Elixier {_fmt_num(de.amount)} / {_fmt_num(de.capacity)} "
        f"({de.fill_ratio * 100:.0f}%)"
    )

    if advice.notes:
        lines.append("")
        lines.append("Hinweise:")
        for note in advice.notes:
            lines.append(f"  - {note}")

    lines.append("")
    lines.append(f"--- Nächste Upgrades ({len(advice.upgrades)}) ---")
    if not advice.upgrades:
        lines.append("  Keine sofort startbaren Upgrades.")
    else:
        for idx, upg in enumerate(advice.upgrades, start=1):
            res_de = _RESOURCE_DE.get(upg.resource, upg.resource)
            lines.append(
                f"  {idx}. {upg.display_name}: Level {upg.from_level} -> {upg.to_level} | "
                f"{_fmt_num(upg.cost)} {res_de} | Dauer: {_fmt_duration(upg.build_time_seconds)}"
            )
            lines.append(f"     Grund: {upg.reason} [{upg.priority_tier}]")

    rp = advice.resource_plan
    lines.append("")
    lines.append(
        f"--- Ressourcen-Plan (Farm-Rate: {_fmt_num(rp.farm_rate_gold_elixir_per_hour)} "
        f"Gold/Elixier/h, {_fmt_num(rp.farm_rate_dark_elixir_per_hour)} DE/h) ---"
    )
    if rp.next_expensive_upgrade is None:
        lines.append("  Kein weiteres offenes reguläres Upgrade.")
    else:
        nxt = rp.next_expensive_upgrade
        res_de = _RESOURCE_DE.get(nxt.resource, nxt.resource)
        if nxt.missing_amount == 0:
            eta_text = "sofort bezahlbar (0.0 h Farmzeit)"
        else:
            eta_text = (
                f"fehlen {_fmt_num(nxt.missing_amount)} {res_de} "
                f"(~{nxt.hours_to_afford:.2f} h Farmzeit)"
            )
        lines.append(
            f"  Nächstes anstehendes Upgrade: {nxt.display_name} "
            f"(Level {nxt.from_level} -> {nxt.to_level}, "
            f"{_fmt_num(nxt.cost)} {res_de}) — {eta_text}"
        )
        if nxt.storage_bottleneck:
            lines.append("  ACHTUNG: Lager-Kapazität reicht noch nicht — Lager zuerst ausbauen!")
    if rp.overflow_recommendations:
        lines.append("  Volle Lager (Überlauf vermeiden):")
        for rec in rp.overflow_recommendations:
            res_de = _RESOURCE_DE.get(rec.resource, rec.resource)
            lines.append(f"    - {res_de} ({rec.fill_percent:.1f}%): {rec.action}")

    army = advice.army
    lines.append("")
    lines.append(f"--- Empfohlene Armee: {army.name} (Score: {army.score:.1f}) ---")
    troops_str = ", ".join(
        f"{cnt}x {_safe_display(tid)}" for tid, cnt in sorted(army.composition.items())
    )
    lines.append(f"  Truppen: {troops_str}")
    if army.spells:
        spells_str = ", ".join(
            f"{cnt}x {_safe_display(sid)}" for sid, cnt in sorted(army.spells.items())
        )
        lines.append(f"  Zauber: {spells_str}")
    if army.siege:
        lines.append(f"  Belagerung: {_safe_display(army.siege)}")
    if army.heroes:
        hero_parts: list[str] = []
        for hid in army.heroes:
            eqs = army.equipment.get(hid, ())
            eq_str = f" ({', '.join(_safe_display(e) for e in eqs)})" if eqs else ""
            hero_parts.append(f"{_safe_display(hid)}{eq_str}")
        lines.append(f"  Helden: {', '.join(hero_parts)}")
    lines.append(f"  Begründung: {army.reason}")

    if advice.layout is not None and advice.layout_score is not None:
        lines.append("")
        lines.append(
            f"--- Layout: TH{advice.layout.town_hall_level} ({mode_label}) — "
            f"Score {advice.layout_score.total:.1f}, "
            f"{len(advice.layout.placements)} Gebäude, {len(advice.layout.walls)} Mauern ---"
        )

    if advice.attack_plan is not None:
        ap = advice.attack_plan
        sim = ap.simulation
        lines.append("")
        lines.append(
            f"--- Beispiel-Angriffsplan gegen eigenes Layout ({ap.archetype}, "
            f"Seite: {ap.entry_side}) ---"
        )
        lines.append(
            f"  Simulation: {sim.stars} Sterne | {sim.destruction_percent:.1f}% Zerstörung | "
            f"Dauer {sim.duration_seconds:.0f}s | "
            f"Beute: {_fmt_num(sim.loot_taken.gold)} Gold, "
            f"{_fmt_num(sim.loot_taken.elixir)} Elixier, "
            f"{_fmt_num(sim.loot_taken.dark_elixir)} DE"
        )
        for step in ap.steps[:6]:
            lines.append(
                f"  t={step.time_offset_seconds:4.1f}s | {step.count}x {_safe_display(step.unit)} "
                f"@ {step.tile} — {step.reason}"
            )
        if len(ap.steps) > 6:
            lines.append(f"  ... (+{len(ap.steps) - 6} weitere Schritte)")

    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m cocplan", description="Clash of Clans Planer")
    sub = parser.add_subparsers(dest="command", required=True)

    adv = sub.add_parser("advise", help="Upgrade-, Ressourcen-, Armee- und Angriffsberatung")
    adv.add_argument("profile", help="Pfad zur AccountProfile-JSON-Datei (z. B. example_th12.json)")
    adv.add_argument(
        "--mode",
        choices=("farm", "war"),
        default="farm",
        help="Spielmodus: farm oder war (Standard: farm)",
    )
    adv.add_argument(
        "--max-upgrades",
        type=int,
        default=None,
        help="Maximale Anzahl empfohlener Upgrades (Standard: freie Bauarbeiter)",
    )
    adv.add_argument(
        "--farm-rate",
        type=int,
        default=DEFAULT_FARM_RATE_PER_HOUR,
        help="Farm-Rate in Gold/Elixier pro Stunde (Standard: 800000)",
    )
    adv.add_argument(
        "--de-rate",
        type=int,
        default=DEFAULT_DARK_ELIXIR_RATE_PER_HOUR,
        help="Farm-Rate in Dunklem Elixier pro Stunde (Standard: 8000)",
    )
    adv.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Maschinenlesbare JSON-Ausgabe",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "advise":
        profile = load_account_profile(args.profile)
        mode: AdvisorMode = args.mode
        result = advise(
            profile,
            mode=mode,
            max_upgrades=args.max_upgrades,
            farm_rate_per_hour=args.farm_rate,
            dark_elixir_rate_per_hour=args.de_rate,
        )
        if args.as_json:
            print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
        else:
            print(format_advice_de(profile, result))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
