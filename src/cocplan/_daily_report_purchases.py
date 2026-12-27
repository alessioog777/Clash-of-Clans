"""Internal purchase, magic-item, restart, and window/session accumulators for daily reports."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from cocplan.daily_report_models import (
    RESOURCES,
    GameRestartRecord,
    LogEntry,
    MagicItemStats,
    PurchaseRecord,
    WindowSessionSummary,
)

__all__ = [
    "ExtraEventState",
    "PurchaseState",
    "handle_extra_event",
    "handle_purchase_event",
]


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


def _within_seconds(t1: datetime | None, t2: datetime | None, limit: float) -> bool:
    return t1 is None or t2 is None or abs((t2 - t1).total_seconds()) <= limit


def _is_wall_target(fields: Mapping[str, str]) -> bool:
    if fields.get("wall"):
        return True
    for key in ("item", "target", "name", "kind"):
        raw = fields.get(key)
        if raw:
            low = raw.strip().lower()
            if low in ("wall", "walls", "mauer", "mauern") or low.startswith("wall"):
                return True
    return False


@dataclass
class PurchaseState:
    """Mutable purchase and balance-tracking state during a log scan."""

    wall_done: int = 0
    wall_skipped: int = 0
    wall_skip_reasons: dict[str, int] = field(default_factory=dict)
    menu_done: int = 0
    wall_spent: dict[str, int] = field(default_factory=lambda: {r: 0 for r in RESOURCES})
    menu_spent: dict[str, int] = field(default_factory=lambda: {r: 0 for r in RESOURCES})
    pending_spent: dict[str, int] = field(default_factory=lambda: {r: 0 for r in RESOURCES})
    last_resources: dict[str, int] = field(default_factory=dict)
    purchases: list[PurchaseRecord] = field(default_factory=list)
    last_paid_wall: tuple[datetime | None, int] | None = None
    last_menu_paid: tuple[datetime | None, int, str | None, bool] | None = None


def handle_purchase_event(ev: str, entry: LogEntry, st: PurchaseState) -> None:
    """Update ``st`` for ``upgrade_paid``, ``upgrade_end``, ``menu_paid``, or ``menu_end``."""
    f = entry.fields
    if ev == "upgrade_paid":
        price = _parse_int(f.get("price")) or _parse_int(f.get("spent")) or 0
        res = (
            f.get("resource")
            if f.get("resource") in RESOURCES
            else next((r for r in RESOURCES if r in f), None)
        )
        st.wall_done += 1
        if res in st.wall_spent and price > 0:
            st.wall_spent[res] += price
        if res in RESOURCES and (after := _parse_int(f.get(res))) is not None:
            st.last_resources[res] = after
            st.pending_spent[res] = 0
        elif res in st.pending_spent and price > 0:
            st.pending_spent[res] += price
        st.purchases.append(PurchaseRecord(entry.timestamp, "wall", f.get("wall"), res, price))
        st.last_paid_wall = (entry.timestamp, price)
    elif ev == "upgrade_end":
        status = f.get("status", "")
        res = f.get("resource", "")
        spent = _parse_int(f.get("spent"))
        if spent is None:
            spent = _parse_int(f.get("price")) or 0
        if status == "done":
            already = (
                st.last_paid_wall is not None
                and st.last_paid_wall[1] == spent
                and _within_seconds(st.last_paid_wall[0], entry.timestamp, 15.0)
            )
            st.last_paid_wall = None
            if not already:
                st.wall_done += 1
                if res in st.wall_spent and spent > 0:
                    st.wall_spent[res] += spent
                    st.pending_spent[res] += spent
                st.purchases.append(
                    PurchaseRecord(entry.timestamp, "wall", f.get("wall"), res or None, spent)
                )
        elif status == "skipped":
            st.wall_skipped += 1
            reason = (f.get("reason") or f.get("why") or "?").strip()
            st.wall_skip_reasons[reason] = st.wall_skip_reasons.get(reason, 0) + 1
    elif ev == "menu_paid":
        is_wall = _is_wall_target(f)
        target_bucket = st.wall_spent if is_wall else st.menu_spent
        if is_wall:
            st.wall_done += 1
        else:
            st.menu_done += 1
        price = _parse_int(f.get("spent")) or _parse_int(f.get("price"))
        res = f.get("resource") if f.get("resource") in RESOURCES else None
        if res is None:
            res = next((r for r in RESOURCES if r in f), None)
        cost = 0
        if res in target_bucket and price is not None and price > 0:
            target_bucket[res] += price
            cost = price
            if (after := _parse_int(f.get(res))) is not None:
                st.last_resources[res] = after
                st.pending_spent[res] = 0
            else:
                st.pending_spent[res] += price
        else:
            for r in RESOURCES:
                after = _parse_int(f.get(r))
                if after is None:
                    continue
                if r in st.last_resources and after < st.last_resources[r]:
                    cost = st.last_resources[r] - after
                    target_bucket[r] += cost
                    res = r
                st.last_resources[r] = after
                st.pending_spent[r] = 0
        item_lbl = f.get("item") or f.get("target") or f.get("wall")
        kind = "wall" if is_wall else "menu"
        st.purchases.append(PurchaseRecord(entry.timestamp, kind, item_lbl, res, cost))
        st.last_menu_paid = (entry.timestamp, cost, res, is_wall)
    elif ev == "menu_end" and f.get("status") == "done":
        spent = _parse_int(f.get("spent")) or _parse_int(f.get("price")) or 0
        item = f.get("item") or f.get("target") or f.get("wall")
        res = f.get("resource") if f.get("resource") in RESOURCES else None
        is_wall = _is_wall_target(f)
        paired = (
            st.last_menu_paid is not None
            and st.last_menu_paid[1] == spent
            and _within_seconds(st.last_menu_paid[0], entry.timestamp, 15.0)
        )
        if paired and st.purchases:
            prev_ts, prev_cost, prev_res, prev_wall = st.last_menu_paid  # type: ignore[misc]
            eff_res = res or prev_res
            if is_wall and not prev_wall:
                # Reclassify paired menu_paid as a wall upgrade now that menu_end names it.
                st.menu_done = max(0, st.menu_done - 1)
                if eff_res in st.menu_spent and prev_cost > 0:
                    st.menu_spent[eff_res] = max(0, st.menu_spent[eff_res] - prev_cost)
                st.wall_done += 1
                if eff_res in st.wall_spent and prev_cost > 0:
                    st.wall_spent[eff_res] += prev_cost
            prev_p = st.purchases[-1]
            new_kind = "wall" if (is_wall or prev_wall) else "menu"
            st.purchases[-1] = PurchaseRecord(
                prev_p.timestamp, new_kind, item or prev_p.item, eff_res or prev_p.resource, spent
            )
        else:
            if is_wall:
                st.wall_done += 1
                if res in st.wall_spent and spent > 0:
                    st.wall_spent[res] += spent
                    st.pending_spent[res] += spent
            else:
                st.menu_done += 1
                if res in st.menu_spent and spent > 0:
                    st.menu_spent[res] += spent
                    st.pending_spent[res] += spent
            st.purchases.append(
                PurchaseRecord(entry.timestamp, "wall" if is_wall else "menu", item, res, spent)
            )
        st.last_menu_paid = None


@dataclass
class ExtraEventState:
    """Accumulator for window/session, magic-item, and game-restart events."""

    sess_locks: int = 0
    locked_s: float = 0.0
    lock_open_ts: datetime | None = None
    win_min_cnt: int = 0
    minimized_s: float = 0.0
    min_open_ts: datetime | None = None
    win_restored: int = 0
    win_stays_min: int = 0
    farm_bo_cnt: int = 0
    farm_bo_wait_s: float = 0.0
    routine_int: int = 0
    item_counts: dict[str, list[int]] = field(default_factory=dict)
    item_other_statuses: dict[str, dict[str, int]] = field(default_factory=dict)
    game_restarts: list[GameRestartRecord] = field(default_factory=list)

    def window_summary(self) -> WindowSessionSummary:
        return WindowSessionSummary(
            session_locks=self.sess_locks,
            locked_seconds=self.locked_s,
            window_minimized_count=self.win_min_cnt,
            minimized_seconds=self.minimized_s,
            window_restored_count=self.win_restored,
            window_stays_minimized_count=self.win_stays_min,
            farm_backoff_count=self.farm_bo_cnt,
            farm_backoff_wait_seconds=self.farm_bo_wait_s,
            routine_interrupted_count=self.routine_int,
        )

    def magic_item_stats(self) -> tuple[MagicItemStats, ...]:
        return tuple(
            MagicItemStats(
                item=k,
                used=v[0],
                unknown=v[1],
                nothing=v[2],
                other=v[3],
                other_statuses=dict(
                    sorted(
                        self.item_other_statuses.get(k, {}).items(),
                        key=lambda kv: (-kv[1], kv[0]),
                    )
                ),
            )
            for k, v in sorted(self.item_counts.items())
        )


def handle_extra_event(ev: str, entry: LogEntry, st: ExtraEventState) -> None:
    """Process window/session, ``items_result``, and ``game_restart`` events."""
    f = entry.fields
    if ev == "session_locked":
        st.sess_locks += 1
        st.lock_open_ts = entry.timestamp
    elif ev == "session_unlocked":
        dur = _parse_float(f.get("locked_s"))
        if dur is None and st.lock_open_ts and entry.timestamp:
            dur = max(0.0, (entry.timestamp - st.lock_open_ts).total_seconds())
        if st.sess_locks == 0:
            st.sess_locks = 1
        st.locked_s += max(0.0, dur or 0.0)
        st.lock_open_ts = None
    elif ev == "window_minimized":
        st.win_min_cnt += 1
        st.min_open_ts = entry.timestamp
    elif ev == "window_unminimized":
        dur = _parse_float(f.get("minimized_s"))
        if dur is None and st.min_open_ts and entry.timestamp:
            dur = max(0.0, (entry.timestamp - st.min_open_ts).total_seconds())
        if st.win_min_cnt == 0:
            st.win_min_cnt = 1
        st.minimized_s += max(0.0, dur or 0.0)
        st.min_open_ts = None
    elif ev == "window_restored":
        st.win_restored += 1
    elif ev == "window_stays_minimized":
        st.win_stays_min += 1
    elif ev == "farm_backoff":
        st.farm_bo_cnt += 1
        st.farm_bo_wait_s += max(0.0, _parse_float(f.get("wait_s")) or 0.0)
    elif ev == "routine_interrupted":
        st.routine_int += 1
    elif ev == "items_result":
        what = (f.get("what") or "?").strip()
        status = (f.get("status") or "unknown").strip().lower()
        bucket = st.item_counts.setdefault(what, [0, 0, 0, 0])
        if status == "used":
            bucket[0] += 1
        elif status == "unknown":
            bucket[1] += 1
        elif status == "nothing":
            bucket[2] += 1
        else:
            bucket[3] += 1
            st_map = st.item_other_statuses.setdefault(what, {})
            st_map[status] = st_map.get(status, 0) + 1
    elif ev == "game_restart":
        st.game_restarts.append(
            GameRestartRecord(
                timestamp=entry.timestamp,
                why=f.get("why") or f.get("reason") or "?",
                screen=f.get("screen"),
                restarts=f.get("restarts"),
            )
        )
