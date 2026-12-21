"""German human-readable rendering for cocbot daily reports."""

from collections.abc import Mapping
from datetime import datetime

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
    act_txt = _fmt_runtime(report.active_seconds)
    if report.start_time and report.end_time:
        t0 = report.start_time.strftime("%Y-%m-%d %H:%M:%S")
        t1 = report.end_time.strftime("%Y-%m-%d %H:%M:%S")
        lines.append(f"Laufzeit: {rt_txt} (aktiv: {act_txt}) | {t0} bis {t1}")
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
        pct_txt = (
            f" | Ø {ar.avg_percent:.1f}% (aus {ar.percent_count}/{ar.count})"
            if ar.avg_percent is not None
            else f" | Ø ?% (aus 0/{ar.count})"
        )
        lines.append(
            f"  Ergebnisse ({ar.count}): 3★={sd[3]} | 2★={sd[2]} | 1★={sd[1]} | "
            f"0★={sd[0]} | ?★={ar.unknown_stars}{pct_txt}"
        )
        tl = ar.total_loot
        al = ar.avg_loot
        lph = ar.loot_per_hour
        alph = ar.active_loot_per_hour
        lines.append(
            f"  Beute Summe (attack_result): {_fmt_num(tl['gold'])} Gold | "
            f"{_fmt_num(tl['elixir'])} Elixier | {_fmt_num(tl['dark_elixir'])} DE"
        )
        lines.append(
            f"  Beute Ø/Angriff: {_fmt_num(al['gold'])} Gold | "
            f"{_fmt_num(al['elixir'])} Elixier | {_fmt_num(al['dark_elixir'])} DE"
        )
        lines.append(
            f"  Beute pro Stunde (gesamt): {_fmt_num(lph['gold'])} Gold/h | "
            f"{_fmt_num(lph['elixir'])} Elixier/h | {_fmt_num(lph['dark_elixir'])} DE/h"
        )
        lines.append(
            f"  Beute pro Stunde (aktiv):  {_fmt_num(alph['gold'])} Gold/h | "
            f"{_fmt_num(alph['elixir'])} Elixier/h | {_fmt_num(alph['dark_elixir'])} DE/h"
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
    if u.wall_skip_reasons:
        lines.append("    Übersprungen nach Grund:")
        for reason, cnt in u.wall_skip_reasons.items():
            lines.append(f"      - {reason}: {cnt}×")
    lines.append(
        f"  Menü: {u.menu_done} bezahlt | Kosten: {_fmt_num(u.menu_spent['gold'])} Gold, "
        f"{_fmt_num(u.menu_spent['elixir'])} Elixier, {_fmt_num(u.menu_spent['dark_elixir'])} DE"
    )
    for p in u.purchases:
        ts_txt = p.timestamp.strftime("%H:%M:%S") if p.timestamp else "--:--:--"
        lines.append(
            f"    - [{ts_txt}] {p.kind}: {p.item or p.kind} "
            f"({_fmt_num(p.price)} {p.resource or '-'})"
        )

    lines.extend(["", "--- Sammeln ---"])
    lines.append(f"  collect_pass: {report.collect_passes} Durchläufe ({report.collect_taps} Taps)")

    disc_total_s = sum(d.duration_seconds for d in report.disconnect_incidents)
    lines.extend(["", "--- Neustarts & Inaktivität ---"])
    lines.append(
        f"  Eskalationen: {len(report.escalations)} | "
        f"Wiederherstellungen: {len(report.recoveries)} | "
        f"Spiel-Neustarts: {len(report.game_restarts)} | "
        f"Inaktivitäts-Vorfälle (disconnected): {len(report.disconnect_incidents)} "
        f"(gesamt {_fmt_runtime(disc_total_s)})"
    )
    long_disc = [d for d in report.disconnect_incidents if d.duration_seconds >= 30.0]
    short_disc = [d for d in report.disconnect_incidents if d.duration_seconds < 30.0]
    for d in long_disc:
        ts_txt = d.start.strftime("%H:%M:%S") if d.start else "--:--:--"
        lines.append(
            f"    - [{ts_txt}] disconnected: Dauer {_fmt_runtime(d.duration_seconds)} "
            f"({d.tick_count} Ticks)"
        )
    if short_disc:
        short_s = sum(d.duration_seconds for d in short_disc)
        lbl = "kurzer Vorfall" if len(short_disc) == 1 else "kurze Vorfälle"
        lines.append(f"    - {len(short_disc)} {lbl} unter 30 s, zusammen {_fmt_runtime(short_s)}")

    timeline: list[tuple[bool, datetime, int, str]] = []
    for esc in report.escalations:
        ts_txt = esc.timestamp.strftime("%H:%M:%S") if esc.timestamp else "--:--:--"
        dur_txt = f" ({esc.duration_s:.1f}s)" if esc.duration_s is not None else ""
        msg = f"    - [{ts_txt}] escalation: {esc.symptom} -> {esc.action}{dur_txt}"
        timeline.append((esc.timestamp is None, esc.timestamp or datetime.min, 0, msg))
    for gr in report.game_restarts:
        ts_txt = gr.timestamp.strftime("%H:%M:%S") if gr.timestamp else "--:--:--"
        extra_parts = [p for p in (gr.screen and f"screen={gr.screen}", gr.restarts) if p]
        extra_txt = f" ({', '.join(extra_parts)})" if extra_parts else ""
        msg = f"    - [{ts_txt}] game_restart: {gr.why}{extra_txt}"
        timeline.append((gr.timestamp is None, gr.timestamp or datetime.min, 1, msg))
    for rec in report.recoveries:
        ts_txt = rec.timestamp.strftime("%H:%M:%S") if rec.timestamp else "--:--:--"
        took_txt = f" in {rec.took_s:.1f}s" if rec.took_s is not None else ""
        msg = f"    - [{ts_txt}] recovered: {rec.action}{took_txt}"
        timeline.append((rec.timestamp is None, rec.timestamp or datetime.min, 2, msg))
    if timeline:
        timeline.sort(key=lambda item: (item[0], item[1], item[2]))
        lines.append("  Zeitleiste (Eskalationen, Spiel-Neustarts, Wiederherstellungen):")
        lines.extend(item[3] for item in timeline)

    ws = report.window_session
    lines.extend(["", "--- Fenster & Sperre ---"])
    lines.append(
        f"  Sperrzeit (session_locked): {ws.session_locks}× "
        f"(gesamt {_fmt_runtime(ws.locked_seconds)})"
    )
    lines.append(
        f"  Minimiert (window_minimized): {ws.window_minimized_count}× "
        f"(gesamt {_fmt_runtime(ws.minimized_seconds)}) | "
        f"window_restored: {ws.window_restored_count}×"
    )
    lines.append(
        f"  farm_backoff: {ws.farm_backoff_count}× "
        f"(Wartezeit {_fmt_runtime(ws.farm_backoff_wait_seconds)})"
    )

    lines.extend(["", "--- Magische Gegenstände ---"])
    if not report.magic_items:
        lines.append("  Keine magischen Gegenstände erfasst.")
    else:
        for mi in report.magic_items:
            if mi.other:
                detail = ", ".join(f"{k}={v}" for k, v in mi.other_statuses.items())
                other_txt = (
                    f" | {mi.other} sonstige ({detail})" if detail else f" | {mi.other} sonstige"
                )
            else:
                other_txt = ""
            lines.append(
                f"  - {mi.item}: {mi.used} benutzt | {mi.unknown} unklar | "
                f"{mi.nothing} nichts zu tun{other_txt}"
            )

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
    return "\n\n".join(format_daily_report_de(rep, title=day) for day, rep in by_day.items())
