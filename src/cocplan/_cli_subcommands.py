"""Subcommand registration and dispatch for ``queue``, ``meta``, and ``walls``."""

import argparse
import json
import sys
from collections.abc import Callable
from datetime import datetime
from typing import Any

from cocplan.account import AccountProfile, load_account_profile, resolve_profile_path
from cocplan.build_queue import build_queue, format_queue_de
from cocplan.daily_report import report_from_logs
from cocplan.meta import (
    compare_meta_research,
    format_meta_de,
    format_meta_json,
    format_meta_toml,
    get_meta_army,
    load_meta_catalog,
)
from cocplan.walls import (
    format_walls_de,
    parse_walls_spec,
    plan_walls,
    walls_from_menu_rows,
)

__all__ = [
    "MISSING_LOOT_MSG",
    "handle_meta",
    "handle_queue",
    "handle_walls",
    "register_extra_subcommands",
]

MISSING_LOOT_MSG = (
    "Beute pro Stunde fehlt: --log logs/cocbot.log oder --loot-per-hour GOLD,ELIXIER,DE angeben"
)


def register_extra_subcommands(sub: Any) -> None:
    """Register ``queue``, ``meta``, and ``walls`` subparsers on ``sub``."""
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
        "--builders", type=int, default=5, help="Anzahl paralleler Bauarbeiter (Standard: 5)"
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
        "--start", default=None, help="Startzeitpunkt als 'YYYY-MM-DD HH:MM' (Standard: jetzt)"
    )
    q.add_argument("--stock", default=None, help="Startbestände als 'gold=...,elixir=...,dark=...'")
    q.add_argument("--cap", default=None, help="Lagergrenzen als 'gold=...,elixir=...,dark=...'")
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

    w = sub.add_parser("walls", help="Mauerplan: Kosten, Wall Rings und Farm-Zeit bis TH-Maximum")
    w.add_argument(
        "profile",
        nargs="?",
        default=None,
        help="Optionaler Pfad zu AccountProfile-JSON oder Bauarbeiter-Menü-Scan-JSON",
    )
    w.add_argument(
        "--walls",
        dest="walls_spec",
        default=None,
        help="Mauern je Stufe als '9=2,10=268,13=22'",
    )
    w.add_argument("--th", type=int, default=None, help="Rathaus-Level (Standard: 12 oder Profil)")
    w.add_argument(
        "--discount",
        type=float,
        default=None,
        help="Optionaler Event-Preisfaktor in (0, 1] (z. B. 0.5)",
    )
    w.add_argument(
        "--rings",
        type=int,
        default=0,
        help="Anzahl Wall Rings (werden auf die teuerste Stufe gerechnet, Standard: 0)",
    )
    w.add_argument(
        "--log",
        dest="log_path",
        default=None,
        help="Bot-Logdatei für Beute/h über aktive Stunden",
    )
    w.add_argument(
        "--loot-per-hour",
        default=None,
        help="Beute/h als 'gold=...,elixir=...,dark=...' oder 'gold,elixir,dark'",
    )
    w.add_argument(
        "--share",
        type=float,
        default=0.5,
        help="Anteil der Gold+Elixier-Beute für Mauern in (0, 1] (Standard: 0.5)",
    )
    w.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Maschinenlesbare JSON-Ausgabe (Schema cocplan.walls/1)",
    )


def handle_queue(
    args: argparse.Namespace,
    *,
    load_profile_fn: Callable[[str, str | None], AccountProfile],
    parse_res_fn: Callable[..., dict[str, float]],
    parse_start_fn: Callable[[str | None], datetime | None],
) -> int:
    """Execute ``python -m cocplan queue``."""
    if args.loot_per_hour is None and args.log_path is None and args.stock is None:
        print(MISSING_LOOT_MSG, file=sys.stderr)
        return 2

    profile = load_profile_fn(args.profile, args.base_profile)
    lph: dict[str, float] | None = None
    if args.loot_per_hour is not None:
        lph = parse_res_fn(args.loot_per_hour, flag="--loot-per-hour")
    elif args.log_path is not None:
        lph = report_from_logs(args.log_path).effective_loot_per_hour(active=True)

    stock_map = parse_res_fn(args.stock, flag="--stock") if args.stock is not None else None
    cap_map = parse_res_fn(args.cap, flag="--cap") if args.cap is not None else None
    q_res = build_queue(
        profile,
        builders=args.builders,
        loot_per_hour=lph,
        start=parse_start_fn(args.start),
        stock=stock_map,
        cap=cap_map,
        busy=args.busy,
        discount_factor=args.discount,
    )
    print(q_res.to_json() if args.as_json else format_queue_de(q_res))
    return 0


def handle_meta(
    args: argparse.Namespace,
    *,
    load_profile_fn: Callable[[str, str | None], AccountProfile],
) -> int:
    """Execute ``python -m cocplan meta``."""
    catalog = load_meta_catalog()
    profile = load_profile_fn(args.profile, args.base_profile) if args.profile is not None else None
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


def handle_walls(
    args: argparse.Namespace,
    *,
    parse_res_fn: Callable[..., dict[str, float]],
) -> int:
    """Execute ``python -m cocplan walls``."""
    if args.walls_spec is not None:
        walls_map = parse_walls_spec(args.walls_spec)
        th = 12 if args.th is None else args.th
    elif args.profile is not None:
        resolved = resolve_profile_path(args.profile)
        raw = json.loads(resolved.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "rows" in raw and "town_hall" in raw:
            th = raw["town_hall"] if args.th is None else args.th
            walls_map = walls_from_menu_rows(raw["rows"], town_hall=th)
        else:
            prof = load_account_profile(resolved)
            th = prof.town_hall_level if args.th is None else args.th
            walls_map = dict(prof.walls)
    else:
        print(
            "Mauern fehlen: --walls '9=2,10=268,13=22' oder Profil-/Menü-Scan-Pfad angeben",
            file=sys.stderr,
        )
        return 2

    lph: dict[str, float] | None = None
    if args.loot_per_hour is not None:
        lph = parse_res_fn(args.loot_per_hour, flag="--loot-per-hour")
    elif args.log_path is not None:
        lph = report_from_logs(args.log_path).effective_loot_per_hour(active=True)

    plan = plan_walls(
        walls_map,
        town_hall=th,
        discount_factor=args.discount,
        rings=args.rings,
        loot_per_hour=lph,
        share=args.share,
    )
    print(plan.to_json() if args.as_json else format_walls_de(plan))
    return 0
