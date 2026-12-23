"""The bot's log events in plain German, for the panel."""

from collections.abc import Callable

from cocbot.panel_log import LogEvent

RESOURCES = {
    "gold": "Gold",
    "elixir": "Elixier",
    "dark_elixir": "Dunkles",
}
_NEXT = "schaut, was als Nächstes dran ist"
_WAITS = "wartet auf die nächste Aufgabe"
_ITEMS = "prüft die magischen Gegenstände"
_WALLS = "kauft Mauern"
_ATTACKS = "greift an"
_EQUIPMENT = "kümmert sich um die Helden-Ausrüstung"
_OBSTACLES = "räumt Bäume, Steine und Büsche weg"
_LAB = "ist im Labor"
_ARMY = "stellt die Armee ein"

# What the bot is doing from this event on.
_ACTIVITIES = {
    "start": "bereitet das Spiel vor",
    "collect_tap": "sammelt Rohstoffe ein",
    "collect_pass": _NEXT,
    "menu_call": "schaut im Bauarbeiter-Menü nach Ausbauten",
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
    "apprentice_tap": "hilft mit dem Lehrling",
    "apprentice_done": _NEXT,
    "equipment_tap": _EQUIPMENT,
    "equipment_result": _NEXT,
    "items_tap": _ITEMS,
    "items_result": _NEXT,
    "obstacles_call": _OBSTACLES,
    "obstacles_end": _NEXT,
    "farm_attack": "startet einen Angriff",
    "scout_start": "sucht einen Gegner",
    "attack_commit": _ATTACKS,
    "attack_result": "ist mit dem Kampf fertig und geht nach Hause",
    "attack_end": _NEXT,
    "farm_attack_end": _NEXT,
    "session_locked": "wartet: Windows ist gesperrt",
    "session_unlocked": _NEXT,
    "window_minimized": "wartet: das Spielfenster ist minimiert",
    "window_unminimized": _NEXT,
    "escalation": "startet das Spiel neu",
    "game_restart": "startet das Spiel neu",
    "recovered": _NEXT,
}
_SCREENS = {
    "village": _NEXT,
    "loading": "wartet, bis das Spiel geladen ist",
    "disconnected": "verbindet sich neu",
    "connection_lost": "verbindet sich neu",
    "unknown": "sieht ein unbekanntes Bild und wartet ab",
    "system_dialog": "sieht ein Fenster, das er nicht kennt",
}
_FARM_WAITS = {
    "storages_full": "wartet: die Lager sind voll",
    "resources_unknown": "wartet: die Lager sind noch nicht gelesen",
    "interval": "wartet bis zum nächsten Angriff",
    "hour_limit": "wartet: genug Angriffe in dieser Stunde",
    "run_limit": "wartet: alle Angriffe dieses Laufs sind gemacht",
    "backoff": "wartet kurz nach einem Fehlversuch",
    "stopped": "wartet: greift in diesem Lauf nicht mehr an",
}
# The routines whose "<name>_stopped" ends them until the bot is started again.
_ROUTINES = {
    "farm": "Angriffe",
    "menu": "Ausbauten",
    "upgrade": "Mauern",
    "research": "Forschung",
    "items": "Magische Gegenstände",
    "army": "Armee-Auswahl",
    "apprentice": "Lehrling",
    "equipment": "Ausrüstung",
    "obstacles": "Hindernisse",
}


def number(value: int) -> str:
    """12518510 -> 12,5 Mio; 248360 -> 248.360."""
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}".replace(".", ",") + " Mio"
    return f"{value:,}".replace(",", ".")


def farm_wait(event: LogEvent) -> str | None:
    """Why no attack starts now; None for the short waits not worth showing."""
    return _FARM_WAITS.get(event.fields.get("why", ""))


def activity(event: LogEvent) -> str | None:
    """What the bot is doing from ``event`` on; None when it says nothing about that."""
    if event.name == "screen":
        return _SCREENS.get(event.fields.get("screen", ""))
    if event.name == "scout_enemy":
        seen = event.number("number") or 1
        return f"sucht einen Gegner ({seen} {'Dorf' if seen == 1 else 'Dörfer'} angeschaut)"
    if event.name.endswith("_wait"):
        return _WAITS
    return _ACTIVITIES.get(event.name)


def _amount(event: LogEvent) -> str:
    price = event.number("price")
    resource = RESOURCES.get(event.fields.get("resource", ""), "")
    return "" if price is None else f" für {number(price)} {resource}".rstrip()


def _title(event: LogEvent, key: str) -> str:
    name = event.fields.get(key, "")
    return "Mauer" if name == "wall" else name.replace("_", " ").strip("- ").title() or "?"


def _attack(event: LogEvent) -> str:
    stars, percent = event.number("stars"), event.number("percent")
    head = "Angriff" if stars is None else f"Angriff: {stars} {'Stern' if stars == 1 else 'Sterne'}"
    parts = [head] if percent is None else [head, f"{percent} %"]
    for key, name in RESOURCES.items():
        if value := event.number(key):
            parts.append(f"+{number(value)} {name}")
    return ", ".join(parts)


def _control(event: LogEvent) -> str | None:
    if event.fields.get("status") != "done":
        return None
    texts = {"pause": "Pause", "resume": "Weiter geht's", "stop": "Bot wird sauber gestoppt"}
    return texts.get(event.fields.get("action", ""))


def _walls(event: LogEvent) -> str:
    walls = event.number("walls") or 1
    return f"Gekauft: {walls} Mauern{_amount(event)}"


_NEWS: dict[str, Callable[[LogEvent], str | None]] = {
    "attack_result": _attack,
    "menu_confirmed": lambda e: f"Gekauft: {_title(e, 'item')}{_amount(e)}",
    "menu_row_confirmed": _walls,
    "upgrade_paid": lambda e: f"Gekauft: Mauer{_amount(e)}",
    "research_paid": lambda e: f"Forschung gestartet: {_title(e, 'unit')}{_amount(e)}",
    "equipment_upgraded": lambda e: f"Ausrüstung verbessert: {_title(e, 'item')}",
    "obstacles_removed": lambda e: "Hindernis entfernt",
    "items_confirm": lambda e: f"Gegenstand benutzt: {_title(e, 'item')}",
    "farm_backoff": lambda e: "Angriff abgebrochen, neuer Versuch später",
    "session_locked": lambda e: "Windows ist gesperrt: der Bot wartet",
    "window_minimized": lambda e: "Spielfenster ist minimiert: der Bot wartet",
    "escalation": lambda e: "Das Spiel hing: Neustart",
    "game_restart": lambda e: "Das Spiel hing: Neustart",
    "give_up": lambda e: "Der Bot hat aufgegeben: bitte das Spiel anschauen",
    "start": lambda e: "Bot gestartet",
    "stop": lambda e: "Bot gestoppt",
    "control": _control,
}


def news(event: LogEvent) -> str | None:
    """One line for the list of last important events; None for everyday events."""
    if event.name in _NEWS:
        return _NEWS[event.name](event)
    routine, _, end = event.name.rpartition("_")
    if end == "stopped" and routine in _ROUTINES:
        return f"{_ROUTINES[routine]}: aus bis zum nächsten Start des Bots"
    return None
