"""The cards of the troop bar that a battle has changed. Pure: no I/O, no input.

An untouched card ends in three light rim rows over two dark outline rows at one fixed
height (``troop_bar``). The other forms were measured on the frames of one battle with one
army, in 1200x750:

* selected: the card is drawn about 6.5 % larger around its middle with a white outline,
  whose top is two rows of white five pixels above the bar, and its header a lighter
  blue. Scaled back to the size of an untouched card it is read like one (picture and
  count; the count from a cubic scaling, which keeps the black outline of the digits);
  a picture that does not match so is searched once more, scaled up like the card;
* used up (troop, spell): the same card in grey, with the count "x0";
* deployed (hero, siege machine): the card grows upwards for a health bar and its rim ends
  one row (hero) or three rows (siege machine) lower, in other colours; in grey when the
  ability is used up, the hero is down or the machine is destroyed.

Every form needs its own evidence; a card that shows none of them is not reported. Known
limits: the picture of a deployed card changes, so its unit is not read (the cards keep
their order: ``troop_bar.with_known_units`` carries the unit over from an earlier read).
While the reward popup dims the frame no form matches at all. A hero that is down showed
a dark grey card of the untouched size without a health bar (seven frames in a row at the
end of one battle): no form matches it, so that card is absent from the read, not
unknown, and the bar is still reported clean with one slot fewer. The same holds for
single frames in which a card flashes red, has just turned grey or is still growing. A
caller sees a unit without a slot and leaves it alone. The forms of a deployed and an
untouched hero card differ by one rim row: a frame shifted by a pixel would mix them up
(the window backend takes frames of exactly the layout's size, and an untouched bar
shifted like that is not read at all, so no battle starts on such frames). Other armies,
other siege machines and other heroes may look different.
"""

from dataclasses import dataclass
from functools import partial

import cv2
import numpy as np

from cocbot import scaled
from cocbot.answers import Answers, Same
from cocbot.counters import read_count
from cocbot.event_header import event_count
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.icon_search import may_match, unit_of
from cocbot.scaled_rims import best_kind, find_grown, rim_matches
from cocbot.troop_bar_layout import (
    COUNTED_KINDS,
    EVENT_UNITS,
    KIND_ROWS,
    RIM_ROWS,
    CardState,
    SlotKind,
    TroopBarLayout,
    UnitIcon,
)
from cocbot.vision import Template, difference, match_in_region

# A column belongs to the rim of a coloured card when the outline is dark, the rim is
# light and much lighter than the outline (max channel; relative, because the haze right
# after the clouds lifts all of it).
_RIM_MIN = 110
_OUTLINE_MAX = 80
_RIM_CONTRAST = 70
_OUTLINE_STEP = 40
# The same for a grey card, whose rim is much darker (47 to 82 were measured, over an
# outline of 1 to 23): every channel of a rim pixel is the same within _GREY_SPREAD.
_GREY_SPREAD = 8
_GREY_RIM_MIN = 38
_GREY_OUTLINE_MAX = 30
_GREY_CONTRAST = 30
_GREY_STEP = 15
# So much less is enough in a scaled picture, whose rows are a mix of two of these.
_SOFT = 0.75
_SOFT_RIM_MIN = 100
# The part of a rim run (from its start) whose colours tell the kind of the card.
_KIND_PROBE = (4, 40)
# A grey card is grey all over: this share of its inside has no colour.
_GREY_INSIDE = 0.9
# The text of a grey card has about half the brightness of white (146 was measured).
_GREY_GAIN = 2.0
# The rim of a grey card starts further right than that of the untouched card: its
# picture lies 1 to 3 pixels left of the place the rim gives (dragon army, 2026-12-21:
# the used-up Earthquake spell 3, beyond ``icon_slack``, so it was not named and the
# bot never saw its last spell go out). Its picture is searched this much further.
_GREY_SLACK = 2

# The rim of a deployed card: how many rows lower it ends than that of an untouched card,
# how far right of the left edge of the untouched card it starts (7 or 8 were measured for
# heroes, 5 for the siege machine), and its colours ([b, g, r], top to bottom).
_DEPLOYED_RIMS: dict[SlotKind, tuple[int, int, tuple[tuple[int, int, int], ...]]] = {
    SlotKind.HERO: (1, 8, ((129, 57, 60), (139, 59, 63), (119, 45, 48))),
    SlotKind.SIEGE: (3, 5, ((202, 182, 86), (142, 120, 60), (150, 127, 63))),
}
# Two forms of one card lie at most this far apart in a scaled picture.
_SAME_CARD = 6
# In a small 16:9 picture the soft lower edge of a deployed card may pass for the rim of an
# untouched one that starts 8 pixels further right.
_SAME_WIDE_CARD = 14
# The white outline of a selected card. Its top: two rows, this many pixels above the bar,
# white over this many columns (69 to 75 were measured).
_WHITE = 250
_SELECTED_RISE = 5
_SELECTED_TOP_RUN = (60, 82)
# A card of the clan castle has the badge of the clan in its header, whose shadow hides the
# left part of that line: 42 columns up to the right corner were left (2026-12-24). The line
# is then taken as long as it is without the badge; the two sides have to prove the card.
_BADGE_TOP_RUN = (36, 59)
_WHOLE_TOP_RUN = 72
# The looser look for that line (``shows_white_line``). 15 selected cards that the reader
# missed in 609 pictures of the countdown (JPEG) had 75 or 77 such columns, one that was
# growing 81 (lossless); no picture without a selected card had 20. The badge leaves 42.
_NEARLY_WHITE = 200
_LOOSE_TOP_RUN = 30
# Its sides: columns that are white on at least this many of the rows of the card (76 to
# 100 were measured; 41 where the picture of the Overgrowth spell hangs over the left
# side), this far apart (80 or 81; a card that is still growing: up to 84).
_SELECTED_SIDE = 35
_SELECTED_SPAN = (79, 82)
_SELECTED_SEARCH = 8
# In a scaled picture the line is softer (``_NEARLY_WHITE``) and up to two pixels wider.
_SCALED_SPAN = (78, 84)
# The outline box of a selected card is this high; its left side lies this far left of
# the place of the untouched card, and its kind rim two rows lower.
_SELECTED_HEIGHT = 110
_SELECTED_INSET = 2
_SELECTED_SHIFT = 2
# The art of a selected card is drawn this much larger around the middle of its outline
# box. Scaled back, the art of the selected Archer Queen missed the icon limits (score
# 0.91, difference 14.6 over 14); her picture scaled up to the frame matched it (0.97,
# 8.3), and so did every other unit seen selected (0.94 or more). The scaled picture is
# searched this many pixels around its place (4 off at most were measured).
_SELECTED_SCALE = 1.065
_SELECTED_ICON_SEARCH = 5


@dataclass(frozen=True)
class FoundCard:
    """A card in one of the forms of this module, at the place of the untouched card."""

    rect: Region
    state: CardState
    kind: SlotKind | None
    unit: str | None
    count: int | None


def _runs(mask: np.ndarray, offset: int) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    return [
        (offset + int(start), int(stop - start))
        for start, stop in zip(edges[::2], edges[1::2], strict=True)
    ]


def rim_runs(
    frame: Frame, layout: TroopBarLayout, shift: int = 0, *, grey: bool = False
) -> list[tuple[int, int]]:
    """(first frame column, length) of every run of rim columns in the band.

    ``shift`` rows below the place of the rim of an untouched card; ``grey`` looks for
    the rim of a grey card instead of a coloured one.
    """
    band = layout.band
    top = band.y + layout.rim_row + shift
    if top + RIM_ROWS > frame.shape[0]:
        return []
    pixels = frame[top : top + RIM_ROWS, band.x : band.x + band.w]
    rows = pixels.max(axis=2).astype(np.int16)
    outline = rows[4]
    # The first rim row is a highlight on some cards and covered by a button on others.
    light = np.minimum(rows[1], rows[2])
    soft = _SOFT if scaled.active() else 1.0
    if grey:
        spread = (rows - pixels.min(axis=2))[:KIND_ROWS].max(axis=0)
        # A deployed card has one outline row only; below it the map shows through the bar.
        dark = np.minimum(rows[3], outline)
        rim = (
            (spread <= _GREY_SPREAD)
            & (scaled.allowed(dark) <= _GREY_OUTLINE_MAX)
            & (np.minimum(light, rows[0]) >= soft * _GREY_RIM_MIN)
            & (light - dark >= soft * _GREY_CONTRAST)
            & (np.maximum(rows[3], outline) <= light - soft * _GREY_STEP)
        )
    else:
        rim = (
            (outline <= _OUTLINE_MAX)
            & (np.minimum(light, rows[0]) >= (_RIM_MIN if soft == 1 else _SOFT_RIM_MIN))
            & (light - outline >= _RIM_CONTRAST)
            & (rows[3] <= light - _OUTLINE_STEP)
        )
    return _runs(rim, band.x)


def rim_colors_match(
    frame: Frame,
    start: int,
    y: int,
    colors: tuple[tuple[int, int, int], ...],
    tolerance: int,
) -> bool:
    """Whether the rim rows from ``y`` on, right of ``start``, have ``colors``."""
    if scaled.active():
        return rim_matches(frame, (start + _KIND_PROBE[0], start + _KIND_PROBE[1]), y, colors)
    probe = frame[y : y + len(colors), start + _KIND_PROBE[0] : start + _KIND_PROBE[1]]
    if probe.shape[0] != len(colors) or probe.shape[1] == 0:
        return False
    medians = np.median(probe, axis=1)
    return bool(np.abs(medians - np.array(colors)).max() <= tolerance)


def kind_of(frame: Frame, start: int, layout: TroopBarLayout) -> SlotKind | None:
    """The kind whose rim colours an untouched card with a rim run at ``start`` has."""
    y = layout.band.y + layout.rim_row
    if scaled.active():
        columns = (start + _KIND_PROBE[0], start + _KIND_PROBE[1])
        return best_kind(frame, columns, y, layout.rim_colors)
    kinds = [
        kind
        for kind, colors in layout.rim_colors.items()
        if rim_colors_match(frame, start, y, colors, layout.kind_tolerance)
    ]
    return kinds[0] if len(kinds) == 1 else None


# What the headers of the cards said, by their pixels.
_counts: Answers[int | None] = Answers(400)


def count_of(card: Frame, layout: TroopBarLayout, gain: float = 1.0) -> int | None:
    """The count "xN" in the header of ``card`` (an image of one untouched-size card)."""
    strip = layout.count_strip.crop(card)
    if gain != 1.0:
        strip = np.clip(strip.astype(np.float32) * gain, 0, 255).astype(np.uint8)
    read = partial(
        read_count,
        strip,
        layout.digits,
        layout.multiplier,
        min_score=layout.min_score,
        min_margin=layout.min_margin,
        max_right_slack=layout.count_right_slack,
    )
    if not scaled.active():
        return read()
    return _counts.of((Same(layout), strip.shape, strip.tobytes()), read)


def _count_lower(card: Frame, layout: TroopBarLayout) -> int | None:
    """``count_of`` a selected card moved down by parts of a row. The "6" is one row higher
    than the other digits: live 27.12.2026 on a 16:9 screen it touched the top of the strip
    and counted as cut off (a "2" and a "5" too, less often). One whole row lower the
    white rim gets into the strip. Live 30.12.2026 at 16:10: the "1" of the last Rage Spell
    between two columns kept its outline under too few of them; two spells stayed at home."""
    size = (card.shape[1], card.shape[0])
    found = set()
    for down in (0.35, 0.5, 0.65):
        move = np.array(((1, 0, 0), (0, 1, down)), dtype=np.float32)
        moved = cv2.warpAffine(
            card, move, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
        )
        found.add(count_of(moved, layout))
    found.discard(None)
    return found.pop() if len(found) == 1 else None


def _white() -> int:
    return _NEARLY_WHITE if scaled.active() else _WHITE


def _card_rect(left: int, layout: TroopBarLayout) -> Region | None:
    band = layout.band
    if left < band.x or left + layout.card_width > band.x + band.w:
        return None
    return Region(left, band.y, layout.card_width, band.h)


def _selected_box(
    frame: Frame, layout: TroopBarLayout, start: int, length: int
) -> tuple[int, int] | None:
    """Left and right side of the white outline whose top is the run at ``start``."""
    band = layout.band
    top = band.y - _SELECTED_RISE
    if start < 0:
        return None
    x0 = max(0, start - _SELECTED_SEARCH)
    x1 = min(frame.shape[1], start + length + _SELECTED_SEARCH)
    darkest = frame[top : band.y + band.h, x0:x1].min(axis=2)
    span = _SCALED_SPAN if scaled.active() else _SELECTED_SPAN
    # A side that falls between two columns shares its white with both, and neither is
    # really white: the left side of the first card with two kinds of troops in the bar.
    for limit in (_white(), _NEARLY_WHITE):
        sides = np.flatnonzero((darkest >= limit).sum(axis=0) >= _SELECTED_SIDE)
        if len(sides) < 2:
            continue
        left, right = x0 + int(sides[0]), x0 + int(sides[-1])
        if left >= start or right < start + length - 1:
            continue
        if span[0] <= right - left <= span[1]:
            return left, right
    return None


def _read_selected(frame: Frame, layout: TroopBarLayout, left: int, right: int) -> FoundCard | None:
    band = layout.band
    top = band.y - _SELECTED_RISE
    rect = _card_rect(left + _SELECTED_INSET, layout)
    if rect is None or left < 1 or top + _SELECTED_HEIGHT > frame.shape[0]:
        return None
    # The two lower rim rows of the kind are below the white line; the top one is under it.
    y = band.y + layout.rim_row + _SELECTED_SHIFT + 1
    start = rect.x + layout.rim_inset
    lower = {kind: colors[1:] for kind, colors in layout.rim_colors.items()}
    if scaled.active():
        kind = best_kind(frame, (start + _KIND_PROBE[0], start + _KIND_PROBE[1]), y, lower)
    else:
        kinds = [
            kind
            for kind, colors in lower.items()
            if rim_colors_match(frame, start, y, colors, layout.kind_tolerance)
        ]
        kind = kinds[0] if len(kinds) == 1 else None
    box = frame[top : top + _SELECTED_HEIGHT, left - 1 : right]
    size = (layout.card_width, band.h)
    card = cv2.resize(box, size, interpolation=cv2.INTER_AREA)
    slack = layout.icon_slack
    canvas = np.zeros((band.h + 2 * slack, layout.card_width + 2 * slack, 3), np.uint8)
    canvas[slack : slack + band.h, slack : slack + layout.card_width] = card
    match = unit_of(canvas, Point(slack, slack), layout)
    icon = match[0] if match is not None else _scaled_icon(frame, layout, left, right)
    if icon is not None and icon.unit in EVENT_UNITS:
        kind = icon.kind  # its rim says nothing
    unit = None
    if icon is not None and kind is not None and icon.kind is kind:
        unit = icon.unit
    count = None
    if kind in COUNTED_KINDS:
        # Scaled by area, the thin black outline below the digits fades: the "x7" of the
        # selected Balloon card kept its shadow under 5 of 9 columns, too few for a
        # digit. Cubic scaling keeps the edges (7 of 9) and read every count of the
        # selected cards of three battles that the area scaling read, and more.
        large = cv2.resize(box, size, interpolation=cv2.INTER_CUBIC)
        event = icon is not None and icon.unit in EVENT_UNITS
        read = partial(count_of, layout=layout)
        count = event_count(large, read) if event else read(large)
        if count is None:
            lower = partial(_count_lower, layout=layout)
            count = event_count(large, lower) if event else lower(large)
    return FoundCard(rect, CardState.SELECTED, kind, unit, count)


def _enlarged(icon: UnitIcon) -> Frame:
    height, width = icon.template.image.shape[:2]
    size = (round(width * _SELECTED_SCALE), round(height * _SELECTED_SCALE))
    return cv2.resize(icon.template.image, size, interpolation=cv2.INTER_CUBIC)


def _scaled_icon(frame: Frame, layout: TroopBarLayout, left: int, right: int) -> UnitIcon | None:
    """The one icon whose picture, scaled like the art of a selected card, is in the
    outline box from ``left`` to ``right``; None when none or more than one is."""
    size = Size(frame.shape[1], frame.shape[0])
    middle_x = (left + right) / 2
    middle_y = layout.band.y - _SELECTED_RISE + _SELECTED_HEIGHT / 2
    search = _SELECTED_ICON_SEARCH
    places: list[tuple[UnitIcon, Template, Region]] = []
    for icon in layout.icons:
        image = scaled.kept(icon.template.image, "selected", partial(_enlarged, icon))
        template = Template(icon.template.name, image)
        x = middle_x + (icon.offset.x - layout.card_width / 2) * _SELECTED_SCALE
        y = middle_y + (icon.offset.y - layout.band.h / 2) * _SELECTED_SCALE
        region = Region(
            int(x) - search,
            int(y) - search,
            image.shape[1] + 2 * search,
            image.shape[0] + 2 * search,
        )
        try:
            region.require_inside(size)
        except ValueError:
            continue
        places.append((icon, template, region))
    found: list[UnitIcon] = []
    for icon, template, region in may_match(frame, places, layout.min_icon_score):
        match = match_in_region(frame, template, region)
        if (
            match.score >= layout.min_icon_score
            and difference(frame, template, match) <= layout.max_icon_diff
        ):
            found.append(icon)
    return found[0] if len(found) == 1 else None


def find_selected(frame: Frame, layout: TroopBarLayout) -> list[FoundCard]:
    """Every card with the white outline of a selected card."""
    band = layout.band
    top = band.y - _SELECTED_RISE
    if top < 0:
        return []
    white = frame[top : top + 2, band.x : band.x + band.w].min(axis=2) >= _white()
    found: list[FoundCard] = []
    for start, length in _runs(white.any(axis=0), band.x):
        if _BADGE_TOP_RUN[0] <= length <= _BADGE_TOP_RUN[1]:
            start, length = start + length - _WHOLE_TOP_RUN, _WHOLE_TOP_RUN
        if not _SELECTED_TOP_RUN[0] <= length <= _SELECTED_TOP_RUN[1]:
            continue
        box = _selected_box(frame, layout, start, length)
        card = None if box is None else _read_selected(frame, layout, *box)
        if card is not None:
            found.append(card)
    return found


def shows_white_line(frame: Frame, card_top: int) -> bool:
    """Whether something like the white top line of a selected card is above the cards.

    Looser than ``find_selected``, for a caller that must not miss one: a compressed
    picture or a card that is still growing has a line the reader does not take. ``card_top``
    is the top of the untouched cards. White ground right above the bar gives True as well.
    """
    top = card_top - _SELECTED_RISE
    if top < 0:
        return False
    white = frame[top : top + 2].min(axis=2) >= _NEARLY_WHITE
    return any(length >= _LOOSE_TOP_RUN for _start, length in _runs(white.any(axis=0), 0))


def _is_grey_inside(frame: Frame, rect: Region) -> bool:
    inside = frame[rect.y + 10 : rect.y + rect.h - 12, rect.x + 6 : rect.x + rect.w - 6]
    spread = inside.max(axis=2).astype(np.int16) - inside.min(axis=2)
    return float((spread <= _GREY_SPREAD).mean()) >= _GREY_INSIDE


def _with_grown(frame: Frame, layout: TroopBarLayout, found: list[FoundCard]) -> list[FoundCard]:
    """``found`` and the deployed cards of a scaled picture, told by their height."""
    cards: list[FoundCard] = []
    for rect, kind, grey in find_grown(frame, layout):
        apart = all(abs(card.rect.x - rect.x) >= layout.card_width // 2 for card in cards)
        if apart and (not grey or _is_grey_inside(frame, rect)):
            state = CardState.SPENT if grey else CardState.DEPLOYED
            cards.append(FoundCard(rect, state, kind, None, None))
    # The same card in grey looks like a used-up one too.
    return prefer_named(found, cards)


def prefer_named(cards: list[FoundCard], grown: list[FoundCard]) -> list[FoundCard]:
    """``cards`` and the deployed ``grown`` ones, one form at each place. The map right above
    an untouched card can look like the top of a taller one (a tree, 25.12.), but the
    picture of a deployed card is never read as a unit: a card with a unit is not deployed."""

    near = _SAME_WIDE_CARD if scaled.wide() else _SAME_CARD

    def clash(one: FoundCard, others: list[FoundCard]) -> bool:
        return any(abs(one.rect.x - other.rect.x) <= near for other in others)

    named = [card for card in cards if card.unit is not None]
    out = [card for card in grown if not clash(card, named)]
    return [card for card in cards if not clash(card, out)] + out


def _cards_at(
    frame: Frame, layout: TroopBarLayout, shift: int, inset: int, *, grey: bool
) -> list[tuple[int, Region]]:
    """(start of the rim run, place of the card) of every rim of a card's length."""
    cards: list[tuple[int, Region]] = []
    for start, length in rim_runs(frame, layout, shift, grey=grey):
        if not layout.rim_length[0] <= length <= layout.rim_length[1]:
            continue
        rect = _card_rect(start - inset, layout)
        if rect is not None:
            cards.append((start, rect))
    return cards


def find_used(frame: Frame, layout: TroopBarLayout) -> list[FoundCard]:
    """Every grey card (used up, spent) and every coloured deployed card."""
    found: list[FoundCard] = []
    for _start, rect in _cards_at(frame, layout, 0, layout.rim_inset, grey=True):
        if not _is_grey_inside(frame, rect):
            continue
        match = unit_of(frame, Point(rect.x, rect.y), layout, grey=True, extra=_GREY_SLACK)
        kind = unit = count = None
        if match is not None and match[0].kind in COUNTED_KINDS:
            kind, unit = match[0].kind, match[0].unit
            rect = Region(match[1], rect.y, rect.w, rect.h)
        # Only "x0" is accepted: a grey card with anything else in its header is unknown.
        if count_of(rect.crop(frame), layout, _GREY_GAIN) == 0:
            count = 0
        found.append(FoundCard(rect, CardState.EMPTY, kind, unit, count))
    if scaled.active():
        return _with_grown(frame, layout, found)
    y = layout.band.y + layout.rim_row
    for kind, (shift, inset, colors) in _DEPLOYED_RIMS.items():
        for start, rect in _cards_at(frame, layout, shift, inset, grey=False):
            if rim_colors_match(frame, start, y + shift, colors, layout.kind_tolerance):
                found.append(FoundCard(rect, CardState.DEPLOYED, kind, None, None))
        for _start, rect in _cards_at(frame, layout, shift, inset, grey=True):
            if _is_grey_inside(frame, rect):
                found.append(FoundCard(rect, CardState.SPENT, kind, None, None))
    return found
