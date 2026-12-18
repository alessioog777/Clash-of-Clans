"""Parse cocbot log files and generate German daily summary reports (text and JSON)."""

import json
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

__all__ = [
    "DEFAULT_HANG_THRESHOLD_SECONDS",
    "KNOWN_EVENTS",
    "AttackSummary",
    "DailyReport",
    "IdleGap",
    "LogEntry",
    "UpgradeSummary",
    "analyze_log_lines",
    "format_daily_report_de",
    "parse_kv_fields",
    "parse_log_line",
    "report_from_file",
]

DEFAULT_HANG_THRESHOLD_SECONDS = 15 * 60

KNOWN_EVENTS: frozenset[str] = frozenset(
    {
        "resources",
        "attack_end",
        "farm_attack_end",
        "farm_wait",
        "upgrade_end",
        "upgrade_stopped",
        "menu_paid",
        "hud_zoom_out",
    }
)

_RESOURCES: tuple[str, str, str] = ("gold", "elixir", "dark_elixir")

_TS_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?)\s+(?P<rest>.*)$"
)
_LOG_HEADER_RE = re.compile(
    r"^(?P<level>DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+(?P<logger>[A-Za-z0-9_.-]+):\s*(?P<msg>.*)$"
)
_KV_RE = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)=(?:"([^"]*)"|\'([^\']*)\'|(\S+))')


@dataclass(frozen=True, slots=True)
class LogEntry:
    """One parsed line from a cocbot log file."""

    line_number: int
    timestamp: datetime | None
    level: str | None
    logger: str | None
    event: str | None
    fields: dict[str, str]
    raw: str


def _iso(dt: datetime | None) -> str | None:
    return None if dt is None else dt.isoformat(sep=" ", timespec="seconds")


@dataclass(frozen=True, slots=True)
class AttackSummary:
    """Aggregated attack counts from the log."""

    total: int
    done: int
    aborted: int
    without_home: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class UpgradeSummary:
    """Aggregated wall and builder-menu upgrade counts and costs."""

    wall_done: int
    wall_skipped: int
    wall_spent: dict[str, int]
    menu_done: int
    menu_spent: dict[str, int]
    total_spent: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class IdleGap:
    """Gap between consecutive timestamped log lines exceeding the hang threshold."""

    start: datetime
    end: datetime
    duration_seconds: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": _iso(self.start),
            "end": _iso(self.end),
            "duration_seconds": round(self.duration_seconds, 1),
        }


@dataclass(frozen=True, slots=True)
class DailyReport:
    """Complete structured daily summary of a cocbot log run."""

    total_lines: int
    lines_without_timestamp: int
    start_time: datetime | None
    end_time: datetime | None
    runtime_seconds: float | None
    attacks: AttackSummary
    looted_resources: dict[str, int]
    unexplained_drops: dict[str, int]
    upgrades: UpgradeSummary
    wait_reasons: dict[str, int]
    warnings: tuple[str, ...]
    errors: tuple[str, ...]
    idle_gaps: tuple[IdleGap, ...]
    event_counts: dict[str, int]
    unknown_events: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_lines": self.total_lines,
            "lines_without_timestamp": self.lines_without_timestamp,
            "start_time": _iso(self.start_time),
            "end_time": _iso(self.end_time),
            "runtime_seconds": None
            if self.runtime_seconds is None
            else round(self.runtime_seconds, 1),
            "attacks": self.attacks.to_dict(),
            "looted_resources": dict(self.looted_resources),
            "unexplained_drops": dict(self.unexplained_drops),
            "upgrades": self.upgrades.to_dict(),
            "wait_reasons": dict(self.wait_reasons),
            "warnings_count": len(self.warnings),
            "warnings": list(self.warnings),
            "errors_count": len(self.errors),
            "errors": list(self.errors),
            "idle_gaps": [g.to_dict() for g in self.idle_gaps],
            "event_counts": dict(self.event_counts),
            "unknown_events": dict(self.unknown_events),
        }

    def to_json(self) -> str:
        """Render the report as formatted JSON."""
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)


def _parse_timestamp(raw_ts: str) -> datetime | None:
    cleaned = raw_ts.strip().replace(",", ".")
    try:
        return datetime.fromisoformat(cleaned)
    except ValueError:
        return None


def parse_kv_fields(message: str) -> dict[str, str]:
    """Extract ``key=value`` pairs (including single/double-quoted values) from ``message``."""
    return {
        m.group(1): (m.group(2) if m.group(2) is not None else (m.group(3) or m.group(4)))
        for m in _KV_RE.finditer(message)
    }


def parse_log_line(line: str, *, line_number: int = 1) -> LogEntry:
    """Parse a single bot log line robustly (tolerating missing timestamps)."""
    raw = line.rstrip("\r\n")
    ts: datetime | None = None
    rest = raw.strip()
    if (m_ts := _TS_RE.match(rest)) is not None and (parsed := _parse_timestamp(m_ts.group("ts"))):
        ts, rest = parsed, m_ts.group("rest")
    m_hdr = _LOG_HEADER_RE.match(rest)
    level, logger, msg = (
        (m_hdr.group("level"), m_hdr.group("logger"), m_hdr.group("msg"))
        if m_hdr
        else (None, None, rest)
    )
    fields = parse_kv_fields(msg)
    return LogEntry(line_number, ts, level, logger, fields.get("event"), fields, raw)


def _parse_int(val: str | None) -> int | None:
    if val is None or val in ("", "-"):
        return None
    try:
        return int(val)
    except ValueError:
        return None


def _is_false_flag(val: str | None) -> bool:
    return val is not None and val.strip().lower() in ("false", "0", "no")


def analyze_log_lines(
    lines: Iterable[str],
    *,
    hang_threshold_seconds: float = DEFAULT_HANG_THRESHOLD_SECONDS,
) -> DailyReport:
    """Analyze bot log lines into a ``DailyReport``."""
    if type(hang_threshold_seconds) not in (int, float) or float(hang_threshold_seconds) <= 0.0:
        raise ValueError(f"hang_threshold_seconds must be > 0, got {hang_threshold_seconds!r}")

    total_lines = lines_without_ts = atk_done = atk_aborted = atk_no_home = 0
    wall_done = wall_skipped = menu_done = 0
    first_ts: datetime | None = None
    last_ts: datetime | None = None
    last_attack_end: tuple[datetime | None, str | None] | None = None
    idle_gaps: list[IdleGap] = []
    wall_spent = {r: 0 for r in _RESOURCES}
    menu_spent = {r: 0 for r in _RESOURCES}
    pending_spent = {r: 0 for r in _RESOURCES}
    looted = {r: 0 for r in _RESOURCES}
    drops = {r: 0 for r in _RESOURCES}
    last_resources: dict[str, int] = {}
    wait_reasons: dict[str, int] = {}
    event_counts: dict[str, int] = {}
    unknown_events: dict[str, int] = {}
    warnings_list: list[str] = []
    errors_list: list[str] = []

    for idx, raw_line in enumerate(lines, start=1):
        if not raw_line.strip():
            continue
        total_lines += 1
        entry = parse_log_line(raw_line, line_number=idx)

        if entry.timestamp is None:
            lines_without_ts += 1
        else:
            if first_ts is None:
                first_ts = entry.timestamp
            if last_ts is not None:
                gap = (entry.timestamp - last_ts).total_seconds()
                if gap > float(hang_threshold_seconds):
                    idle_gaps.append(
                        IdleGap(start=last_ts, end=entry.timestamp, duration_seconds=gap)
                    )
            if last_ts is None or entry.timestamp >= last_ts:
                last_ts = entry.timestamp

        if entry.level == "WARNING":
            warnings_list.append(entry.raw)
        elif entry.level in ("ERROR", "CRITICAL"):
            errors_list.append(entry.raw)

        ev = entry.event
        if ev is None:
            continue
        event_counts[ev] = event_counts.get(ev, 0) + 1
        if ev not in KNOWN_EVENTS:
            unknown_events[ev] = unknown_events.get(ev, 0) + 1
            continue

        if ev == "resources":
            for res in _RESOURCES:
                val = _parse_int(entry.fields.get(res))
                if val is None:
                    continue
                if res in last_resources:
                    expected = last_resources[res] - pending_spent[res]
                    delta = val - expected
                    if delta > 0:
                        looted[res] += delta
                    elif delta < 0:
                        drops[res] += -delta
                pending_spent[res] = 0
                last_resources[res] = val

        elif ev in ("attack_end", "farm_attack_end"):
            status = entry.fields.get("status", "")
            paired = False
            if ev == "farm_attack_end":
                if last_attack_end is not None and last_attack_end[1] == status:
                    prev_ts = last_attack_end[0]
                    paired = (
                        prev_ts is None
                        or entry.timestamp is None
                        or abs((entry.timestamp - prev_ts).total_seconds()) <= 10.0
                    )
                last_attack_end = None
            else:
                last_attack_end = (entry.timestamp, status)
            if not paired:
                atk_done += int(status == "done")
                atk_aborted += int(status != "done")
                atk_no_home += int(_is_false_flag(entry.fields.get("home")))

        elif ev == "farm_wait":
            why = entry.fields.get("why", "unknown")
            wait_reasons[why] = wait_reasons.get(why, 0) + 1

        elif ev == "upgrade_end":
            status = entry.fields.get("status", "")
            res = entry.fields.get("resource", "")
            spent = _parse_int(entry.fields.get("spent"))
            if spent is None:
                spent = _parse_int(entry.fields.get("price")) or 0
            if status == "done":
                wall_done += 1
                if res in wall_spent and spent > 0:
                    wall_spent[res] += spent
                    pending_spent[res] += spent
            elif status == "skipped":
                wall_skipped += 1

        elif ev == "menu_paid":
            menu_done += 1
            explicit_res = entry.fields.get("resource", "")
            explicit_spent = _parse_int(entry.fields.get("spent")) or _parse_int(
                entry.fields.get("price")
            )
            if explicit_res in menu_spent and explicit_spent and explicit_spent > 0:
                menu_spent[explicit_res] += explicit_spent
                pending_spent[explicit_res] += explicit_spent
            else:
                # menu_paid logs the post-purchase resource balance (e.g. dark_elixir=193000).
                for res in _RESOURCES:
                    after_val = _parse_int(entry.fields.get(res))
                    if after_val is None:
                        continue
                    if res in last_resources and after_val < last_resources[res]:
                        cost = last_resources[res] - after_val
                        menu_spent[res] += cost
                    last_resources[res] = after_val
                    pending_spent[res] = 0

    runtime = (
        None if (first_ts is None or last_ts is None) else (last_ts - first_ts).total_seconds()
    )
    total_spent = {r: wall_spent[r] + menu_spent[r] for r in _RESOURCES}
    sorted_waits = dict(sorted(wait_reasons.items(), key=lambda kv: (-kv[1], kv[0])))

    return DailyReport(
        total_lines=total_lines,
        lines_without_timestamp=lines_without_ts,
        start_time=first_ts,
        end_time=last_ts,
        runtime_seconds=runtime,
        attacks=AttackSummary(
            total=atk_done + atk_aborted,
            done=atk_done,
            aborted=atk_aborted,
            without_home=atk_no_home,
        ),
        looted_resources=looted,
        unexplained_drops=drops,
        upgrades=UpgradeSummary(
            wall_done=wall_done,
            wall_skipped=wall_skipped,
            wall_spent=wall_spent,
            menu_done=menu_done,
            menu_spent=menu_spent,
            total_spent=total_spent,
        ),
        wait_reasons=sorted_waits,
        warnings=tuple(warnings_list),
        errors=tuple(errors_list),
        idle_gaps=tuple(idle_gaps),
        event_counts=dict(sorted(event_counts.items())),
        unknown_events=dict(sorted(unknown_events.items())),
    )


def report_from_file(
    path: str | Path,
    *,
    hang_threshold_seconds: float = DEFAULT_HANG_THRESHOLD_SECONDS,
) -> DailyReport:
    """Read a log file from ``path`` and build its ``DailyReport``."""
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"Log file not found: {path}")
    with target.open(encoding="utf-8", errors="replace") as handle:
        return analyze_log_lines(handle, hang_threshold_seconds=hang_threshold_seconds)


def _fmt_num(val: int) -> str:
    return f"{val:,}".replace(",", " ")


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


def format_daily_report_de(report: DailyReport) -> str:
    """Render ``DailyReport`` as a German human-readable summary."""
    lines: list[str] = ["=== Bot-Tagesbericht ==="]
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
    lines.extend(["", "--- Angriffe & Beute ---"])
    lines.append(
        f"  Angriffe: {a.total} gesamt | {a.done} fertig | "
        f"{a.aborted} abgebrochen | {a.without_home} ohne Heimkehr"
    )
    lt = report.looted_resources
    lines.append(
        f"  Erbeutet (aus Lager-Differenzen): {_fmt_num(lt['gold'])} Gold | "
        f"{_fmt_num(lt['elixir'])} Elixier | {_fmt_num(lt['dark_elixir'])} Dunkles Elixier"
    )
    if any(report.unexplained_drops.values()):
        dr = report.unexplained_drops
        lines.append(
            f"  Sonstige Lager-Rückgänge (kein Kauf): {_fmt_num(dr['gold'])} Gold | "
            f"{_fmt_num(dr['elixir'])} Elixier | {_fmt_num(dr['dark_elixir'])} Dunkles Elixier"
        )

    u = report.upgrades
    lines.extend(["", "--- Upgrades ---"])
    lines.append(
        f"  Mauern: {u.wall_done} erledigt, {u.wall_skipped} übersprungen | "
        f"Kosten: {_fmt_num(u.wall_spent['gold'])} Gold, {_fmt_num(u.wall_spent['elixir'])} Elixier"
    )
    lines.append(
        f"  Menü: {u.menu_done} bezahlt | Kosten: {_fmt_num(u.menu_spent['gold'])} Gold, "
        f"{_fmt_num(u.menu_spent['elixir'])} Elixier, {_fmt_num(u.menu_spent['dark_elixir'])} DE"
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

    lines.extend(
        ["", f"--- Inaktivität > 15 Min / Hinweis auf Hänger ({len(report.idle_gaps)}) ---"]
    )
    if not report.idle_gaps:
        lines.append("  Keine Pausen länger als 15 Minuten.")
    else:
        lines.extend(
            f"  - {g.start.strftime('%H:%M:%S')} -> {g.end.strftime('%H:%M:%S')} "
            f"({_fmt_runtime(g.duration_seconds)} ohne Aktion)"
            for g in report.idle_gaps
        )

    if report.unknown_events:
        lines.extend(["", "--- Unbekannte Events ---"])
        lines.extend(f"  - {ev}: {cnt}×" for ev, cnt in report.unknown_events.items())

    return "\n".join(lines)
