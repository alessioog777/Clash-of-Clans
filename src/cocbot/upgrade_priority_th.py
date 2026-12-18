"""When the town hall row of the builder menu may be bought. Pure.

Only when nothing else is left (the user's rule): every other row is a wall or a
building proven busy; a hero, a "Neu" row, an unknown row or a building not proven busy
blocks it, whatever the other settings say. And only with ``town_hall = true``, a list
read to its end, the row's level the configured one + 1, gold only, a price that is
exactly the game data's (``upgrade_menu_caps``), at most the user's ceiling and within
the gold above its reserve. Once bought it is never bought again (the persistent latch
and the game's "Verbesserung nicht möglich" popup are the flow's part).
"""

from cocbot.upgrade_menu_caps import CapTable, price_problem
from cocbot.upgrade_menu_config import MenuConfig
from cocbot.upgrade_menu_snapshot import MenuRow, MenuSnapshot

TOWN_HALL_ID = "town_hall"


def _blocks(row: MenuRow) -> bool:
    if row.kind == "wall":
        return False
    return not (row.kind == "building" and row.busy is True)


def town_hall_problem(snapshot: MenuSnapshot, index: int, cfg: MenuConfig, caps: CapTable) -> str:
    """Why the town hall row at ``index`` may not be bought now ("" when it may)."""
    row = snapshot.rows[index]
    if not cfg.town_hall:
        return "menu_town_hall_disabled"
    if not snapshot.complete:
        return "the list was not read to its end"
    for other, entry in enumerate(snapshot.rows):
        if other != index and _blocks(entry):
            return f"menu_town_hall_blocked by={entry.name_de or entry.kind}"
    if row.target_level is None:
        return "the town hall level was not read"
    if row.target_level != snapshot.town_hall_level + 1:
        return "menu_th_mismatch"
    if snapshot.free_builders is None or snapshot.free_builders < 1:
        return "no free builder"
    if row.busy is not False or row.locked is not False:
        return "busy"
    if row.resource != "gold":
        return f"resource_{row.resource}"
    why = price_problem(
        caps, TOWN_HALL_ID, row.target_level, row.price, row.resource, snapshot.event_discount
    )
    if why:
        return why
    assert row.price is not None
    if row.price > cfg.town_hall_max_price:
        return "over town_hall_max_price"
    gold = snapshot.resources.get("gold")
    if gold is None:
        return "storage_unknown"
    if row.price > gold - cfg.reserve_gold:
        return "too_expensive"
    return ""
