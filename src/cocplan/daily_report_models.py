"""Data models and complete known-event catalog for cocbot daily log reports."""

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

__all__ = [
    "DEFAULT_HANG_THRESHOLD_SECONDS",
    "DEFAULT_LOG_PATH",
    "KNOWN_EVENTS",
    "RESOURCES",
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
]

DEFAULT_HANG_THRESHOLD_SECONDS = 15 * 60
DEFAULT_LOG_PATH = Path("logs/cocbot.log")
RESOURCES: tuple[str, str, str] = ("gold", "elixir", "dark_elixir")

# Complete catalog of known cocbot log events (live logs + menu events + open bot PRs).
KNOWN_EVENTS: frozenset[str] = frozenset(
    {
        "army_end",
        "army_heroes",
        "army_wait",
        "attack_bar",
        "attack_commit",
        "attack_end",
        "attack_next_edge",
        "attack_no_effect",
        "attack_plan_chosen",
        "attack_plan_stopped",
        "attack_point_blocked",
        "attack_result",
        "attack_start",
        "attack_step_ended",
        "attack_step_skipped",
        "attack_tap",
        "attack_tap_withheld",
        "attack_waiting",
        "attack_zoom_view",
        "attack_zoomed_out",
        "collect_pass",
        "collect_tap",
        "counters_reset",
        "dialog_tap",
        "dry_tap",
        "dry_wheel",
        "escalation",
        "farm_attack",
        "farm_attack_end",
        "farm_backoff",
        "farm_home",
        "farm_stopped",
        "farm_wait",
        "game_restart",
        "hud_zoom_out",
        "items_dump",
        "items_log",
        "items_result",
        "items_rule",
        "items_stopped",
        "items_tap",
        "items_would_use",
        "menu_back_retry",
        "menu_call",
        "menu_confirmed",
        "menu_decision",
        "menu_end",
        "menu_listing",
        "menu_page_refused",
        "menu_paid",
        "menu_stopped",
        "menu_swipe",
        "menu_tap",
        "menu_wait",
        "recovered",
        "resources",
        "routine_interrupted",
        "scout_end",
        "scout_enemy",
        "scout_start",
        "scout_tap",
        "scout_tap_ignored",
        "scout_would_tap",
        "screen",
        "session_locked",
        "session_unlocked",
        "start",
        "stop",
        "system_dialog",
        "unknown_check_disabled",
        "unknown_dump",
        "upgrade_bar_button",
        "upgrade_call",
        "upgrade_capture",
        "upgrade_confirm_icon_missing",
        "upgrade_decision",
        "upgrade_deselect_skipped",
        "upgrade_end",
        "upgrade_idle_backoff",
        "upgrade_maxed_backoff",
        "upgrade_no_button",
        "upgrade_paid",
        "upgrade_stopped",
        "upgrade_stuck",
        "upgrade_tap",
        "upgrade_tap_withheld",
        "upgrade_view_kept",
        "upgrade_wait",
        "upgrade_wall_level",
        "upgrade_wall_maxed",
        "upgrade_wheel",
        "upgrade_would_tap",
        "upgrade_would_wheel",
        "upgrade_zoomed_out",
        "window_minimized",
        "window_restored",
        "window_stays_minimized",
        "window_unminimized",
    }
)


def _iso(dt: datetime | None) -> str | None:
    return None if dt is None else dt.isoformat(sep=" ", timespec="seconds")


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


@dataclass(frozen=True, slots=True)
class AttackSummary:
    """Aggregated attack end counts."""

    total: int
    done: int
    aborted: int
    without_home: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class AttackResultStats:
    """Primary loot and star statistics parsed directly from ``event=attack_result``."""

    count: int
    stars_distribution: dict[int, int]
    unknown_stars: int
    avg_percent: float | None
    percent_count: int
    total_loot: dict[str, int]
    avg_loot: dict[str, float]
    loot_per_hour: dict[str, float]
    active_loot_per_hour: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        stars_out = {str(k): v for k, v in sorted(self.stars_distribution.items())}
        stars_out["?"] = self.unknown_stars
        return {
            "count": self.count,
            "stars_distribution": stars_out,
            "unknown_stars": self.unknown_stars,
            "avg_percent": None if self.avg_percent is None else round(self.avg_percent, 1),
            "percent_count": self.percent_count,
            "total_loot": dict(self.total_loot),
            "avg_loot": {k: round(v, 1) for k, v in self.avg_loot.items()},
            "loot_per_hour": {k: round(v, 1) for k, v in self.loot_per_hour.items()},
            "active_loot_per_hour": {k: round(v, 1) for k, v in self.active_loot_per_hour.items()},
        }


@dataclass(frozen=True, slots=True)
class ScoutSummary:
    """Aggregated ``event=scout_enemy`` statistics."""

    seen: int
    accepted: int
    rejected: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class DisconnectIncident:
    """One contiguous ``screen=disconnected`` outage from first tick until next non-disconnected."""

    start: datetime | None
    end: datetime | None
    duration_seconds: float
    tick_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": _iso(self.start),
            "end": _iso(self.end),
            "duration_seconds": round(self.duration_seconds, 1),
            "tick_count": self.tick_count,
        }


@dataclass(frozen=True, slots=True)
class WindowSessionSummary:
    """Aggregated window minimize/restore, OS session lock, and farm backoff metrics."""

    session_locks: int
    locked_seconds: float
    window_minimized_count: int
    minimized_seconds: float
    window_restored_count: int
    window_stays_minimized_count: int
    farm_backoff_count: int
    farm_backoff_wait_seconds: float
    routine_interrupted_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_locks": self.session_locks,
            "locked_seconds": round(self.locked_seconds, 1),
            "window_minimized_count": self.window_minimized_count,
            "minimized_seconds": round(self.minimized_seconds, 1),
            "window_restored_count": self.window_restored_count,
            "window_stays_minimized_count": self.window_stays_minimized_count,
            "farm_backoff_count": self.farm_backoff_count,
            "farm_backoff_wait_seconds": round(self.farm_backoff_wait_seconds, 1),
            "routine_interrupted_count": self.routine_interrupted_count,
        }


@dataclass(frozen=True, slots=True)
class EscalationRecord:
    """One ``event=escalation`` occurrence."""

    timestamp: datetime | None
    symptom: str
    action: str
    duration_s: float | None
    game_restarts: str | None
    emulator_restarts: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": _iso(self.timestamp),
            "symptom": self.symptom,
            "action": self.action,
            "duration_s": self.duration_s,
            "game_restarts": self.game_restarts,
            "emulator_restarts": self.emulator_restarts,
        }


@dataclass(frozen=True, slots=True)
class RecoveryRecord:
    """One ``event=recovered`` occurrence."""

    timestamp: datetime | None
    action: str
    took_s: float | None

    def to_dict(self) -> dict[str, Any]:
        return {"timestamp": _iso(self.timestamp), "action": self.action, "took_s": self.took_s}


@dataclass(frozen=True, slots=True)
class GameRestartRecord:
    """One ``event=game_restart`` occurrence."""

    timestamp: datetime | None
    why: str
    screen: str | None
    restarts: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": _iso(self.timestamp),
            "why": self.why,
            "screen": self.screen,
            "restarts": self.restarts,
        }


@dataclass(frozen=True, slots=True)
class MagicItemStats:
    """Aggregated ``event=items_result`` outcome counts for one magic item."""

    item: str
    used: int
    unknown: int
    nothing: int
    other: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "item": self.item,
            "used": self.used,
            "unknown": self.unknown,
            "nothing": self.nothing,
            "other": self.other,
        }


@dataclass(frozen=True, slots=True)
class PurchaseRecord:
    """One recorded wall or menu upgrade purchase."""

    timestamp: datetime | None
    kind: str
    item: str | None
    resource: str | None
    price: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": _iso(self.timestamp),
            "kind": self.kind,
            "item": self.item,
            "resource": self.resource,
            "price": self.price,
        }


@dataclass(frozen=True, slots=True)
class UpgradeSummary:
    """Aggregated wall and builder-menu upgrade counts and costs."""

    wall_done: int
    wall_skipped: int
    wall_spent: dict[str, int]
    menu_done: int
    menu_spent: dict[str, int]
    total_spent: dict[str, int]
    purchases: tuple[PurchaseRecord, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "wall_done": self.wall_done,
            "wall_skipped": self.wall_skipped,
            "wall_spent": dict(self.wall_spent),
            "menu_done": self.menu_done,
            "menu_spent": dict(self.menu_spent),
            "total_spent": dict(self.total_spent),
            "purchases": [p.to_dict() for p in self.purchases],
        }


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
    """Complete structured summary of a cocbot log run or calendar day."""

    total_lines: int
    lines_without_timestamp: int
    start_time: datetime | None
    end_time: datetime | None
    runtime_seconds: float | None
    active_seconds: float | None
    attacks: AttackSummary
    attack_results: AttackResultStats
    looted_resources: dict[str, int]
    unexplained_drops: dict[str, int]
    scouting: ScoutSummary
    upgrades: UpgradeSummary
    collect_passes: int
    collect_taps: int
    escalations: tuple[EscalationRecord, ...]
    recoveries: tuple[RecoveryRecord, ...]
    disconnect_reloads: int
    disconnect_incidents: tuple[DisconnectIncident, ...]
    window_session: WindowSessionSummary
    upgrade_stuck_reasons: tuple[str, ...]
    wait_reasons: dict[str, int]
    warnings: tuple[str, ...]
    errors: tuple[str, ...]
    idle_gaps: tuple[IdleGap, ...]
    event_counts: dict[str, int]
    unknown_events: dict[str, int]
    magic_items: tuple[MagicItemStats, ...] = ()
    game_restarts: tuple[GameRestartRecord, ...] = ()

    def effective_loot_per_hour(self, *, active: bool = False) -> dict[str, float]:
        """Return ``attack_result`` loot/h (active or total), else storage-delta loot/h."""
        if self.attack_results.count > 0:
            src = (
                self.attack_results.active_loot_per_hour
                if active
                else self.attack_results.loot_per_hour
            )
            return dict(src)
        secs = self.active_seconds if active else self.runtime_seconds
        if secs is None or secs <= 0:
            secs = self.runtime_seconds
        if secs and secs > 0:
            hours = secs / 3_600.0
            return {r: round(self.looted_resources[r] / hours, 1) for r in RESOURCES}
        return {r: 0.0 for r in RESOURCES}

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_lines": self.total_lines,
            "lines_without_timestamp": self.lines_without_timestamp,
            "start_time": _iso(self.start_time),
            "end_time": _iso(self.end_time),
            "runtime_seconds": None
            if self.runtime_seconds is None
            else round(self.runtime_seconds, 1),
            "active_seconds": None
            if self.active_seconds is None
            else round(self.active_seconds, 1),
            "attacks": self.attacks.to_dict(),
            "attack_results": self.attack_results.to_dict(),
            "storage_delta_loot": dict(self.looted_resources),
            "looted_resources": dict(self.looted_resources),
            "unexplained_drops": dict(self.unexplained_drops),
            "scouting": self.scouting.to_dict(),
            "upgrades": self.upgrades.to_dict(),
            "collect_passes": self.collect_passes,
            "collect_taps": self.collect_taps,
            "escalations": [e.to_dict() for e in self.escalations],
            "recoveries": [r.to_dict() for r in self.recoveries],
            "disconnect_reloads": self.disconnect_reloads,
            "disconnect_incidents": [d.to_dict() for d in self.disconnect_incidents],
            "window_session": self.window_session.to_dict(),
            "upgrade_stuck_reasons": list(self.upgrade_stuck_reasons),
            "wait_reasons": dict(self.wait_reasons),
            "warnings_count": len(self.warnings),
            "warnings": list(self.warnings),
            "errors_count": len(self.errors),
            "errors": list(self.errors),
            "idle_gaps": [g.to_dict() for g in self.idle_gaps],
            "event_counts": dict(self.event_counts),
            "unknown_events": dict(self.unknown_events),
            "magic_items": [m.to_dict() for m in self.magic_items],
            "game_restarts": [g.to_dict() for g in self.game_restarts],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)
