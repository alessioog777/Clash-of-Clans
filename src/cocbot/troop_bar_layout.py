"""The layout of the troop bar reader: what a card is, which units exist, how they are found.

``config/attack.toml`` holds the geometry of an untouched bar; this module validates it.
The dataclasses live here so that the reader (``troop_bar``) and the code that reads the
cards a battle has changed (``troop_cards``) can share them.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import numpy as np

from cocbot.counters import load_digit_templates, load_glyph_template
from cocbot.errors import VisionError
from cocbot.geometry import Point, Region, Size
from cocbot.village import _fraction, _integer, _keys, _region, _table, _tables
from cocbot.vision import (
    Template,
    load_template,
    parse_color,
    read_frame_size,
    read_layout_toml,
    resolve_template_path,
)

log = logging.getLogger("cocbot.troop_bar")

# The bottom of a card, top to bottom: three rows of its light rim, two of its dark outline.
RIM_ROWS = 5
# A run of rim columns at least this long that is no card of the known size is something
# card-like the reader does not understand; shorter runs are noise.
STRAY_MIN = 16
# The number of rim rows that are compared with the colours of a kind: all three, because
# one row of one kind is a darker or lighter copy of the same row of another, and the three
# rows together are not.
KIND_ROWS = 3
MAX_ICON_SLACK = 4


class SlotKind(StrEnum):
    TROOP = "troop"
    SPELL = "spell"
    SIEGE = "siege"
    HERO = "hero"


# The kinds whose card shows a count "xN" in its header.
COUNTED_KINDS = frozenset({SlotKind.TROOP, SlotKind.SPELL})
# Units of an event (``troop_event``): the light that runs over their cards changes the rim.
EVENT_UNITS = frozenset({"cardboard_pekka"})


class CardState(StrEnum):
    """What a card of the bar shows. Seen in one battle with one army (see ``troop_cards``)."""

    # Untouched: a tap selects it.
    READY = "ready"
    # Drawn larger with a white outline: the next tap on the map deploys it.
    SELECTED = "selected"
    # A grey troop or spell card: nothing is left of it ("x0").
    EMPTY = "empty"
    # A hero or siege machine on the field: the card is taller and has a health bar. For
    # a hero a tap on it triggers the ability (seen for two heroes: the card then turns
    # grey), for a siege machine it is the button that releases the troops inside.
    DEPLOYED = "deployed"
    # The grey form of a deployed card: the ability of the hero is used up or the hero is
    # down, the siege machine is destroyed. A tap does nothing any more.
    SPENT = "spent"


@dataclass(frozen=True)
class UnitIcon:
    """One unit the reader knows: a crop of its card art and where it sits in the card."""

    unit: str
    kind: SlotKind
    template: Template
    offset: Point  # top-left corner of the crop, relative to the card


@dataclass(frozen=True)
class TroopBarLayout:
    # The row of cards: cards are searched in its x range and have its y and height.
    band: Region
    card_width: int
    # First of the five rim rows, relative to the top of the card.
    rim_row: int
    # A rim run starts this many pixels right of the left edge of its card.
    rim_inset: int
    # Shortest and longest rim run of a card (the key hint covers its right end).
    rim_length: tuple[int, int]
    # BGR colours of the three rim rows, top to bottom, for each kind.
    rim_colors: Mapping[SlotKind, tuple[tuple[int, int, int], ...]]
    kind_tolerance: int
    # The strip with "xN", relative to the card, and how far from its right edge the
    # last digit may end.
    count_strip: Region
    count_right_slack: int
    digits: Mapping[str, np.ndarray]
    # Template of the "x" in front of the count; a count without it is not read.
    multiplier: np.ndarray
    min_score: float
    min_margin: float
    icons: tuple[UnitIcon, ...]
    min_icon_score: float
    max_icon_diff: float
    icon_slack: int
    # The frame size all of it refers to.
    size: Size


def _parse_unit(
    entry: Mapping[str, object], templates_dir: Path, layout_card: Size, where: str
) -> UnitIcon:
    _keys(entry, {"name", "kind", "template", "offset"}, where)
    name = entry["name"]
    if type(name) is not str or not name or not name.replace("_", "").isalnum():
        raise VisionError(f"{where}: name must be letters, digits and underscores")
    where = f"{where} {name!r}"
    kind = entry["kind"]
    if type(kind) is not str or kind not in [k.value for k in SlotKind]:
        raise VisionError(f"{where}: kind must be one of {', '.join(k.value for k in SlotKind)}")
    template = load_template(
        resolve_template_path(templates_dir, entry["template"], f"{where} template")
    )
    offset = entry["offset"]
    if type(offset) is not list or len(offset) != 2 or any(type(v) is not int for v in offset):
        raise VisionError(f"{where}: offset must be two integers [x, y]")
    height, width = template.image.shape[:2]
    try:
        Region(offset[0], offset[1], width, height).require_inside(layout_card)
    except ValueError as exc:
        raise VisionError(f"{where}: the template at offset does not fit the card: {exc}") from exc
    return UnitIcon(name, SlotKind(kind), template, Point(*offset))


def _parse_troop_bar(value: object, templates_dir: Path, size: Size, where: str) -> TroopBarLayout:
    table = _table(value, where)
    _keys(
        table,
        {
            "band",
            "card_width",
            "rim_row",
            "rim_inset",
            "rim_length",
            "kind_tolerance",
            "count_strip",
            "count_right_slack",
            "digits_dir",
            "multiplier",
            "min_score",
            "min_margin",
            "min_icon_score",
            "max_icon_diff",
            "icon_slack",
            "kind",
            "unit",
        },
        where,
    )
    band = _region(table["band"], size, f"{where} band")
    card_width = _integer(table["card_width"], 1, band.w, f"{where} card_width")
    card = Size(card_width, band.h)
    rim_row = _integer(table["rim_row"], 0, band.h - RIM_ROWS, f"{where} rim_row")
    rim_inset = _integer(table["rim_inset"], 0, card_width - 1, f"{where} rim_inset")
    length = table["rim_length"]
    if (
        type(length) is not list
        or len(length) != 2
        or any(type(v) is not int for v in length)
        or not STRAY_MIN <= length[0] <= length[1] <= card_width - rim_inset
    ):
        raise VisionError(
            f"{where} rim_length: must be two integers [shortest, longest] between "
            f"{STRAY_MIN} and card_width - rim_inset"
        )
    strip = table["count_strip"]
    if type(strip) is not list or len(strip) != 4 or any(type(v) is not int for v in strip):
        raise VisionError(f"{where} count_strip: must be four integers [x, y, w, h]")
    count_strip = Region(*strip)
    try:
        count_strip.require_inside(card)
    except ValueError as exc:
        raise VisionError(f"{where} count_strip: {exc} (the card)") from exc
    rim_colors: dict[SlotKind, tuple[tuple[int, int, int], ...]] = {}
    for entry in _tables(table["kind"], f"{where} kind"):
        _keys(entry, {"name", "rim_colors"}, f"{where} kind")
        name = entry["name"]
        if type(name) is not str or name not in [k.value for k in SlotKind]:
            raise VisionError(
                f"{where} kind: name must be one of {', '.join(k.value for k in SlotKind)}"
            )
        if SlotKind(name) in rim_colors:
            raise VisionError(f"{where}: duplicate kind {name!r}")
        rows = entry["rim_colors"]
        if type(rows) is not list or len(rows) != KIND_ROWS:
            raise VisionError(
                f"{where} kind {name!r} rim_colors: must be {KIND_ROWS} colours, top to bottom"
            )
        rim_colors[SlotKind(name)] = tuple(
            parse_color(row, f"{where} kind {name!r} rim_colors") for row in rows
        )
    icons: list[UnitIcon] = []
    for entry in _tables(table["unit"], f"{where} unit"):
        icon = _parse_unit(entry, templates_dir, card, f"{where} unit")
        if any(icon.unit == other.unit for other in icons):
            raise VisionError(f"{where}: duplicate unit {icon.unit!r}")
        icons.append(icon)
    digits_dir = resolve_template_path(templates_dir, table["digits_dir"], f"{where} digits_dir")
    multiplier = resolve_template_path(templates_dir, table["multiplier"], f"{where} multiplier")
    max_diff = table["max_icon_diff"]
    if type(max_diff) not in (int, float) or not 0 < max_diff <= 255:
        raise VisionError(f"{where} max_icon_diff: must be a number in (0, 255]")
    return TroopBarLayout(
        band=band,
        card_width=card_width,
        rim_row=rim_row,
        rim_inset=rim_inset,
        rim_length=(length[0], length[1]),
        rim_colors=rim_colors,
        kind_tolerance=_integer(table["kind_tolerance"], 0, 64, f"{where} kind_tolerance"),
        count_strip=count_strip,
        count_right_slack=_integer(
            table["count_right_slack"], 0, count_strip.w - 1, f"{where} count_right_slack"
        ),
        digits=load_digit_templates(digits_dir),
        multiplier=load_glyph_template(multiplier, "multiplier template"),
        min_score=_fraction(table["min_score"], f"{where} min_score"),
        min_margin=_fraction(table["min_margin"], f"{where} min_margin"),
        icons=tuple(icons),
        min_icon_score=_fraction(table["min_icon_score"], f"{where} min_icon_score"),
        max_icon_diff=float(max_diff),
        icon_slack=_integer(table["icon_slack"], 0, MAX_ICON_SLACK, f"{where} icon_slack"),
        size=size,
    )


def load_troop_bar_layout(path: Path, templates_dir: Path, size: Size) -> TroopBarLayout | None:
    """Read and fully validate the ``[troop_bar]`` table of the attack layout file.

    The file is written for one frame size. For a backend with another frame size the
    result is None (and one warning): there is no troop bar reader then.
    """
    data = read_layout_toml(path, "attack layout")
    _keys(data, {"frame_size", "troop_bar"}, str(path))
    frame_size = read_frame_size(data, path)
    if frame_size != size:
        log.warning(
            "attack layout in %s is for %s frames, not %s: it is not used", path, frame_size, size
        )
        return None
    return _parse_troop_bar(data["troop_bar"], templates_dir, size, f"{path}: [troop_bar]")
