"""The numbers of the statistics page: only what was read, None for everything else."""

from collections.abc import Sequence
from datetime import datetime, timedelta

from cocbot.app_events import RESOURCES, number
from cocbot.app_history import Battle, History
from cocbot.app_text import clock, day, duration, weekday

DAYS = 7
MAX_BATTLES = 60
# Loot per hour of a shorter time would say nothing.
MIN_ACTIVE_S = 1800.0


def _mean(values: Sequence[int]) -> float | None:
    return sum(values) / len(values) if values else None


def _shown_loot(loot: dict[str, int]) -> list[dict[str, str]]:
    return [
        {"key": key, "name": name, "value": number(loot[key])}
        for key, name in RESOURCES.items()
        if loot.get(key)
    ]


def _sum(battles: Sequence[Battle]) -> dict[str, int]:
    return {key: sum(b.loot.get(key, 0) for b in battles) for key in RESOURCES}


def _bars(battles: Sequence[Battle], starts: Sequence[tuple[datetime, str, str]]) -> (
    list[dict[str, object]]
):  # fmt: skip
    """One bar for each start; the last one goes on until now."""
    ends = [start for start, _label, _name in starts[1:]] + [datetime.max]
    bars: list[dict[str, object]] = []
    for (start, label, name), end in zip(starts, ends, strict=True):
        inside = [b for b in battles if start <= b.at < end]
        loot = _sum(inside)
        bars.append(
            {
                "label": label,
                "name": name,
                "attacks": len(inside),
                "loot": loot,
                "shown": {key: number(value) for key, value in loot.items()},
            }
        )
    return bars


def _range(
    history: History, since: datetime, starts: Sequence[tuple[datetime, str, str]]
) -> dict[str, object]:
    inside = [battle for battle in history.battles if battle.at >= since]
    home = [battle for battle in inside if not battle.night]
    stars = [battle.stars for battle in home if battle.stars is not None]
    percent = [battle.percent for battle in home if battle.percent is not None]
    first_day = since.date().isoformat()
    active = sum(seconds for key, seconds in history.active.items() if key >= first_day)
    loot = _sum(home)
    enough = active >= MIN_ACTIVE_S
    average, ruin = _mean(stars), _mean(percent)
    return {
        "attacks": len(home),
        "night": len(inside) - len(home),
        "stars": sum(stars),
        "average": None if average is None else f"{average:.1f}",
        "triples": sum(1 for each in stars if each >= 3),
        "percent": None if ruin is None else round(ruin),
        "active": duration(active) if active >= 60 else "",
        "loot": _shown_loot(loot),
        "per_hour": _shown_loot(
            {key: round(value * 3600 / active) if enough else 0 for key, value in loot.items()}
        ),
        "bars": _bars(home, starts) if home else [],
    }


def stats(history: History, now: datetime) -> dict[str, object]:
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week = midnight - timedelta(days=DAYS - 1)
    hours = [
        (midnight.replace(hour=hour), f"{hour:02}", f"{hour:02}:00 to {hour:02}:59")
        for hour in range(24)
    ]
    days = []
    for back in range(DAYS):
        at = week + timedelta(days=back)
        days.append((at, weekday(at), "Today" if at == midnight else f"{weekday(at)}, {day(at)}"))
    first = history.first
    late = first is not None and first > week + timedelta(days=1)
    return {
        "today": _range(history, midnight, hours),
        "week": _range(history, week, days),
        # The log does not reach back seven days.
        "since": f"Counted since {day(first)}" if late and first is not None else "",
        "metrics": [
            {"key": key, "name": name}
            for key, name in RESOURCES.items()
            # A small village has no dark elixir.
            if any(b.loot.get(key) for b in history.battles)
        ],
        "battles": [_battle(b, now) for b in reversed(history.battles[-MAX_BATTLES:])],
    }


def _battle(battle: Battle, now: datetime) -> dict[str, object]:
    return {
        "at": clock(battle.at, now),
        "night": battle.night,
        "stars": battle.stars,
        "percent": battle.percent,
        "loot": _shown_loot(battle.loot),
    }
