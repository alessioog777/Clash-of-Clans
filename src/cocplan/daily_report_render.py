"""German human-readable rendering for cocbot daily reports."""

from collections.abc import Mapping

from cocplan.daily_report_models import DailyReport

__all__ = ["format_daily_report_de", "format_multi_day_report_de"]


def _fmt_num(val: int | float) -> str:
    return f"{int(round(val)):,}".replace(",", " ")


def _fmt_runtime(seconds: float | None) -> str:
    if seconds is None:
        return "unbekannt (keine Zeitstempel)"
    total_s = int(round(seconds))
    hours, rem = divmod(total_s, 3_600)
    mins, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {mins:02d}m {secs:02d}s"
    if mins:
        return f"{mins}m {secs:02d}s"
    return f"{secs}s"


def format_daily_report_de(report: DailyReport, *, title: str | None = None) -> str:
    """Render ``DailyReport`` as a German human-readable summary (UTF-8 with Umlaute)."""
    header = "=== Bot-Tagesbericht ===" if title is None else f"=== Bot-Tagesbericht ({title}) ==="
    lines: list[str] = [header]
    rt_txt = _fmt_runtime(report.runtime_seconds)
    if report.start_time and report.end_time:
        t0 = report.start_time.strftime("%Y-%m-%d %H:%M:%S")
        t1 = report.end_time.strftime("%Y-%m-%d %H:%M:%S")
        lines.append(f"Laufzeit: {rt_txt} ({t0} bis {t1})")
    else:
        lines.append(f"Laufzeit: {rt_txt}")
    lines.append(
        f"Logzeilen: {report.total_lines} "
        f"(davon ohne Zeitstempel: {report.lines_without_timestamp})"
    )

    a = report.attacks
    ar = report.attack_results
    lines.extend(["", "--- Angriffe & Beute ---"])
    lines.append(
        f"  Angriffe: {a.total} gesamt | {a.done} fertig | "
        f"{a.aborted} abgebrochen | {a.without_home} ohne Heimkehr"
    )
    if ar.count > 0:
        sd = ar.stars_distribution
        pct_txt = f" | Ø {ar.avg_percent:.1f}%" if ar.avg_percent is not None else ""
        lines.append(
            f"  Ergebnisse ({ar.count}): 3★={sd[3]} | 2★={sd[2]} | 1★={sd[1]} | 0★={sd[0]}{pct_txt}"
        )
        tl = ar.total_loot
        al = ar.avg_loot
        lph = ar.loot_per_hour
        lines.append(
            f"  Beute Summe (attack_result): {_fmt_num(tl['gold'])} Gold | "
            f"{_fmt_num(tl['elixir'])} Elixier | {_fmt_num(tl['dark_elixir'])} DE"
        )
        lines.append(
            f"  Beute Ø/Angriff: {_fmt_num(al['gold'])} Gold | "
            f"{_fmt_num(al['elixir'])} Elixier | {_fmt_num(al['dark_elixir'])} DE"
        )
        lines.append(
            f"  Beute pro Stunde: {_fmt_num(lph['gold'])} Gold/h | "
            f"{_fmt_num(lph['elixir'])} Elixier/h | {_fmt_num(lph['dark_elixir'])} DE/h"
        )
    lt = report.looted_resources
    lines.append(
        f"  Gegenprobe (Lager-Differenzen): {_fmt_num(lt['gold'])} Gold | "
        f"{_fmt_num(lt['elixir'])} Elixier | {_fmt_num(lt['dark_elixir'])} Dunkles Elixier"
    )
    if any(report.unexplained_drops.values()):
        dr = report.unexplained_drops
        lines.append(
            f"  Sonstige Lager-Rückgänge (kein Kauf): {_fmt_num(dr['gold'])} Gold | "
            f"{_fmt_num(dr['elixir'])} Elixier | {_fmt_num(dr['dark_elixir'])} Dunkles Elixier"
        )

    sc = report.scouting
    lines.extend(["", "--- Scouting ---"])
    lines.append(
        f"  Gesehene Gegner: {sc.seen} | Angenommen: {sc.accepted} | Abgelehnt: {sc.rejected}"
    )

    u = report.upgrades
    lines.extend(["", "--- Käufe & Upgrades ---"])
    lines.append(
        f"  Mauern: {u.wall_done} erledigt, {u.wall_skipped} übersprungen | "
        f"Kosten: {_fmt_num(u.wall_spent['gold'])} Gold, {_fmt_num(u.wall_spent['elixir'])} Elixier"
    )
    lines.append(
        f"  Menü: {u.menu_done} bezahlt | Kosten: {_fmt_num(u.menu_spent['gold'])} Gold, "
        f"{_fmt_num(u.menu_spent['elixir'])} Elixier, {_fmt_num(u.menu_spent['dark_elixir'])} DE"
    )
    for p in u.purchases[:10]:
        ts_txt = p.timestamp.strftime("%H:%M:%S") if p.timestamp else "--:--:--"
        item_txt = p.item or p.kind
        res_txt = p.resource or "-"
        lines.append(f"    - [{ts_txt}] {p.kind}: {item_txt} ({_fmt_num(p.price)} {res_txt})")

    lines.extend(["", "--- Sammeln ---"])
    lines.append(f"  collect_pass: {report.collect_passes} Durchläufe ({report.collect_taps} Taps)")

    lines.extend(["", "--- Neustarts & Inaktivität ---"])
    lines.append(
        f"  Eskalationen: {len(report.escalations)} | "
        f"Wiederherstellungen: {len(report.recoveries)} | "
        f"Inaktivitäts-Reloads (disconnected): {report.disconnect_reloads}"
    )
    for esc in report.escalations[:10]:
        ts_txt = esc.timestamp.strftime("%H:%M:%S") if esc.timestamp else "--:--:--"
        dur_txt = f" ({esc.duration_s:.1f}s)" if esc.duration_s is not None else ""
        lines.append(f"    - [{ts_txt}] escalation: {esc.symptom} -> {esc.action}{dur_txt}")
    for rec in report.recoveries[:10]:
        ts_txt = rec.timestamp.strftime("%H:%M:%S") if rec.timestamp else "--:--:--"
        took_txt = f" in {rec.took_s:.1f}s" if rec.took_s is not None else ""
        lines.append(f"    - [{ts_txt}] recovered: {rec.action}{took_txt}")

    lines.extend(["", "--- Wartegründe ---"])
    if not report.wait_reasons:
        lines.append("  Keine Wartezeiten erfasst.")
    else:
        lines.extend(f"  - {why}: {cnt}×" for why, cnt in report.wait_reasons.items())

    err_n, warn_n = len(report.errors), len(report.warnings)
    lines.extend(["", f"--- Fehler & Warnungen ({err_n} Fehler, {warn_n} Warnungen) ---"])
    if not report.errors and not report.warnings:
        lines.append("  Keine Fehler oder Warnungen.")
    else:
        lines.extend(f"  [FEHLER] {msg}" for msg in report.errors[:10])
        lines.extend(f"  [WARNUNG] {msg}" for msg in report.warnings[:10])

    hang_total = len(report.idle_gaps) + len(report.upgrade_stuck_reasons)
    lines.extend(["", f"--- Hänger & Pausen > 15 Min ({hang_total}) ---"])
    if not report.idle_gaps and not report.upgrade_stuck_reasons:
        lines.append("  Keine Hänger oder Pausen länger als 15 Minuten.")
    else:
        lines.extend(f"  - upgrade_stuck: {why}" for why in report.upgrade_stuck_reasons[:10])
        lines.extend(
            f"  - Pause {g.start.strftime('%H:%M:%S')} -> {g.end.strftime('%H:%M:%S')} "
            f"({_fmt_runtime(g.duration_seconds)} ohne Aktion)"
            for g in report.idle_gaps
        )

    if report.unknown_events:
        lines.extend(["", "--- Unbekannte Events ---"])
        lines.extend(f"  - {ev}: {cnt}×" for ev, cnt in report.unknown_events.items())

    return "\n".join(lines)


def format_multi_day_report_de(by_day: Mapping[str, DailyReport]) -> str:
    """Render one German daily report per calendar day (``--all``)."""
    if not by_day:
        return "=== Bot-Tagesbericht ===\nKeine Logeinträge im gewählten Zeitraum."
    blocks = [format_daily_report_de(rep, title=day) for day, rep in by_day.items()]
    return "\n\n".join(blocks)
