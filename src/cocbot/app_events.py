"""The bot's log events in plain English, for the window (``panel_text`` is the German one)."""

from collections.abc import Callable
from dataclasses import dataclass

from cocbot.panel_log import LogEvent

RESOURCES = {"gold": "Gold", "elixir": "Elixir", "dark_elixir": "Dark Elixir"}

# Something the user should know; the window makes a warning of them.
LOCKED = "Waiting: Windows is locked"
MINIMIZED = "Waiting for the game window"
SCREEN_BUSY = "Waiting: the screen cannot be changed right now"

_NEXT = "Looking for the next job"
_WAITS = "Waiting for the next job"
_WALLS = "Upgrading walls"
_LAB = "Visiting the Laboratory"
_ARMY = "Setting up the army"
_GEAR = "Taking care of hero equipment"
_NIGHT = "At the Builder Base"

# What the bot is doing from this event on.
_ACTIVITIES = {
    "start": "Getting the game ready",
    "collect_tap": "Collecting resources",
    "collect_pass": _NEXT,
    "menu_call": "Looking for upgrades",
    "menu_end": _NEXT,
    "menu_walls_return": _WALLS,
    "menu_row_selected": _WALLS,
    "menu_row_confirmed": _WALLS,
    "upgrade_call": _WALLS,
    "upgrade_end": _NEXT,
    "research_call": _LAB,
    "research_end": _NEXT,
    "army_start": _ARMY,
    "army_end": _NEXT,
    "apprentice_tap": "Sending the apprentice to work",
    "apprentice_done": _NEXT,
    "equipment_tap": _GEAR,
    "equipment_result": _NEXT,
    "items_tap": "Checking the magic items",
    "items_result": _NEXT,
    "obstacles_call": "Clearing trees, stones and bushes",
    "obstacles_end": _NEXT,
    "farm_attack": "Starting an attack",
    "ranked_start": "Getting a ranked attack ready",
    "castle_wait": "Waiting for the clan's troops before a ranked attack",
    "ranked_attack_end": _NEXT,
    "ranked_end": _NEXT,
    "scout_start": "Searching for an opponent",
    "attack_commit": "Attacking",
    "attack_result": "Battle done, heading home",
    "attack_end": _NEXT,
    "farm_attack_end": _NEXT,
    "night_call": "Sailing to the Builder Base",
    "night_arrived": _NIGHT,
    "night_collected": "Builder Base: collecting",
    "night_list": "Builder Base: looking for upgrades",
    "night_storages_full": "Builder Base storages are full: attacking at home",
    "night_battle": _NIGHT,
    "night_return": "Coming back from the Builder Base",
    "night_return_off": "Waiting: please go to your home village in the game",
    "night_home": _NEXT,
    "night_trip": _NEXT,
    "session_locked": LOCKED,
    "session_unlocked": _NEXT,
    "window_minimized": MINIMIZED,
    "window_unminimized": _NEXT,
    "war_tap": "Reading the clan war",
    "war_visit": "Done with the clan war",
    "escalation": "Restarting the game",
    "game_restart": "Restarting the game",
    "recovered": _NEXT,
    "restart_postponed": SCREEN_BUSY,
}
_SCREENS = {
    "village": _NEXT,
    "loading": "Waiting for the game to load",
    "disconnected": "Reconnecting",
    "connection_lost": "Reconnecting",
    "unknown": "Waiting: something unknown is on the screen",
    "system_dialog": "Waiting: something unknown is on the screen",
}
_FARM_WAITS = {
    "storages_full": "Waiting: the storages are full",
    "resources_unknown": "Waiting: the storages are not read yet",
    "interval": "Waiting for the next attack",
    "hour_limit": "Waiting: enough attacks for this hour",
    "run_limit": "Waiting: all attacks of this run are done",
    "backoff": "Taking a short break after a failed try",
    "stopped": "Waiting: no more attacks in this run",
}
# The routines whose "<name>_stopped" ends them until the bot is started again.
_ROUTINES = {
    "farm": "Attacks are",
    "menu": "Upgrades are",
    "upgrade": "Wall upgrades are",
    "research": "Research is",
    "items": "Magic items are",
    "army": "Army setup is",
    "apprentice": "The apprentice is",
    "equipment": "Hero equipment is",
    "obstacles": "Clearing obstacles is",
    "night": "The Builder Base is",
}


@dataclass(frozen=True)
class Note:
    """One line of the activity log. ``group`` is what the page filters by."""

    text: str
    kind: str = "info"
    group: str = "other"


def number(value: int) -> str:
    """12518510 -> 12.5M; 248360 -> 248,360."""
    return f"{value / 1_000_000:.1f}M" if value >= 1_000_000 else f"{value:,}"


def farm_wait(event: LogEvent) -> str | None:
    """Why no attack starts now; None for the short waits not worth showing."""
    return _FARM_WAITS.get(event.fields.get("why", ""))


def activity(event: LogEvent) -> str | None:
    """What the bot is doing from ``event`` on; None when it says nothing about that."""
    if event.name == "screen":
        return _SCREENS.get(event.fields.get("screen", ""))
    if event.name == "scout_enemy":
        seen = event.number("number") or 1
        return f"Searching for an opponent ({seen} {'village' if seen == 1 else 'villages'} seen)"
    if event.name == "night_fight":
        return f"Builder Base: {_night_number(event).lower()}"
    if event.name.endswith("_wait"):
        return _WAITS
    return _ACTIVITIES.get(event.name)


def _night_number(event: LogEvent) -> str:
    return f"Battle {event.number('number') or 1} of {event.number('limit') or 1}"


def _amount(event: LogEvent) -> str:
    price = event.number("price")
    resource = RESOURCES.get(event.fields.get("resource", ""), "")
    return "" if price is None else f" for {number(price)} {resource}".rstrip()


def _title(event: LogEvent, key: str) -> str:
    return event.fields.get(key, "").replace("_", " ").strip("- ").title() or "something"


def _stars(stars: int) -> str:
    return f"{stars} {'star' if stars == 1 else 'stars'}"


def _attack(event: LogEvent) -> Note:
    stars, percent = event.number("stars"), event.number("percent")
    parts = ["Attack done" if stars is None else f"Attack: {_stars(stars)}"]
    parts += [] if percent is None else [f"{percent}%"]
    parts += [
        f"+{number(value)} {name}"
        for key, name in RESOURCES.items()
        if (value := event.number(key))
    ]
    return Note(", ".join(parts), "attack", "battle")


def _night_attack(event: LogEvent) -> Note:
    stars = event.number("stars")
    end = "done" if stars is None else _stars(stars)
    return Note(f"Builder Base: {_night_number(event).lower()}, {end}", "night", "battle")


def _bought(text: str, kind: str = "build") -> Note:
    return Note(text, kind, "upgrade")


def _walls(event: LogEvent) -> Note:
    walls = event.number("walls") or 1
    return _bought(f"Upgraded {walls} {'wall' if walls == 1 else 'walls'}{_amount(event)}")


def _night_upgrade(event: LogEvent) -> Note:
    """what="star_laboratory 2 for 1000000 gold"."""
    words = event.fields.get("what", "").partition(" for ")[0].split()
    name = " ".join(word for word in words if not word.isdigit()).replace("_", " ").title()
    return _bought(f"Builder Base: upgrade started: {name or 'something'}")


def _trouble(text: str) -> Note:
    return Note(text, "warn", "problem")


_NIGHT_ENDS = {
    "dry_run": Note("Builder Base: trial run, nothing was tapped", "night"),
    "boat_not_found": _trouble("Builder Base: the boat was not found"),
    "unreadable": _trouble("Builder Base: something was unreadable, the bot tries again later"),
    "no_opponent": _trouble("Builder Base: no opponent was found, the bot tries again later"),
    "skipped": Note("Builder Base: something was in the way, the bot tries again later", "night"),
}


def _control(event: LogEvent) -> Note | None:
    if event.fields.get("status") != "done":
        return None
    texts = {"pause": "Paused", "resume": "Carrying on", "stop": "Stopping cleanly"}
    text = texts.get(event.fields.get("action", ""))
    return None if text is None else Note(text)


def _ranked_end(event: LogEvent) -> Note:
    count = event.number("attacks") or 0
    made = f"{count} {'attack' if count == 1 else 'attacks'} made"
    if count:
        made += f", {_stars(event.number('stars') or 0)}"
    return Note(f"Ranked is over: {made}", "attack" if count else "info", "battle")


_GAVE_UP = "The bot gave up: please look at the game"
_HUNG = "The game was stuck and is restarted"
_NEWS: dict[str, Callable[[LogEvent], Note | None]] = {
    "attack_result": _attack,
    "menu_confirmed": lambda e: _bought(f"Upgrade started: {_title(e, 'item')}{_amount(e)}"),
    "menu_row_confirmed": _walls,
    "upgrade_paid": lambda e: _bought(f"Upgraded a wall{_amount(e)}"),
    "research_paid": lambda e: _bought(
        f"Research started: {_title(e, 'unit')}{_amount(e)}", "research"
    ),
    "equipment_upgraded": lambda e: _bought(f"Equipment upgraded: {_title(e, 'item')}"),
    "obstacles_removed": lambda e: Note("Cleared an obstacle"),
    "items_confirm": lambda e: Note(f"Used a magic item: {_title(e, 'item')}"),
    "night_attack": _night_attack,
    "night_upgrade": _night_upgrade,
    "night_trip": lambda e: _NIGHT_ENDS.get(e.fields.get("status", "")),
    "night_return_failed": lambda e: _trouble("Builder Base: the way home was not found"),
    "night_return_off": lambda e: _trouble(
        "The bot could not leave the Builder Base: please go to your home village in the game"
    ),
    "ranked_try_failed": lambda e: _trouble("A try to play a ranked attack failed"),
    "ranked_end": _ranked_end,
    "farm_no_opponent": lambda e: _trouble("No opponent was found, the bot searches again later"),
    "farm_backoff": lambda e: _trouble("Attack cancelled, the bot tries again later"),
    "farm_broken_off": lambda e: _trouble("Attack broken off, the bot goes on from the village"),
    "window_x_tap": lambda e: _trouble("A window was in the way, the bot closes it"),
    "left_open_tap": lambda e: _trouble("The attack menu was open, the bot closes it"),
    "session_locked": lambda e: _trouble("Windows is locked: the bot waits"),
    "window_minimized": lambda e: _trouble("The bot cannot see the game and waits"),
    "escalation": lambda e: _trouble(_HUNG),
    "game_restart": lambda e: _trouble(_HUNG),
    "restart_postponed": lambda e: _trouble(
        "The restart has to wait: the screen cannot be changed right now"
    ),
    "give_up": lambda e: _trouble(_GAVE_UP),
    "start": lambda e: Note("Bot started"),
    "stop": lambda e: Note("Bot stopped"),
    "control": _control,
}


def news(event: LogEvent) -> Note | None:
    """One line for the activity log; None for everyday events."""
    if event.name in _NEWS:
        return _NEWS[event.name](event)
    routine, _, end = event.name.rpartition("_")
    if end == "stopped" and routine in _ROUTINES:
        return _trouble(f"{_ROUTINES[routine]} off until the bot is started again")
    return None
