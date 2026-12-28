"""The layout file of the scout routine: its buttons, the forbidden regions, the loot rows.

The file (``config/scout.toml``) is the complete list of points the routine can tap. It is
validated as a whole when it is loaded: a button of an enemy screen whose tap point lies
on the map or on the troop bar makes the file invalid. Where those two buttons are is also
fixed in this module (``ENEMY_BUTTON_AREAS``), so that no edit of the file, forbidden
regions included, can move such a tap onto the map.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from cocbot.counters import MIN_TINT, load_digit_templates
from cocbot.errors import ScoutError, VisionError
from cocbot.geometry import Point, Region, Size
from cocbot.loot import LOOT_NAMES, LootBoost, LootLayout, LootRow, boost_band
from cocbot.state import Screen
from cocbot.village import _fraction, _integer, _keys, _region, _table, _tables
from cocbot.vision import (
    load_template,
    parse_color,
    read_frame_size,
    read_layout_toml,
    resolve_template_path,
)

log = logging.getLogger("cocbot.scout")

# Screens on which an enemy village is shown: a tap on its map deploys a troop.
ENEMY_SCREENS = frozenset({Screen.SCOUT, Screen.BATTLE})
# Every button of the routine and the screens on which it exists. This is code, not
# configuration: the layout file only says where the buttons are.
BUTTON_SCREENS: Mapping[str, frozenset[Screen]] = {
    "attack": frozenset({Screen.VILLAGE}),
    "find_match": frozenset({Screen.ATTACK_MENU}),
    "start_search": frozenset({Screen.ARMY_WINDOW}),
    "next": frozenset({Screen.SCOUT}),
    "end_battle": ENEMY_SCREENS,
}
BUTTON_NAMES = tuple(BUTTON_SCREENS)
# Where the buttons of the enemy screens are, per frame size. This is code, not
# configuration: the layout file can place such a tap only inside its area, whatever its
# own rect and forbidden regions say. A frame size without an entry has no such button.
ENEMY_BUTTON_AREAS: Mapping[Size, Mapping[str, Region]] = {
    Size(1200, 750): {
        "next": Region(1012, 528, 178, 85),
        "end_battle": Region(16, 570, 129, 43),
    },
}
MAX_LEFT_SLACK = 30


@dataclass(frozen=True)
class Button:
    name: str
    screens: frozenset[Screen]
    tap: Point
    rect: Region


@dataclass(frozen=True)
class ScoutLayout:
    buttons: Mapping[str, Button]
    forbidden: tuple[Region, ...]
    loot: LootLayout
    # The frame size all of it refers to.
    size: Size


def contains(region: Region, point: Point) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def check_button(button: Button, forbidden: tuple[Region, ...], size: Size) -> None:
    """Raise ``ScoutError`` unless the tap point of ``button`` is safe.

    It must lie on the button itself and, for a button of an enemy screen, outside every
    forbidden region (the enemy map and the troop bar) and inside the area this module
    knows for that button in frames of ``size``.
    """
    if not contains(button.rect, button.tap):
        raise ScoutError(
            f"button {button.name!r}: tap ({button.tap.x}, {button.tap.y}) is outside its rect"
        )
    if not button.screens & ENEMY_SCREENS:
        return
    for region in forbidden:
        if contains(region, button.tap):
            raise ScoutError(
                f"button {button.name!r}: tap ({button.tap.x}, {button.tap.y}) lies in the "
                f"forbidden region [{region.x}, {region.y}, {region.w}, {region.h}]"
            )
    area = ENEMY_BUTTON_AREAS.get(size, {}).get(button.name)
    if area is None:
        raise ScoutError(
            f"button {button.name!r}: no area is known for it in {size} frames; a button of "
            "an enemy village is tapped only where the code knows it"
        )
    if not contains(area, button.tap):
        raise ScoutError(
            f"button {button.name!r}: tap ({button.tap.x}, {button.tap.y}) is outside the "
            f"area of that button [{area.x}, {area.y}, {area.w}, {area.h}]"
        )


def _parse_button(table: Mapping[str, object], size: Size, where: str) -> Button:
    _keys(table, {"name", "tap", "rect"}, where)
    name = table["name"]
    if type(name) is not str or name not in BUTTON_SCREENS:
        raise VisionError(f"{where}: name must be one of {', '.join(BUTTON_NAMES)}")
    where = f"{where} {name!r}"
    tap = table["tap"]
    if type(tap) is not list or len(tap) != 2 or any(type(v) is not int for v in tap):
        raise VisionError(f"{where}: tap must be two integers [x, y]")
    return Button(name, BUTTON_SCREENS[name], Point(*tap), _region(table["rect"], size, where))


def _parse_loot(value: object, templates_dir: Path, size: Size, where: str) -> LootLayout:
    table = _table(value, where)
    keys = {"digits_dir", "min_score", "min_margin", "icon_tolerance", "max_left_slack", "row"}
    _keys(table, keys | {"boost"} if "boost" in table else keys, where)
    rows: list[LootRow] = []
    for entry in _tables(table["row"], f"{where} row"):
        _keys(entry, {"name", "region", "icon_probe", "icon_color", "tint"}, f"{where} row")
        name = entry["name"]
        if type(name) is not str or name not in LOOT_NAMES:
            raise VisionError(f"{where} row: name must be one of {', '.join(LOOT_NAMES)}")
        if any(name == other.name for other in rows):
            raise VisionError(f"{where}: duplicate row {name!r}")
        prefix = f"{where} row {name!r}"
        tint = parse_color(entry["tint"], f"{prefix} tint")
        if min(tint) < 128:
            raise VisionError(f"{prefix} tint: every channel must be at least 128")
        rows.append(
            LootRow(
                name,
                _region(entry["region"], size, f"{prefix} region"),
                _region(entry["icon_probe"], size, f"{prefix} icon_probe"),
                parse_color(entry["icon_color"], f"{prefix} icon_color"),
                tint,
            )
        )
    missing = [name for name in LOOT_NAMES if all(name != row.name for row in rows)]
    if missing:
        raise VisionError(f"{where}: row {missing[0]!r} is missing")
    digits_dir = resolve_template_path(templates_dir, table["digits_dir"], f"{where} digits_dir")
    boost = (
        _parse_boost(table["boost"], templates_dir, f"{where} boost") if "boost" in table else None
    )
    for row in rows if boost is not None else ():
        band = boost_band(row)
        for template in boost.templates:
            height, width = template.image.shape[:2]
            if width > band.w or height > band.h:
                raise VisionError(
                    f"{where} boost template: larger than the band of row {row.name!r}"
                )
        try:
            band.require_inside(size)
        except ValueError as exc:
            raise VisionError(f"{where} boost: band of row {row.name!r}: {exc}") from exc
    return LootLayout(
        rows=tuple(sorted(rows, key=lambda row: LOOT_NAMES.index(row.name))),
        digits=load_digit_templates(digits_dir),
        min_score=_fraction(table["min_score"], f"{where} min_score"),
        min_margin=_fraction(table["min_margin"], f"{where} min_margin"),
        icon_tolerance=_integer(table["icon_tolerance"], 0, 255, f"{where} icon_tolerance"),
        max_left_slack=_integer(
            table["max_left_slack"], 0, MAX_LEFT_SLACK, f"{where} max_left_slack"
        ),
        boost=boost,
    )


def _parse_boost(value: object, templates_dir: Path, where: str) -> LootBoost:
    table = _table(value, where)
    _keys(table, {"templates", "min_score", "tint"}, where)
    tint = parse_color(table["tint"], f"{where} tint")
    if min(tint) < MIN_TINT:
        raise VisionError(f"{where} tint: every channel must be at least {MIN_TINT}")
    names = table["templates"]
    if type(names) is not list or not names:
        raise VisionError(f"{where} templates: must be a list of at least one picture")
    templates = tuple(
        load_template(resolve_template_path(templates_dir, name, f"{where} templates"))
        for name in names
    )
    min_score = _fraction(table["min_score"], f"{where} min_score")
    if min_score < 0.5:
        raise VisionError(f"{where} min_score: must be at least 0.5")
    return LootBoost(templates, min_score, tint)


def load_scout_layout(path: Path, templates_dir: Path, size: Size) -> ScoutLayout | None:
    """Read and fully validate the scout layout file.

    The file is written for one frame size. For a backend with another frame size the
    result is None (and one warning): there is no scout routine then.
    """
    data = read_layout_toml(path, "scout layout")
    _keys(data, {"frame_size", "button", "enemy", "loot"}, str(path))
    frame_size = read_frame_size(data, path)
    if frame_size != size:
        log.warning(
            "scout layout in %s is for %s frames, not %s: it is not used", path, frame_size, size
        )
        return None
    enemy = _table(data["enemy"], f"{path}: [enemy]")
    _keys(enemy, {"forbidden"}, f"{path}: [enemy]")
    regions = enemy["forbidden"]
    if type(regions) is not list or not regions:
        raise VisionError(f"{path}: [enemy] forbidden: needs at least one region")
    forbidden = tuple(
        _region(item, size, f"{path}: [enemy] forbidden[{index}]")
        for index, item in enumerate(regions)
    )
    buttons: dict[str, Button] = {}
    for entry in _tables(data["button"], f"{path}: button"):
        button = _parse_button(entry, size, f"{path}: button")
        if button.name in buttons:
            raise VisionError(f"{path}: duplicate button {button.name!r}")
        try:
            check_button(button, forbidden, size)
        except ScoutError as exc:
            raise VisionError(f"{path}: {exc}") from exc
        buttons[button.name] = button
    missing = [name for name in BUTTON_NAMES if name not in buttons]
    if missing:
        raise VisionError(f"{path}: button {missing[0]!r} is missing")
    return ScoutLayout(
        buttons=buttons,
        forbidden=forbidden,
        loot=_parse_loot(data["loot"], templates_dir, size, f"{path}: [loot]"),
        size=size,
    )
