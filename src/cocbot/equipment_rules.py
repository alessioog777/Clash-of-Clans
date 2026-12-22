"""Which equipped item to upgrade with ore, and whether a price may be paid. Pure."""

from collections.abc import Collection, Mapping, Sequence

from cocbot.equipment_config import EquipmentConfig
from cocbot.equipment_layout import ORES
from cocbot.equipment_vision import Row


def reserve(cfg: EquipmentConfig, ore: str) -> int:
    return {
        "shiny": cfg.shiny_reserve,
        "glowy": cfg.glowy_reserve,
        "starry": cfg.starry_reserve,
    }[ore]


def refusal(cfg: EquipmentConfig, price: Mapping[str, int], ore: Mapping[str, int | None]) -> str:
    """Why ``price`` may not be paid from ``ore`` ("" when it may): an unknown ore, starry
    without ``allow_starry``, an unread counter, more than the counter, or less than the
    reserve left afterwards."""
    if not price:
        return "no price"
    for name, amount in price.items():
        if name not in ORES:
            return f"unknown ore {name}"
        if name == "starry" and not cfg.allow_starry:
            return "starry ore is not allowed"
        have = ore.get(name)
        if have is None:
            return f"the {name} counter is not read"
        if amount <= 0 or amount > have:
            return f"{name} {amount} > {have}"
        if have - amount < reserve(cfg, name):
            return f"{name} {have} - {amount} < reserve {reserve(cfg, name)}"
    return ""


def choose(
    cfg: EquipmentConfig,
    rows: Sequence[Row],
    ore: Mapping[str, int | None],
    skip: Collection[str] = (),
) -> tuple[Row | None, list[str]]:
    """The first item of ``cfg.priority`` that the list shows equipped, with a read price
    the ore pays keeping the reserves, and not in ``skip``; and a line per item why not."""
    by_item = {row.item: row for row in rows}
    lines = []
    for item in cfg.priority:
        row = by_item.get(item)
        if row is None:
            lines.append(f"{item}: not seen equipped")
            continue
        if item in skip:
            lines.append(f"{item}: backed off")
            continue
        if row.price is None:
            lines.append(f"{item}: no single shiny price read")
            continue
        why = refusal(cfg, {"shiny": row.price}, ore)
        if why:
            lines.append(f"{item}: {why}")
            continue
        lines.append(f"{item}: upgrade for {row.price} shiny")
        return row, lines
    return None, lines
