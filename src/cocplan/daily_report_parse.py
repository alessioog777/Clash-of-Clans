"""Log file discovery, parsing, filtering, and aggregation for cocbot logs."""

import re
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from pathlib import Path

from cocplan._daily_report_purchases import PurchaseState, handle_purchase_event
from cocplan.daily_report_models import (
    DEFAULT_HANG_THRESHOLD_SECONDS,
    DEFAULT_LOG_PATH,
    KNOWN_EVENTS,
    RESOURCES,
    AttackResultStats,
    AttackSummary,
    DailyReport,
    DisconnectIncident,
    EscalationRecord,
    IdleGap,
    LogEntry,
    RecoveryRecord,
    ScoutSummary,
    UpgradeSummary,
    WindowSessionSummary,
)

__all__ = [
    "analyze_by_day",
    "analyze_log_entries",
    "analyze_log_lines",
    "discover_log_files",
    "filter_entries",
    "iter_log_entries",
    "parse_datetime_bound",
    "parse_kv_fields",
    "parse_log_line",
]

_TS_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,6})?)\s+(?P<rest>.*)$"
)
_LOG_HEADER_RE = re.compile(
    r"^(?P<level>DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+(?P<logger>[A-Za-z0-9_.-]+):\s*(?P<msg>.*)$"
)
_KV_RE = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)=(?:"([^"]*)"|\'([^\']*)\'|(\S+))')


def _parse_ts(raw_ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(raw_ts.strip().replace(",", "."))
    except ValueError:
        return None


def parse_datetime_bound(raw: str, *, end_of_day: bool = False) -> datetime:
    """Parse ``YYYY-MM-DD`` or ISO datetime for ``--date`` / ``--since`` / ``--until``."""
    text = raw.strip()
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        d = date.fromisoformat(text)
        if end_of_day:
            return datetime(d.year, d.month, d.day, 23, 59, 59, 999_999)
        return datetime(d.year, d.month, d.day)
    return datetime.fromisoformat(text.replace(",", "."))


def parse_kv_fields(message: str) -> dict[str, str]:
    """Extract ``key=value`` pairs (including single/double-quoted values) from ``message``."""
    return {
        m.group(1): (m.group(2) if m.group(2) is not None else (m.group(3) or m.group(4)))
        for m in _KV_RE.finditer(message)
    }


def parse_log_line(line: str, *, line_number: int = 1) -> LogEntry:
    """Parse one cocbot log line robustly (tolerating missing timestamps)."""
    raw = line.rstrip("\r\n")
    ts: datetime | None = None
    rest = raw.strip()
    if (m_ts := _TS_RE.match(rest)) is not None and (parsed := _parse_ts(m_ts.group("ts"))):
        ts, rest = parsed, m_ts.group("rest")
    m_hdr = _LOG_HEADER_RE.match(rest)
    if m_hdr:
        level, logger, msg = m_hdr.group("level"), m_hdr.group("logger"), m_hdr.group("msg")
    else:
        level, logger, msg = None, None, rest
    fields = parse_kv_fields(msg)
    return LogEntry(line_number, ts, level, logger, fields.get("event"), fields, raw)


def discover_log_files(path: str | Path = DEFAULT_LOG_PATH) -> list[Path]:
    """Return ``path`` and rotated siblings in chronological order (oldest first)."""
    base = Path(path)
    if not base.is_file():
        raise FileNotFoundError(f"Log file not found: {path}")
    prefix = f"{base.name}."
    rotated: list[tuple[int, Path]] = []
    for candidate in base.parent.iterdir():
        if candidate.is_file() and candidate.name.startswith(prefix):
            suffix = candidate.name[len(prefix) :]
            if suffix.isdigit():
                rotated.append((int(suffix), candidate))
    rotated.sort(key=lambda pair: -pair[0])
    return [p for _, p in rotated] + [base]


def iter_log_entries(paths: Iterable[Path]) -> Iterator[LogEntry]:
    """Yield parsed ``LogEntry`` records across one or more log files in order."""
    line_num = 0
    for path in paths:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for raw_line in handle:
                if raw_line.strip():
                    line_num += 1
                    yield parse_log_line(raw_line, line_number=line_num)


def filter_entries(
    entries: Iterable[LogEntry],
    *,
    day: str | None = None,
    since: str | datetime | None = None,
    until: str | datetime | None = None,
) -> list[LogEntry]:
    """Filter ``entries`` by calendar day (``YYYY-MM-DD``) and/or ``since``/``until`` bounds."""
    low = parse_datetime_bound(since, end_of_day=False) if isinstance(since, str) else since
    high = parse_datetime_bound(until, end_of_day=True) if isinstance(until, str) else until
    if day is not None:
        day_low = parse_datetime_bound(day, end_of_day=False)
        day_high = parse_datetime_bound(day, end_of_day=True)
        low = day_low if low is None else max(low, day_low)
        high = day_high if high is None else min(high, day_high)

    has_filter = low is not None or high is not None
    out: list[LogEntry] = []
    for entry in entries:
        if not has_filter:
            out.append(entry)
            continue
        if entry.timestamp is None:
            continue
        if low is not None and entry.timestamp < low:
            continue
        if high is not None and entry.timestamp > high:
            continue
        out.append(entry)
    return out


def _parse_int(val: str | None) -> int | None:
    if val is None or val in ("", "-", "?"):
        return None
    try:
        return int(val)
    except ValueError:
        return None


def _parse_float(val: str | None) -> float | None:
    if val is None or val in ("", "-", "?"):
        return None
    try:
        return float(val)
    except ValueError:
        return None


def _is_false_flag(val: str | None) -> bool:
    return val is not None and val.strip().lower() in ("false", "0", "no")


def _is_true_flag(val: str | None) -> bool:
    return val is not None and val.strip().lower() in ("true", "1", "yes")


def _within_seconds(t1: datetime | None, t2: datetime | None, limit: float) -> bool:
    return t1 is None or t2 is None or abs((t2 - t1).total_seconds()) <= limit


def analyze_log_entries(
    entries: Iterable[LogEntry],
    *,
    hang_threshold_seconds: float = DEFAULT_HANG_THRESHOLD_SECONDS,
) -> DailyReport:
    """Aggregate parsed ``LogEntry`` records into a ``DailyReport``."""
    if type(hang_threshold_seconds) not in (int, float) or float(hang_threshold_seconds) <= 0.0:
        raise ValueError(f"hang_threshold_seconds must be > 0, got {hang_threshold_seconds!r}")

    total_lines = lines_without_ts = atk_done = atk_aborted = atk_no_home = 0
    res_count = unknown_stars = pct_sum = pct_count = scout_seen = scout_acc = scout_rej = 0
    collect_passes = collect_taps = 0
    sess_locks = win_min_cnt = win_restored = win_stays_min = farm_bo_cnt = routine_int = 0
    locked_s = minimized_s = farm_bo_wait_s = 0.0
    lock_open_ts: datetime | None = None
    min_open_ts: datetime | None = None
    disc_open: tuple[datetime | None, datetime | None, int] | None = None
    first_ts: datetime | None = None
    last_ts: datetime | None = None
    last_atk_end: tuple[datetime | None, str] | None = None
    stars_dist = {0: 0, 1: 0, 2: 0, 3: 0}
    atk_loot = {r: 0 for r in RESOURCES}
    delta_loot = {r: 0 for r in RESOURCES}
    drops = {r: 0 for r in RESOURCES}
    wait_reasons: dict[str, int] = {}
    event_counts: dict[str, int] = {}
    unknown_events: dict[str, int] = {}
    idle_gaps: list[IdleGap] = []
    escalations: list[EscalationRecord] = []
    recoveries: list[RecoveryRecord] = []
    disc_incidents: list[DisconnectIncident] = []
    stuck_reasons: list[str] = []
    warnings_list: list[str] = []
    errors_list: list[str] = []
    pst = PurchaseState()

    for entry in entries:
        total_lines += 1
        if entry.timestamp is None:
            lines_without_ts += 1
        else:
            if first_ts is None:
                first_ts = entry.timestamp
            if last_ts is not None:
                gap = (entry.timestamp - last_ts).total_seconds()
                if gap > float(hang_threshold_seconds):
                    idle_gaps.append(IdleGap(last_ts, entry.timestamp, gap))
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

        f = entry.fields
        if ev == "resources":
            for res in RESOURCES:
                val = _parse_int(f.get(res))
                if val is None:
                    continue
                if res in pst.last_resources:
                    delta = val - (pst.last_resources[res] - pst.pending_spent[res])
                    if delta > 0:
                        delta_loot[res] += delta
                    elif delta < 0:
                        drops[res] += -delta
                pst.pending_spent[res] = 0
                pst.last_resources[res] = val

        elif ev == "attack_result":
            res_count += 1
            st = _parse_int(f.get("stars"))
            if st is not None and st in stars_dist:
                stars_dist[st] += 1
            else:
                unknown_stars += 1
            pct = _parse_int(f.get("percent"))
            if pct is not None:
                pct_sum += pct
                pct_count += 1
            for res in RESOURCES:
                val = _parse_int(f.get(res))
                if val is not None and val > 0:
                    atk_loot[res] += val

        elif ev in ("attack_end", "farm_attack_end"):
            status = f.get("status", "")
            paired = False
            if ev == "farm_attack_end":
                if last_atk_end is not None and last_atk_end[1] == status:
                    paired = _within_seconds(last_atk_end[0], entry.timestamp, 10.0)
                last_atk_end = None
            else:
                last_atk_end = (entry.timestamp, status)
            if not paired:
                atk_done += int(status == "done")
                atk_aborted += int(status != "done")
                atk_no_home += int(_is_false_flag(f.get("home")))

        elif ev == "scout_enemy":
            scout_seen += 1
            scout_acc += int(_is_true_flag(f.get("accepted")))
            scout_rej += int(_is_false_flag(f.get("accepted")))

        elif ev in ("farm_wait", "upgrade_wait", "menu_wait"):
            why = f.get("why", "?")
            wait_reasons[why] = wait_reasons.get(why, 0) + 1

        elif ev == "screen":
            scr = f.get("screen", "")
            if scr == "disconnected":
                if disc_open is None:
                    disc_open = (entry.timestamp, entry.timestamp, 1)
                else:
                    disc_open = (disc_open[0], entry.timestamp or disc_open[1], disc_open[2] + 1)
            elif disc_open is not None:
                start_d, last_d, ticks = disc_open
                end_d = entry.timestamp or last_d
                dur = max(0.0, (end_d - start_d).total_seconds()) if (start_d and end_d) else 0.0
                disc_incidents.append(DisconnectIncident(start_d, end_d, dur, ticks))
                disc_open = None

        elif ev == "escalation":
            escalations.append(
                EscalationRecord(
                    entry.timestamp,
                    f.get("symptom", "?"),
                    f.get("action", "?"),
                    _parse_float(f.get("duration_s")),
                    f.get("game_restarts"),
                    f.get("emulator_restarts"),
                )
            )

        elif ev == "recovered":
            recoveries.append(
                RecoveryRecord(entry.timestamp, f.get("action", "?"), _parse_float(f.get("took_s")))
            )

        elif ev == "upgrade_stuck":
            stuck_reasons.append(f.get("why", entry.raw))

        elif ev == "collect_pass":
            collect_passes += 1
            collect_taps += _parse_int(f.get("taps")) or 0

        elif ev in ("upgrade_paid", "upgrade_end", "menu_paid", "menu_end"):
            handle_purchase_event(ev, entry, pst)

        elif ev == "session_locked":
            sess_locks += 1
            lock_open_ts = entry.timestamp

        elif ev == "session_unlocked":
            dur_val = _parse_float(f.get("locked_s"))
            if dur_val is None and lock_open_ts and entry.timestamp:
                dur_val = max(0.0, (entry.timestamp - lock_open_ts).total_seconds())
            if sess_locks == 0:
                sess_locks = 1
            locked_s += max(0.0, dur_val or 0.0)
            lock_open_ts = None

        elif ev == "window_minimized":
            win_min_cnt += 1
            min_open_ts = entry.timestamp

        elif ev == "window_unminimized":
            dur_val = _parse_float(f.get("minimized_s"))
            if dur_val is None and min_open_ts and entry.timestamp:
                dur_val = max(0.0, (entry.timestamp - min_open_ts).total_seconds())
            if win_min_cnt == 0:
                win_min_cnt = 1
            minimized_s += max(0.0, dur_val or 0.0)
            min_open_ts = None

        elif ev == "window_restored":
            win_restored += 1

        elif ev == "window_stays_minimized":
            win_stays_min += 1

        elif ev == "farm_backoff":
            farm_bo_cnt += 1
            farm_bo_wait_s += max(0.0, _parse_float(f.get("wait_s")) or 0.0)

        elif ev == "routine_interrupted":
            routine_int += 1

    # Close trailing open disconnect incident at last disconnected tick.
    if disc_open is not None:
        start_d, end_d, ticks = disc_open
        dur = max(0.0, (end_d - start_d).total_seconds()) if (start_d and end_d) else 0.0
        disc_incidents.append(DisconnectIncident(start_d, end_d, dur, ticks))

    runtime = (
        None if (first_ts is None or last_ts is None) else (last_ts - first_ts).total_seconds()
    )
    gap_sum = sum(g.duration_seconds for g in idle_gaps)
    active_s = None if runtime is None else max(0.0, runtime - gap_sum)
    total_h = (runtime / 3_600.0) if (runtime is not None and runtime > 0.0) else 0.0
    active_h = (active_s / 3_600.0) if (active_s is not None and active_s > 0.0) else 0.0
    avg_loot = {r: (atk_loot[r] / res_count if res_count > 0 else 0.0) for r in RESOURCES}
    loot_per_h = {r: (atk_loot[r] / total_h if total_h > 0.0 else 0.0) for r in RESOURCES}
    active_lph = {r: (atk_loot[r] / active_h if active_h > 0.0 else 0.0) for r in RESOURCES}

    return DailyReport(
        total_lines=total_lines,
        lines_without_timestamp=lines_without_ts,
        start_time=first_ts,
        end_time=last_ts,
        runtime_seconds=runtime,
        active_seconds=active_s,
        attacks=AttackSummary(atk_done + atk_aborted, atk_done, atk_aborted, atk_no_home),
        attack_results=AttackResultStats(
            count=res_count,
            stars_distribution=stars_dist,
            unknown_stars=unknown_stars,
            avg_percent=(pct_sum / pct_count if pct_count > 0 else None),
            percent_count=pct_count,
            total_loot=atk_loot,
            avg_loot=avg_loot,
            loot_per_hour=loot_per_h,
            active_loot_per_hour=active_lph,
        ),
        looted_resources=delta_loot,
        unexplained_drops=drops,
        scouting=ScoutSummary(scout_seen, scout_acc, scout_rej),
        upgrades=UpgradeSummary(
            wall_done=pst.wall_done,
            wall_skipped=pst.wall_skipped,
            wall_spent=pst.wall_spent,
            menu_done=pst.menu_done,
            menu_spent=pst.menu_spent,
            total_spent={r: pst.wall_spent[r] + pst.menu_spent[r] for r in RESOURCES},
            purchases=tuple(pst.purchases),
        ),
        collect_passes=collect_passes,
        collect_taps=collect_taps,
        escalations=tuple(escalations),
        recoveries=tuple(recoveries),
        disconnect_reloads=len(disc_incidents),
        disconnect_incidents=tuple(disc_incidents),
        window_session=WindowSessionSummary(
            session_locks=sess_locks,
            locked_seconds=locked_s,
            window_minimized_count=win_min_cnt,
            minimized_seconds=minimized_s,
            window_restored_count=win_restored,
            window_stays_minimized_count=win_stays_min,
            farm_backoff_count=farm_bo_cnt,
            farm_backoff_wait_seconds=farm_bo_wait_s,
            routine_interrupted_count=routine_int,
        ),
        upgrade_stuck_reasons=tuple(stuck_reasons),
        wait_reasons=dict(sorted(wait_reasons.items(), key=lambda kv: (-kv[1], kv[0]))),
        warnings=tuple(warnings_list),
        errors=tuple(errors_list),
        idle_gaps=tuple(idle_gaps),
        event_counts=dict(sorted(event_counts.items())),
        unknown_events=dict(sorted(unknown_events.items())),
    )


def analyze_log_lines(
    lines: Iterable[str],
    *,
    hang_threshold_seconds: float = DEFAULT_HANG_THRESHOLD_SECONDS,
) -> DailyReport:
    """Analyze raw log lines into a single ``DailyReport``."""
    entries = (
        parse_log_line(raw, line_number=i) for i, raw in enumerate(lines, start=1) if raw.strip()
    )
    return analyze_log_entries(entries, hang_threshold_seconds=hang_threshold_seconds)


def analyze_by_day(
    entries: Iterable[LogEntry],
    *,
    hang_threshold_seconds: float = DEFAULT_HANG_THRESHOLD_SECONDS,
) -> dict[str, DailyReport]:
    """Group timestamped log entries by calendar day (``YYYY-MM-DD``) and analyze each day."""
    grouped: dict[str, list[LogEntry]] = {}
    for entry in entries:
        key = entry.timestamp.strftime("%Y-%m-%d") if entry.timestamp else "ohne_datum"
        grouped.setdefault(key, []).append(entry)
    return {
        day: analyze_log_entries(day_entries, hang_threshold_seconds=hang_threshold_seconds)
        for day, day_entries in sorted(grouped.items())
    }
