"""Facade for cocbot daily log reports (rotation discovery, filtering, text/JSON output)."""

from datetime import datetime
from pathlib import Path

from cocplan.daily_report_models import (
    DEFAULT_HANG_THRESHOLD_SECONDS,
    DEFAULT_LOG_PATH,
    KNOWN_EVENTS,
    AttackResultStats,
    AttackSummary,
    DailyReport,
    DisconnectIncident,
    EscalationRecord,
    GameRestartRecord,
    IdleGap,
    LogEntry,
    MagicItemStats,
    PurchaseRecord,
    RecoveryRecord,
    ScoutSummary,
    UpgradeSummary,
    WindowSessionSummary,
)
from cocplan.daily_report_parse import (
    analyze_by_day,
    analyze_log_entries,
    analyze_log_lines,
    discover_log_files,
    filter_entries,
    iter_log_entries,
    parse_datetime_bound,
    parse_kv_fields,
    parse_log_line,
)
from cocplan.daily_report_render import format_daily_report_de, format_multi_day_report_de

__all__ = [
    "DEFAULT_HANG_THRESHOLD_SECONDS",
    "DEFAULT_LOG_PATH",
    "KNOWN_EVENTS",
    "AttackResultStats",
    "AttackSummary",
    "DailyReport",
    "DisconnectIncident",
    "EscalationRecord",
    "GameRestartRecord",
    "IdleGap",
    "LogEntry",
    "MagicItemStats",
    "PurchaseRecord",
    "RecoveryRecord",
    "ScoutSummary",
    "UpgradeSummary",
    "WindowSessionSummary",
    "analyze_by_day",
    "analyze_log_entries",
    "analyze_log_lines",
    "discover_log_files",
    "filter_entries",
    "format_daily_report_de",
    "format_multi_day_report_de",
    "iter_log_entries",
    "parse_datetime_bound",
    "parse_kv_fields",
    "parse_log_line",
    "report_by_day_from_logs",
    "report_from_file",
    "report_from_logs",
]


def report_from_file(
    path: str | Path = DEFAULT_LOG_PATH,
    *,
    include_rotated: bool = True,
    day: str | None = None,
    since: str | datetime | None = None,
    until: str | datetime | None = None,
    hang_threshold_seconds: float = DEFAULT_HANG_THRESHOLD_SECONDS,
) -> DailyReport:
    """Load ``path`` (with rotated siblings by default), filter, and build a ``DailyReport``."""
    files = discover_log_files(path) if include_rotated else [Path(path)]
    if not include_rotated and not files[0].is_file():
        raise FileNotFoundError(f"Log file not found: {path}")
    entries = filter_entries(iter_log_entries(files), day=day, since=since, until=until)
    return analyze_log_entries(entries, hang_threshold_seconds=hang_threshold_seconds)


def report_from_logs(
    path: str | Path = DEFAULT_LOG_PATH,
    *,
    day: str | None = None,
    since: str | datetime | None = None,
    until: str | datetime | None = None,
    hang_threshold_seconds: float = DEFAULT_HANG_THRESHOLD_SECONDS,
) -> DailyReport:
    """Alias for ``report_from_file(..., include_rotated=True)`` reading rotated logs in order."""
    return report_from_file(
        path,
        include_rotated=True,
        day=day,
        since=since,
        until=until,
        hang_threshold_seconds=hang_threshold_seconds,
    )


def report_by_day_from_logs(
    path: str | Path = DEFAULT_LOG_PATH,
    *,
    since: str | datetime | None = None,
    until: str | datetime | None = None,
    hang_threshold_seconds: float = DEFAULT_HANG_THRESHOLD_SECONDS,
) -> dict[str, DailyReport]:
    """Load rotated logs in chronological order and return one ``DailyReport`` per calendar day."""
    files = discover_log_files(path)
    entries = filter_entries(iter_log_entries(files), since=since, until=until)
    return analyze_by_day(entries, hang_threshold_seconds=hang_threshold_seconds)
