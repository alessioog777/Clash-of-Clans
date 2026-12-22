"""Command-line interface for ``python -m cocplan`` (advise, report)."""

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from cocplan.account import AccountProfile, load_account_profile, resolve_profile_path
from cocplan.advisor import (
    DEFAULT_DARK_ELIXIR_RATE_PER_HOUR,
    DEFAULT_FARM_RATE_PER_HOUR,
    AdvisorMode,
    advise,
)
from cocplan.build_queue import build_queue, format_queue_de
from cocplan.builder_base import BuilderBasePriority, advise_builder_base
from cocplan.cli_format import format_advice_de
from cocplan.daily_report import (
    DEFAULT_LOG_PATH,
    format_daily_report_de,
    format_multi_day_report_de,
    report_by_day_from_logs,
    report_from_logs,
)
from cocplan.menu_scan import merge_profile, profile_from_menu
from cocplan.meta import (
    compare_meta_research,
    format_meta_de,
    format_meta_json,
    format_meta_toml,
    get_meta_army,
    load_meta_catalog,
)
from cocplan.research import next_equipment, next_pet, next_research
from cocplan.th_readiness import format_readiness_de, th_readiness

__all__ = ["build_parser", "format_advice_de", "main"]


def _configure_utf8_console() -> None:
    """Ensure UTF-8 stdout/stderr on Windows so German Umlaute are never garbled."""
    for stream in (sys.stdout, sys.stderr):
        reconfig = getattr(stream, "reconfigure", None)
        if callable(reconfig):
            try:
                reconfig(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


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
        "--bb-priority",
        choices=("offense_first", "defense_first"),
        default="offense_first",
        help="Builder-Base-Priorität (Standard: offense_first)",
    )
    adv.add_argument(
        "--lab-busy",
        action="store_true",
        help="Labor ist aktuell bereits durch eine laufende Forschung belegt",
    )
    adv.add_argument(
        "--pet-house-busy",
        action="store_true",
        help="Haustier-Haus ist aktuell bereits belegt",
    )
    adv.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Maschinenlesbare JSON-Ausgabe",
    )

    rep = sub.add_parser("report", help="Tagesbericht aus cocbot-Logdateien (inkl. Rotationen)")
    rep.add_argument(
        "logfile",
        nargs="?",
        default=str(DEFAULT_LOG_PATH),
        help="Pfad zur Bot-Logdatei (Standard: logs/cocbot.log inkl. .1, .2 ...)",
    )
    rep.add_argument(
        "--date",
        dest="day",
        default=None,
        help="Einzelner Kalendertag im Format YYYY-MM-DD",
    )
    rep.add_argument(
        "--since",
        default=None,
        help="Startzeitpunkt (YYYY-MM-DD oder YYYY-MM-DD HH:MM:SS)",
    )
    rep.add_argument(
        "--until",
        default=None,
        help="Endzeitpunkt (YYYY-MM-DD oder YYYY-MM-DD HH:MM:SS)",
    )
    rep.add_argument(
        "--all",
        dest="all_days",
        action="store_true",
        help="Getrennter Bericht pro Kalendertag",
    )
    rep.add_argument(
        "--hang-minutes",
        type=float,
        default=15.0,
        help="Schwelle in Minuten für Hinweis auf Hänger (Standard: 15)",
    )
    rep.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Maschinenlesbare JSON-Ausgabe",
    )

    ready = sub.add_parser("th-ready", help="Rathaus-Reife prüfen (alles außer Deko max)")
    ready.add_argument(
        "profile",
        nargs="?",
        default="example_th12.json",
        help="Pfad zu AccountProfile-JSON oder Bauarbeiter-Menü-Scan-JSON",
    )
    ready.add_argument(
        "--base-profile",
        default=None,
        help="Optionales Basis-Profil für merge_profile bei Menü-Scan-Eingabe",
    )
    ready.add_argument(
        "--builders",
        type=int,
        default=None,
        help="Anzahl paralleler Bauarbeiter (Standard: Profilwert)",
    )
    ready.add_argument(
        "--loot-per-hour",
        default=None,
        help="Beute/h als 'gold,elixir,de' (z. B. '800000,800000,8000')",
    )
    ready.add_argument(
        "--log",
        dest="log_path",
        default=None,
        help="Bot-Logdatei für automatische Beute/h aus Teil 1",
    )
    ready.add_argument(
        "--discount",
        type=float,
        default=None,
        help="Optionaler Event-Preisfaktor in (0, 1] (z. B. 0.5)",
    )
    ready.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Maschinenlesbare JSON-Ausgabe",
    )

    q = sub.add_parser("queue", help="Zeitlicher Bauplan bis zum nächsten Rathaus (ohne Mauern)")
    q.add_argument(
        "profile",
        nargs="?",
        default="example_th12.json",
        help="Pfad zu AccountProfile-JSON oder Bauarbeiter-Menü-Scan-JSON",
    )
    q.add_argument(
        "--base-profile",
        default=None,
        help="Optionales Basis-Profil für merge_profile bei Menü-Scan-Eingabe",
    )
    q.add_argument(
        "--builders",
        type=int,
        default=5,
        help="Anzahl paralleler Bauarbeiter (Standard: 5)",
    )
    q.add_argument(
        "--log",
        dest="log_path",
        default=None,
        help="Bot-Logdatei für Beute/h über aktive Stunden aus Teil 1",
    )
    q.add_argument(
        "--loot-per-hour",
        default=None,
        help="Beute/h als 'gold=...,elixir=...,dark=...' oder 'gold,elixir,dark'",
    )
    q.add_argument(
        "--start",
        default=None,
        help="Startzeitpunkt als 'YYYY-MM-DD HH:MM' (Standard: jetzt)",
    )
    q.add_argument(
        "--stock",
        default=None,
        help="Startbestände als 'gold=...,elixir=...,dark=...'",
    )
    q.add_argument(
        "--cap",
        default=None,
        help="Lagergrenzen als 'gold=...,elixir=...,dark=...'",
    )
    q.add_argument(
        "--busy",
        action="append",
        default=[],
        help="Laufender Auftrag als 'name=2d22h' (mehrfach erlaubt)",
    )
    q.add_argument(
        "--discount",
        type=float,
        default=None,
        help="Optionaler Event-Preisfaktor in (0, 1] (z. B. 0.5)",
    )
    q.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Maschinenlesbare JSON-Ausgabe (Schema cocplan.queue/2)",
    )

    m = sub.add_parser("meta", help="Meta-Armee, Cookbook-Rezepte und Forschung je Rathaus (10-15)")
    m.add_argument("--th", type=int, default=None, help="Rathaus-Level (10..15)")
    m.add_argument(
        "--toml",
        dest="as_toml",
        action="store_true",
        help="TOML-Schnipsel für die Bot-Konfiguration ([recipes] und [research])",
    )
    m.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Maschinenlesbare JSON-Ausgabe (Schema cocplan.meta/1)",
    )
    m.add_argument(
        "--profile",
        default=None,
        help="AccountProfile- oder Menü-Scan-JSON für Forschungs-Abgleich",
    )
    m.add_argument(
        "--base-profile",
        default=None,
        help="Optionales Basis-Profil für merge_profile bei Menü-Scan-Eingabe",
    )
    return parser


def _load_profile_or_menu(path_str: str, base_profile: str | None) -> AccountProfile:
    resolved = resolve_profile_path(path_str)
    raw = json.loads(resolved.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "rows" in raw and "town_hall" in raw:
        scanned = profile_from_menu(
            raw["rows"],
            town_hall=raw["town_hall"],
            storages=raw["storages"],
            builders=raw["builders"],
        )
        if base_profile is not None:
            return merge_profile(load_account_profile(base_profile), scanned)
        return scanned
    return load_account_profile(Path(resolved))


def _parse_resource_spec(spec: str, *, flag: str) -> dict[str, float]:
    """Parse ``gold=...,elixir=...,dark=...`` or positional ``gold,elixir,dark``."""
    parts = [p.strip() for p in spec.split(",") if p.strip()]
    if any("=" in p for p in parts):
        out: dict[str, float] = {}
        aliases = {
            "gold": "gold",
            "elixir": "elixir",
            "dark": "dark_elixir",
            "dark_elixir": "dark_elixir",
        }
        for part in parts:
            if "=" not in part:
                raise ValueError(f"{flag}: erwartet key=value, erhalten {part!r}")
            k, v = part.split("=", 1)
            key = aliases.get(k.strip().lower())
            if key is None:
                raise ValueError(f"{flag}: unbekannte Ressource {k!r}")
            out[key] = float(v.strip())
        return out
    if len(parts) == 1:
        val = float(parts[0])
        return {"gold": val, "elixir": val, "dark_elixir": val / 100.0}
    if len(parts) == 3:
        return {
            "gold": float(parts[0]),
            "elixir": float(parts[1]),
            "dark_elixir": float(parts[2]),
        }
    raise ValueError(f"{flag} erwartet key=value oder 1/3 Zahlen, erhalten {spec!r}")


def _parse_start_time(raw: str | None) -> datetime | None:
    if raw is None:
        return None
    return datetime.fromisoformat(raw.strip().replace(" ", "T"))


def main(argv: Sequence[str] | None = None) -> int:
    _configure_utf8_console()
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
        bb_priority: BuilderBasePriority = args.bb_priority
        bb_result = (
            advise_builder_base(profile, priority=bb_priority)
            if profile.builder_base is not None
            else None
        )
        lab_steps = next_research(profile, mode=mode, lab_busy=args.lab_busy)
        eq_steps = next_equipment(profile, mode=mode)
        pet_steps = next_pet(profile, pet_house_busy=args.pet_house_busy)
        if args.as_json:
            payload = result.to_dict()
            payload["builder_base"] = None if bb_result is None else bb_result.to_dict()
            payload["research"] = [s.to_dict() for s in lab_steps]
            payload["equipment"] = [e.to_dict() for e in eq_steps]
            payload["pets"] = [p.to_dict() for p in pet_steps]
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(
                format_advice_de(
                    profile,
                    result,
                    bb_result,
                    research_steps=lab_steps,
                    equipment_steps=eq_steps,
                    pet_steps=pet_steps,
                    lab_busy=args.lab_busy,
                    pet_house_busy=args.pet_house_busy,
                )
            )
        return 0

    if args.command == "report":
        hang_s = args.hang_minutes * 60.0
        if args.all_days:
            by_day = report_by_day_from_logs(
                args.logfile,
                since=args.since,
                until=args.until,
                hang_threshold_seconds=hang_s,
            )
            if args.as_json:
                print(
                    json.dumps(
                        {day: rep.to_dict() for day, rep in by_day.items()},
                        indent=2,
                        ensure_ascii=False,
                    )
                )
            else:
                print(format_multi_day_report_de(by_day))
        else:
            report = report_from_logs(
                args.logfile,
                day=args.day,
                since=args.since,
                until=args.until,
                hang_threshold_seconds=hang_s,
            )
            if args.as_json:
                print(report.to_json())
            else:
                print(format_daily_report_de(report, title=args.day))
        return 0

    if args.command == "th-ready":
        profile = _load_profile_or_menu(args.profile, args.base_profile)
        lph: dict[str, float] | None = None
        if args.loot_per_hour is not None:
            lph = _parse_resource_spec(args.loot_per_hour, flag="--loot-per-hour")
        elif args.log_path is not None:
            lph = report_from_logs(args.log_path).effective_loot_per_hour(active=True)
        readiness = th_readiness(
            profile,
            builders=args.builders,
            loot_per_hour=lph,
            discount_factor=args.discount,
        )
        if args.as_json:
            print(readiness.to_json())
        else:
            print(format_readiness_de(readiness))
        return 0

    if args.command == "queue":
        profile = _load_profile_or_menu(args.profile, args.base_profile)
        lph = None
        if args.loot_per_hour is not None:
            lph = _parse_resource_spec(args.loot_per_hour, flag="--loot-per-hour")
        elif args.log_path is not None:
            lph = report_from_logs(args.log_path).effective_loot_per_hour(active=True)
        stock_map = (
            _parse_resource_spec(args.stock, flag="--stock") if args.stock is not None else None
        )
        cap_map = _parse_resource_spec(args.cap, flag="--cap") if args.cap is not None else None
        q_res = build_queue(
            profile,
            builders=args.builders,
            loot_per_hour=lph,
            start=_parse_start_time(args.start),
            stock=stock_map,
            cap=cap_map,
            busy=args.busy,
            discount_factor=args.discount,
        )
        if args.as_json:
            print(q_res.to_json())
        else:
            print(format_queue_de(q_res))
        return 0

    if args.command == "meta":
        catalog = load_meta_catalog()
        profile = (
            _load_profile_or_menu(args.profile, args.base_profile)
            if args.profile is not None
            else None
        )
        th = args.th if args.th is not None else (profile.town_hall_level if profile else None)
        selected = {th: get_meta_army(th)} if th is not None else catalog
        prof_res = None
        has_lab = None
        if profile is not None and th is not None:
            prof_res, has_lab = compare_meta_research(selected[th], profile)

        if args.as_toml:
            print(format_meta_toml(selected, town_hall=th))
        elif args.as_json:
            print(format_meta_json(selected, profile_research=prof_res, has_lab_data=has_lab))
        elif th is not None:
            print(format_meta_de(selected[th], profile_research=prof_res, has_lab_data=has_lab))
        else:
            print("\n\n".join(format_meta_de(a) for a in selected.values()))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
