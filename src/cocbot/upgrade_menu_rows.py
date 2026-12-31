"""The boxes of the builder menu's list: rows, section headers and the cut rows at both
edges. Pure: reads one frame (checked by ``upgrade_menu_vision``), no input, no state.

A row lies between two dark borders (SEPARATOR_X almost wholly dark). Two kinds of rows
break that rule and are mended here: a row of an upgrade in progress, whose dark lower
half may read as a border (``_join_busy``), and a blue "New" row under its moving light
shimmer, which lights the left end of the borders around it so that two rows and the gap
between them read as one box (``_split_sheen``). A busy row's bar, dark where it is not
yet filled, is told from a border by the black row every border holds.
"""

from dataclasses import dataclass

import cv2
import numpy as np

from cocbot import scaled
from cocbot.geometry import Frame
from cocbot.upgrade_menu_layout import (
    BORDER_BLACK,
    BUSY_HEIGHT,
    BUSY_SPLIT,
    HEADER_ABOVE,
    HEADER_AREA,
    HEADER_BELOW,
    LIST_BOTTOM,
    LIST_TOP,
    MIN_SPAN,
    ROW_HEIGHT,
    SEPARATOR_MAX,
    SEPARATOR_SHARE,
    SEPARATOR_X,
    SHEEN_SHARE,
    SHEEN_X,
    TEXT_MAX_DIFF,
    TEXT_MIN_SCORE,
    WHITE_LINE_DEPTH,
    WHITE_LINE_MIN,
    WHITE_LINE_SHARE,
    WHITE_LINE_X,
)
from cocbot.upgrade_vision import template

# In a scaled picture no pixel of a border is on a limit of its own: the empty part of the
# bar of an upgrade in progress (72 to 76 on 25.12.) must stay lighter than a border.
SCALED_SEPARATOR_MAX = 68
# A border that lies between two rows of pixels is mixed with what is beside it and as light as
# that bar, but a narrow dark line: this much darker than a row at most VALLEY_ROWS above it and
# one below it. The bar is even over many rows.
VALLEY_MAX, VALLEY_DEPTH, VALLEY_ROWS = 90, 12, 2
# So many rows of a dark bar in a row may be lit by the feet of the letters (three seen).
FEET_ROWS = 4


@dataclass(frozen=True)
class RowBox:
    """A row's box between two borders. ``partial``: cut by an edge of the list (its
    upper border is hidden under the title bar, or its lower one below the fade)."""

    top: int
    bottom: int
    selected: bool = False
    partial: bool = False
    header: bool = False
    # A header's section: SUGGESTED or OTHER.
    section: str = ""


# The section headers (``MenuRow.name_id`` of a header row) and their templates.
SUGGESTED, OTHER = "suggested", "other"
_HEADER_TEMPLATES = {SUGGESTED: "menu/header_suggested_en.png", OTHER: "menu/header_more_en.png"}


def _headers(frame: Frame) -> list[tuple[int, str]]:
    """The upper y and the section of every section header that is fully inside the list."""
    tops = []
    for section, name in _HEADER_TEMPLATES.items():
        tpl = template(name)
        area = HEADER_AREA.crop(frame)
        image = scaled.fitted(area, tpl.image)
        height, width = image.shape[:2]
        result = cv2.matchTemplate(area, image, cv2.TM_CCOEFF_NORMED)
        for y, x in zip(*np.nonzero(result >= TEXT_MIN_SCORE), strict=True):
            if scaled.difference(area[y : y + height, x : x + width], image) <= TEXT_MAX_DIFF:
                tops.append((HEADER_AREA.y + int(y) + scaled.offset(image, tpl.image)[1], section))
    merged: list[tuple[int, str]] = []
    for y, section in sorted(tops):
        if not merged or y - merged[-1][0] > 4:
            merged.append((y, section))
        elif merged[-1][1] != section:
            merged[-1] = (merged[-1][0], "")  # both templates at one place: no section
    return merged


def _white_rows(frame: Frame, top: int, bottom: int) -> list[int]:
    band = frame[top : bottom + 1, WHITE_LINE_X[0] : WHITE_LINE_X[1]]
    share = (band.min(axis=2) >= WHITE_LINE_MIN).mean(axis=1)
    return [top + int(y) for y in np.nonzero(share >= WHITE_LINE_SHARE)[0]]


def _dark_share(frame: Frame, xs: tuple[int, int]) -> np.ndarray:
    """Per frame row: the share of ``xs`` that is dark (border colour)."""
    light = frame[:, xs[0] : xs[1]].max(axis=2)
    if not scaled.active():
        return (light < SEPARATOR_MAX).mean(axis=1)
    padded = np.pad(light.astype(np.int16), ((VALLEY_ROWS, VALLEY_ROWS), (0, 0)), "edge")
    rows, steps = len(light), range(1, VALLEY_ROWS + 1)
    above = np.max([padded[VALLEY_ROWS - n : VALLEY_ROWS - n + rows] for n in steps], axis=0)
    below = np.max([padded[VALLEY_ROWS + n : VALLEY_ROWS + n + rows] for n in steps], axis=0)
    line = (light < VALLEY_MAX) & (np.minimum(above, below) >= light + VALLEY_DEPTH)
    return ((light < SCALED_SEPARATOR_MAX) | line).mean(axis=1)


def _split_sheen(spans: list[tuple[int, int]], sheen: np.ndarray) -> list[tuple[int, int]]:
    """``spans`` with every box that a shimmer joined split again at its hidden borders
    (the rows whose SHEEN_X is wholly dark). A box of a row's height is kept. A taller or
    lower box is split only when every piece is
    either a whole row (ROW_HEIGHT) or a gap too low for a row (< MIN_SPAN), at least one
    a whole row: the town hall row (85 px, its own dark rows inside) and the low rows of
    upgrades in progress stay as they are, and a box that does not split cleanly stays
    whole (too tall: read as a cut, untouchable). Cut boxes at the list's edges are kept."""
    out: list[tuple[int, int]] = []
    for top, bottom in spans:
        height = bottom - top + 1
        if top == LIST_TOP or bottom == LIST_BOTTOM - 1 or ROW_HEIGHT[0] <= height <= ROW_HEIGHT[1]:
            out.append((top, bottom))
            continue
        pieces, start = [], top
        for y in range(top, bottom + 1):
            if sheen[y] >= SHEEN_SHARE:
                if y > start:
                    pieces.append((start, y - 1))
                start = y + 1
        if start <= bottom:
            pieces.append((start, bottom))
        heights = [b - t + 1 for t, b in pieces]
        whole = [ROW_HEIGHT[0] <= h <= ROW_HEIGHT[1] for h in heights]
        if any(whole) and all(w or h < MIN_SPAN for w, h in zip(whole, heights, strict=True)):
            out.extend(pieces)
        else:
            out.append((top, bottom))
    return out


def _black(frame: Frame) -> np.ndarray:
    """Per frame row: whether it is black, as a real border is in one of its rows."""
    band = frame[:, SEPARATOR_X[0] : SEPARATOR_X[1]].max(axis=2)
    return (band < BORDER_BLACK).mean(axis=1) >= 0.5


def _join_busy(
    spans: list[tuple[int, int]], first_header: int, dark: np.ndarray, black: np.ndarray
) -> list[tuple[int, int]]:
    """``spans`` with every row of an upgrade in progress whole. The dark part of its bar
    may read as a border: on p1_busy2 the queen's row 110..143 broke at 130..131 into
    110..129 and 132..143; on busy3top the cannon's (its upgrade just started) at 130..131
    and 133 into three. Spans above the first header, none of them the cut strip at the
    list's top nor of busy height itself, split by at most BUSY_SPLIT dark rows with no
    black row among them and together of busy height, are one row; the most of them that
    make one are taken. A low span whose dark rows below reach down to a border with no
    black row among them (a bar dark down to its lower edge) takes them in when that
    makes it a busy row; up to FEET_ROWS rows of the bar that are not dark (the feet of the
    letters, live 22.12.: y 267 of the fifth row 243..277, just started; live 31.12.:
    y 310..312 of the sixth row 289..321) do not end it."""
    low = [top > LIST_TOP and bottom - top + 1 < BUSY_HEIGHT[0] for top, bottom in spans]
    out: list[tuple[int, int]] = []
    i = 0
    while i < len(spans):
        top, bottom = spans[i]
        last = i
        for j in range(i + 1, len(spans)):
            gap = black[spans[j - 1][1] + 1 : spans[j][0]]
            if not (low[i] and low[j] and spans[j][1] < first_header):
                break
            if len(gap) > BUSY_SPLIT or gap.any() or spans[j][1] - top + 1 > BUSY_HEIGHT[1]:
                break
            if spans[j][1] - top + 1 >= BUSY_HEIGHT[0]:
                last = j
        bottom = spans[last][1]
        if low[i] and last == i and bottom < first_header:
            end = bottom
            while end + 2 < first_header and not black[end + 1]:
                ahead = range(end + 1, min(end + 2 + FEET_ROWS, first_header))
                step = next((y for y in ahead if dark[y] or black[y]), None)
                if step is None or black[step]:
                    break
                end = step
            if black[end + 1] and BUSY_HEIGHT[0] <= end - top + 1 <= BUSY_HEIGHT[1]:
                bottom = end
        out.append((top, bottom))
        i = last + 1
    return out


def row_boxes(frame: Frame) -> list[RowBox]:
    """The boxes of the list from top to bottom: rows, section headers and the cut rows at
    both edges. A span between two dark borders that holds a header (or is the inside of
    one) is no row; a selected row has a white border instead of the dark one."""
    dark = _dark_share(frame, SEPARATOR_X) >= SEPARATOR_SHARE
    if scaled.active():
        # Mixed with the dark frame above the list, not a border: with it a cut row was no
        # longer one at the edge, and so a whole one.
        dark[LIST_TOP] = False
    spans: list[tuple[int, int]] = []
    start = LIST_TOP
    for y in range(LIST_TOP, LIST_BOTTOM):
        if dark[y]:
            if y > start:
                spans.append((start, y - 1))
            start = y + 1
    if start < LIST_BOTTOM:
        spans.append((start, LIST_BOTTOM - 1))
    sheen_share = _dark_share(frame, SHEEN_X)
    spans = _split_sheen(spans, sheen_share)
    sheen = sheen_share >= SHEEN_SHARE
    headers = _headers(frame)
    first_header = headers[0][0] - HEADER_ABOVE if headers else LIST_TOP
    spans = _join_busy(spans, first_header, dark, _black(frame))
    boxes = [
        RowBox(y - HEADER_ABOVE, y + HEADER_BELOW, header=True, section=section)
        for y, section in headers
    ]
    for top, bottom in spans:
        # The inside of a header lies within its box; a busy row may end right above it.
        if bottom - top + 1 < ROW_HEIGHT[0] and any(
            y - HEADER_ABOVE - 2 <= top and bottom <= y + HEADER_BELOW + 2 for y, _ in headers
        ):
            continue
        at_top, at_bottom = top == LIST_TOP, bottom == LIST_BOTTOM - 1
        if bottom - top + 1 < MIN_SPAN and not (at_top or at_bottom):
            continue
        white = _white_rows(frame, top, bottom)
        # Between two Crafting Stations the gap above the row belongs to its box too: 8 px
        # (live 23.12., "Wall x 159"). Then both white lines must frame a row's height.
        selected = bool(white) and (
            white[0] - top < WHITE_LINE_DEPTH
            or (
                white[0] - top < MIN_SPAN and ROW_HEIGHT[0] <= white[-1] - white[0] <= ROW_HEIGHT[1]
            )
        )
        if selected:
            # The border lies on the row's upper edge: the content starts below it.
            top = white[0] + 1
            below = _below_selected(white, top, bottom, sheen)
            if below is not None:
                # The row under it was joined to it: both are boxes of their own.
                boxes.append(RowBox(top, below[0], True))
                boxes.append(RowBox(below[1], bottom, partial=at_bottom))
                continue
            # What is left below its lower edge is the gap to the next row, too low for a row
            # of its own (8 px above a Crafting Station, live 22.12., "Wall x 87").
            if bottom - white[-1] < MIN_SPAN and white[-1] - top > MIN_SPAN:
                bottom = white[-1]
        boxes.append(RowBox(top, bottom, selected, partial=at_top or at_bottom))
    return sorted(boxes, key=lambda box: box.top)


def _below_selected(
    white: list[int], top: int, bottom: int, sheen: np.ndarray
) -> tuple[int, int] | None:
    """(the selected row's last row, the first row of the row below it) when the box of a
    selected row starting at ``top`` holds the row below it as well; else None.

    The white border of a selected row takes the place of its dark lower border, so only
    the one dark row of the next row's upper border is left between them. Right above the
    town hall row the glow of its icon lights that row's left end below SEPARATOR_SHARE
    (live 21.12., "Wall x 211" selected: 0.86..0.88; its SHEEN_X wholly dark): the two
    rows read as one box of 150 px and neither was read. Split where SHEEN_X is wholly
    dark within WHITE_LINE_DEPTH below the lower white line, when the row above it has a
    selected row's height and the rest is no gap."""
    lower = [y for y in white if y - top >= ROW_HEIGHT[0] - WHITE_LINE_DEPTH]
    if not lower:
        return None
    end = lower[0]
    while end + 1 in white:
        end += 1
    if not ROW_HEIGHT[0] <= end - top + 1 <= ROW_HEIGHT[1]:
        return None
    for y in range(end + 1, min(end + WHITE_LINE_DEPTH, bottom) + 1):
        if sheen[y] and bottom - y >= MIN_SPAN:
            return end, y + 1
    return None
