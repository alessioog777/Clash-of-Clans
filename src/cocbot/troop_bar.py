"""Reading the troop bar of an enemy village. Pure: no I/O besides templates, no input.

The bar is the row of cards at the bottom of the screens "scout" and "battle": troops,
siege machine, heroes, spells. The x position of a card depends on the army, so cards are
found by their shape: every card ends in a light rim over a dark outline at one fixed
height. The colours of that rim tell the kind of the card, a picture of the card art the
unit, and the count "xN" is read with the digit templates of the village counters.

Whatever the reader is not sure of is ``None``. Known limits: all of it was measured on
untouched bars only. How a selected, a used-up or a deployed card looks is not known, so
``Slot.selected`` is always ``None``, and a card that is drawn at another height or
without its rim is not found at all: the reader cannot tell a bar with a hidden card from
a shorter bar (see ``TroopBar.clean``).
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import numpy as np

from cocbot.counters import load_digit_templates, load_glyph_template, read_count
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.village import _fraction, _integer, _keys, _region, _table, _tables
from cocbot.vision import (
    Template,
    _mean_abs_diff,
    load_template,
    match_in_region,
    parse_color,
    read_frame_size,
    read_layout_toml,
    resolve_template_path,
)

log = logging.getLogger("cocbot.troop_bar")

# The bottom of a card, top to bottom: three rows of its light rim, two of its dark
# outline. A column belongs to a rim when the outline is dark, the rim is light and much
# lighter than the outline (max channel; relative, because the haze right after the
# clouds lifts all of it).
_RIM_ROWS = 5
_RIM_MIN = 110
_OUTLINE_MAX = 80
_RIM_CONTRAST = 70
_OUTLINE_STEP = 40
# A run of rim columns at least this long that is no card of the known size is something
# card-like the reader does not understand; shorter runs are noise.
_STRAY_MIN = 16
# The part of a rim run (from its start) whose colours tell the kind of the card, and the
# number of rim rows that are compared: all three, because one row of one kind is a
# darker or lighter copy of the same row of another, and the three rows together are not.
_KIND_PROBE = (4, 40)
KIND_ROWS = 3
MAX_ICON_SLACK = 4
# Two reads of the same card may differ by this many pixels.
_CONFIRM_SHIFT = 2


class SlotKind(StrEnum):
    TROOP = "troop"
    SPELL = "spell"
    SIEGE = "siege"
    HERO = "hero"


# The kinds whose card shows a count "xN" in its header.
COUNTED_KINDS = frozenset({SlotKind.TROOP, SlotKind.SPELL})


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


@dataclass(frozen=True)
class Slot:
    """One card of the bar. None = not known (for ``count`` also: the kind has none)."""

    # 1 = leftmost card that was found. Not the place in the army: a card left of it that
    # the reader did not find shifts every index. Tell cards apart by unit and rect.
    index: int
    rect: Region  # the card, in frame coordinates
    kind: SlotKind | None
    unit: str | None
    count: int | None
    # Whether the next tap on the map deploys this card. Always None: see the module text.
    selected: bool | None = None

    @property
    def counted(self) -> bool:
        return self.kind in COUNTED_KINDS


@dataclass(frozen=True)
class TroopBar:
    slots: tuple[Slot, ...]  # left to right
    # False: something card-like was seen that is no card of the known shape. The bar may
    # hold more cards than ``slots``. True does not mean that every card was found: a card
    # whose rim is hidden (half-faded clouds, something drawn over it) is missing without
    # a trace. A caller needs the expected screen and two agreeing reads as well.
    clean: bool = True

    def slot(self, unit: str) -> Slot | None:
        """The one slot of ``unit``; None when there is none or more than one."""
        found = [slot for slot in self.slots if slot.unit == unit]
        return found[0] if len(found) == 1 else None

    @property
    def complete(self) -> bool:
        """Nothing unclear: every slot has a kind and every counted slot a count."""
        return self.clean and all(
            slot.kind is not None and (slot.count is not None or not slot.counted)
            for slot in self.slots
        )


def _rim_runs(frame: Frame, layout: TroopBarLayout) -> list[tuple[int, int]]:
    """(first frame column, length) of every run of rim columns in the band."""
    band = layout.band
    top = band.y + layout.rim_row
    rows = frame[top : top + _RIM_ROWS, band.x : band.x + band.w].max(axis=2).astype(np.int16)
    outline = rows[4]
    # The first rim row is a highlight on some cards and covered by a button on others.
    light = np.minimum(rows[1], rows[2])
    rim = (
        (outline <= _OUTLINE_MAX)
        & (np.minimum(light, rows[0]) >= _RIM_MIN)
        & (light - outline >= _RIM_CONTRAST)
        & (rows[3] <= light - _OUTLINE_STEP)
    )
    edges = np.flatnonzero(np.diff(np.concatenate(([0], rim.astype(np.int8), [0]))))
    return [
        (band.x + int(start), int(stop - start))
        for start, stop in zip(edges[::2], edges[1::2], strict=True)
    ]


def _kind_of(frame: Frame, start: int, layout: TroopBarLayout) -> SlotKind | None:
    y = layout.band.y + layout.rim_row
    probe = frame[y : y + KIND_ROWS, start + _KIND_PROBE[0] : start + _KIND_PROBE[1]]
    medians = np.median(probe, axis=1)
    kinds = [
        kind
        for kind, colors in layout.rim_colors.items()
        if np.abs(medians - np.array(colors)).max() <= layout.kind_tolerance
    ]
    return kinds[0] if len(kinds) == 1 else None


def _unit_of(frame: Frame, card: Region, layout: TroopBarLayout) -> tuple[UnitIcon, int] | None:
    """The one icon that is in ``card`` and the x of the card it implies; None when no
    icon matches or more than one does."""
    slack = layout.icon_slack
    size = Size(frame.shape[1], frame.shape[0])
    found: list[tuple[UnitIcon, int]] = []
    for icon in layout.icons:
        height, width = icon.template.image.shape[:2]
        region = Region(
            card.x + icon.offset.x - slack,
            card.y + icon.offset.y - slack,
            width + 2 * slack,
            height + 2 * slack,
        )
        try:
            region.require_inside(size)
        except ValueError:
            continue
        match = match_in_region(frame, icon.template, region)
        if (
            match.score >= layout.min_icon_score
            and _mean_abs_diff(frame, icon.template, match.location) <= layout.max_icon_diff
        ):
            found.append((icon, match.location.x - icon.offset.x))
    return found[0] if len(found) == 1 else None


def _read_slot(frame: Frame, index: int, start: int, layout: TroopBarLayout) -> Slot:
    band = layout.band
    card = Region(start - layout.rim_inset, band.y, layout.card_width, band.h)
    kind = _kind_of(frame, start, layout)
    unit = None
    match = _unit_of(frame, card, layout)
    # A picture of one kind on a card of another is a contradiction: no unit then.
    if match is not None and kind is not None and match[0].kind is kind:
        unit = match[0].unit
        # The picture is found to the pixel, the start of the rim only to one or two.
        card = Region(match[1], card.y, card.w, card.h)
    count = None
    if kind in COUNTED_KINDS:
        strip = layout.count_strip
        region = Region(card.x + strip.x, card.y + strip.y, strip.w, strip.h)
        count = read_count(
            region.crop(frame),
            layout.digits,
            layout.multiplier,
            min_score=layout.min_score,
            min_margin=layout.min_margin,
            max_right_slack=layout.count_right_slack,
        )
    return Slot(index, card, kind, unit, count)


def read_troop_bar(frame: Frame, layout: TroopBarLayout) -> TroopBar | None:
    """One read of the bar. None when ``frame`` shows no card (no enemy village). Raises
    ``VisionError`` for a frame of the wrong type or size.
    """
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.ndim != 3
        or frame.shape[2] != 3
    ):
        raise VisionError("frame must be a uint8 BGR image of shape (height, width, 3)")
    if Size(frame.shape[1], frame.shape[0]) != layout.size:
        raise VisionError(
            f"the troop bar layout is for {layout.size} frames, "
            f"not {frame.shape[1]}x{frame.shape[0]}"
        )
    band = layout.band
    slots: list[Slot] = []
    clean = True
    for start, length in _rim_runs(frame, layout):
        if length < _STRAY_MIN:
            continue
        left = start - layout.rim_inset
        if (
            not layout.rim_length[0] <= length <= layout.rim_length[1]
            or left < band.x
            or left + layout.card_width > band.x + band.w
            or (slots and left < slots[-1].rect.x + layout.card_width)
        ):
            clean = False
            continue
        slots.append(_read_slot(frame, len(slots) + 1, start, layout))
    if not slots:
        return None
    return TroopBar(tuple(slots), clean)


def confirm_bar(previous: TroopBar | None, current: TroopBar | None) -> TroopBar | None:
    """What two reads in a row agree on. None unless both are clean and show the same
    number of cards at the same places; a kind, unit, count or selection they read
    differently is None in the result. Two reads that miss the same card agree as well:
    the result is no proof that the bar holds no other card.
    """
    if previous is None or current is None or not (previous.clean and current.clean):
        return None
    if len(previous.slots) != len(current.slots):
        return None
    slots: list[Slot] = []
    for old, new in zip(previous.slots, current.slots, strict=True):
        if abs(old.rect.x - new.rect.x) > _CONFIRM_SHIFT:
            return None
        slots.append(
            Slot(
                new.index,
                new.rect,
                new.kind if old.kind is new.kind else None,
                new.unit if old.unit == new.unit else None,
                new.count if old.count == new.count else None,
                new.selected if old.selected == new.selected else None,
            )
        )
    return TroopBar(tuple(slots))


def format_slot(slot: Slot) -> str:
    """``slot 1: troop archer x5 selected=unknown at 118,641``."""
    parts = [
        f"slot {slot.index}:",
        "unknown" if slot.kind is None else slot.kind.value,
        "unknown" if slot.unit is None else slot.unit,
    ]
    if slot.counted:
        parts.append("x?" if slot.count is None else f"x{slot.count}")
    selected = {None: "unknown", True: "yes", False: "no"}[slot.selected]
    parts.append(f"selected={selected}")
    parts.append(f"at {slot.rect.x},{slot.rect.y}")
    return " ".join(parts)


def format_troop_bar(bar: TroopBar | None) -> list[str]:
    """One line per slot; ``no troop bar`` when there is none."""
    if bar is None:
        return ["no troop bar"]
    lines = [format_slot(slot) for slot in bar.slots]
    if not bar.clean:
        lines.append("unclear: something card-like is no card of the known shape")
    return lines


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
    rim_row = _integer(table["rim_row"], 0, band.h - _RIM_ROWS, f"{where} rim_row")
    rim_inset = _integer(table["rim_inset"], 0, card_width - 1, f"{where} rim_inset")
    length = table["rim_length"]
    if (
        type(length) is not list
        or len(length) != 2
        or any(type(v) is not int for v in length)
        or not _STRAY_MIN <= length[0] <= length[1] <= card_width - rim_inset
    ):
        raise VisionError(
            f"{where} rim_length: must be two integers [shortest, longest] between "
            f"{_STRAY_MIN} and card_width - rim_inset"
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
