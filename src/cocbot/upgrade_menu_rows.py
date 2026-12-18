"""The boxes of the builder menu's list: rows, section headers and the cut rows at both
edges. Pure: reads one frame (checked by ``upgrade_menu_vision``), no input, no state.

A row lies between two dark borders (SEPARATOR_X almost wholly dark). Two kinds of rows
break that rule and are mended here: a row of an upgrade in progress, whose dark lower
half may read as a border (``_join_busy``), and a blue "New" row under its moving light
shimmer, which lights the left end of the borders around it so that two rows and the gap
between them read as one box (``_split_sheen``).
"""

from dataclasses import dataclass

import cv2
import numpy as np

from cocbot.geometry import Frame
from cocbot.upgrade_menu_layout import (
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
        result = cv2.matchTemplate(HEADER_AREA.crop(frame), tpl.image, cv2.TM_CCOEFF_NORMED)
        for y, x in zip(*np.nonzero(result >= TEXT_MIN_SCORE), strict=True):
            loc_y = HEADER_AREA.y + int(y)
            patch = frame[loc_y : loc_y + tpl.image.shape[0], HEADER_AREA.x + int(x) :][
                :, : tpl.image.shape[1]
            ]
            if float(cv2.absdiff(patch, tpl.image).mean()) <= TEXT_MAX_DIFF:
                tops.append((loc_y, section))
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
    return (frame[:, xs[0] : xs[1]].max(axis=2) < SEPARATOR_MAX).mean(axis=1)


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


def _join_busy(spans: list[tuple[int, int]], first_header: int) -> list[tuple[int, int]]:
    """``spans`` with every row of an upgrade in progress whole. The lower half of such a
    row is a dark band (73..78, the border limit is 75): on p1_busy2 the queen's row
    110..143 broke at 130..131 into 110..129 and 132..143. Two spans above the first
    header, neither of them the cut strip at the list's top nor a full busy row itself,
    split by at most BUSY_SPLIT dark rows and together of busy height, are one row."""
    joined: list[tuple[int, int]] = []
    for top, bottom in spans:
        if joined:
            prev_top, prev_bottom = joined[-1]
            if (
                prev_top > LIST_TOP
                and bottom < first_header
                and top - prev_bottom - 1 <= BUSY_SPLIT
                and prev_bottom - prev_top + 1 < BUSY_HEIGHT[0]
                and bottom - top + 1 < BUSY_HEIGHT[0]
                and BUSY_HEIGHT[0] <= bottom - prev_top + 1 <= BUSY_HEIGHT[1]
            ):
                joined[-1] = (prev_top, bottom)
                continue
        joined.append((top, bottom))
    return joined


def row_boxes(frame: Frame) -> list[RowBox]:
    """The boxes of the list from top to bottom: rows, section headers and the cut rows at
    both edges. A span between two dark borders that holds a header (or is the inside of
    one) is no row; a selected row has a white border instead of the dark one."""
    dark = _dark_share(frame, SEPARATOR_X) >= SEPARATOR_SHARE
    spans: list[tuple[int, int]] = []
    start = LIST_TOP
    for y in range(LIST_TOP, LIST_BOTTOM):
        if dark[y]:
            if y > start:
                spans.append((start, y - 1))
            start = y + 1
    if start < LIST_BOTTOM:
        spans.append((start, LIST_BOTTOM - 1))
    spans = _split_sheen(spans, _dark_share(frame, SHEEN_X))
    headers = _headers(frame)
    spans = _join_busy(spans, headers[0][0] - HEADER_ABOVE if headers else LIST_TOP)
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
        selected = bool(white) and white[0] - top < WHITE_LINE_DEPTH
        if selected:
            # The border lies on the row's upper edge: the content starts below it.
            top = white[0] + 1
            if bottom - white[-1] < WHITE_LINE_DEPTH and white[-1] - top > MIN_SPAN:
                bottom = white[-1]
        boxes.append(RowBox(top, bottom, selected, partial=at_top or at_bottom))
    return sorted(boxes, key=lambda box: box.top)
