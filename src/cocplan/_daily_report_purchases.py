"""Internal purchase-event accumulator for ``cocplan.daily_report_parse``."""

from dataclasses import dataclass, field
from datetime import datetime

from cocplan.daily_report_models import RESOURCES, LogEntry, PurchaseRecord

__all__ = ["PurchaseState", "handle_purchase_event"]


def _parse_int(val: str | None) -> int | None:
    if val is None or val in ("", "-", "?"):
        return None
    try:
        return int(val)
    except ValueError:
        return None


def _within_seconds(t1: datetime | None, t2: datetime | None, limit: float) -> bool:
    return t1 is None or t2 is None or abs((t2 - t1).total_seconds()) <= limit


@dataclass
class PurchaseState:
    """Mutable purchase and balance-tracking state during a log scan."""

    wall_done: int = 0
    wall_skipped: int = 0
    menu_done: int = 0
    wall_spent: dict[str, int] = field(default_factory=lambda: {r: 0 for r in RESOURCES})
    menu_spent: dict[str, int] = field(default_factory=lambda: {r: 0 for r in RESOURCES})
    pending_spent: dict[str, int] = field(default_factory=lambda: {r: 0 for r in RESOURCES})
    last_resources: dict[str, int] = field(default_factory=dict)
    purchases: list[PurchaseRecord] = field(default_factory=list)
    last_paid_wall: tuple[datetime | None, int] | None = None
    last_menu_paid: tuple[datetime | None, int, str | None] | None = None


def handle_purchase_event(ev: str, entry: LogEntry, st: PurchaseState) -> None:
    """Update ``st`` for ``upgrade_paid``, ``upgrade_end``, ``menu_paid``, or ``menu_end``."""
    f = entry.fields
    if ev == "upgrade_paid":
        price = _parse_int(f.get("price")) or 0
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
    elif ev == "menu_paid":
        st.menu_done += 1
        price = _parse_int(f.get("spent")) or _parse_int(f.get("price"))
        res = f.get("resource") if f.get("resource") in RESOURCES else None
        if res is None:
            res = next((r for r in RESOURCES if r in f), None)
        cost = 0
        if res in st.menu_spent and price is not None and price > 0:
            st.menu_spent[res] += price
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
                    st.menu_spent[r] += cost
                    res = r
                st.last_resources[r] = after
                st.pending_spent[r] = 0
        st.purchases.append(PurchaseRecord(entry.timestamp, "menu", f.get("item"), res, cost))
        st.last_menu_paid = (entry.timestamp, cost, res)
    elif ev == "menu_end" and f.get("status") == "done":
        spent = _parse_int(f.get("spent")) or _parse_int(f.get("price")) or 0
        item = f.get("item")
        res = f.get("resource") if f.get("resource") in RESOURCES else None
        paired = (
            st.last_menu_paid is not None
            and st.last_menu_paid[1] == spent
            and _within_seconds(st.last_menu_paid[0], entry.timestamp, 15.0)
        )
        if paired and st.purchases and st.purchases[-1].kind == "menu":
            prev_p = st.purchases[-1]
            st.purchases[-1] = PurchaseRecord(
                prev_p.timestamp, "menu", item or prev_p.item, res or prev_p.resource, spent
            )
        else:
            st.menu_done += 1
            if res in st.menu_spent and spent > 0:
                st.menu_spent[res] += spent
                st.pending_spent[res] += spent
            st.purchases.append(PurchaseRecord(entry.timestamp, "menu", item, res, spent))
        st.last_menu_paid = None
