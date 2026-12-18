"""Command-line interface for ``python -m cocplan`` (advise, report)."""

import argparse
import json
import sys
from collections.abc import Sequence

from cocplan.account import load_account_profile
from cocplan.advisor import (
    DEFAULT_DARK_ELIXIR_RATE_PER_HOUR,
    DEFAULT_FARM_RATE_PER_HOUR,
    AdvisorMode,
    advise,
)
from cocplan.builder_base import BuilderBasePriority, advise_builder_base
from cocplan.cli_format import format_advice_de
from cocplan.daily_report import (
    DEFAULT_LOG_PATH,
    format_daily_report_de,
    format_multi_day_report_de,
    report_by_day_from_logs,
    report_from_logs,
)
from cocplan.research import next_equipment, next_pet, next_research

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
    return parser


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

    return 1


if __name__ == "__main__":
    sys.exit(main())
