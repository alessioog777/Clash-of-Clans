"""Cards of an event: extra troops that lie in the bar beside the army for a few days.

A light band runs over such a card all the time. The colours of its rim, by which every other
card is found and told, change with it, and a part of the rim is missed. So an event card is
found by its picture alone, and the runs of rim that belong to it are left out.

Seen since 28.12.2026: 30 cardboard P.E.K.K.As. Until then every attack was broken off with
"the troop bar could not be read".
"""

import numpy as np

from cocbot import scaled
from cocbot.event_header import dark_header, dark_headers
from cocbot.geometry import Frame, Region
from cocbot.troop_bar_layout import EVENT_UNITS, CardState, TroopBarLayout
from cocbot.troop_cards import FoundCard, count_of
from cocbot.vision import match_in_region


def find_event_cards(frame: Frame, layout: TroopBarLayout) -> list[FoundCard]:
    """Every untouched event card (one of each unit at most)."""
    band, found = layout.band, []
    slack = layout.icon_slack + (1 if scaled.active() else 0)
    for icon in layout.icons:
        if icon.unit not in EVENT_UNITS:
            continue
        h, w = icon.template.image.shape[:2]
        row = Region(band.x, band.y + icon.offset.y - slack, band.w, h + 2 * slack)
        match = match_in_region(frame, icon.template, row)
        if match.score < layout.min_icon_score:
            continue
        x, y = match.location.x, match.location.y
        here = frame[y : y + h, x : x + w].astype(np.int16)
        difference = np.abs(here - icon.template.image.astype(np.int16)).mean(axis=(0, 1))
        left = x - icon.offset.x
        inside = band.x <= left and left + layout.card_width <= band.x + band.w
        if difference.max() > layout.max_icon_diff or not inside:
            continue
        card = Region(left, band.y, layout.card_width, band.h)
        count = _count(card.crop(frame), layout)
        if count is None and scaled.wide():
            # Without a name no step plays it, and the attack goes on (``TroopBar.countable``).
            found.append(FoundCard(card, CardState.READY, None, None, None))
            continue
        found.append(FoundCard(card, CardState.READY, icon.kind, icon.unit, count))
    return found


def _count(card: Frame, layout: TroopBarLayout) -> int | None:
    count = count_of(dark_header(card), layout)
    if count is not None or not scaled.wide():
        return count
    read = {count_of(dark, layout) for dark in dark_headers(card)} - {None}
    return read.pop() if len(read) == 1 else None


def on_event_card(cards: list[FoundCard], start: int, length: int) -> bool:
    """Whether a run of rim is a part of one of ``cards``."""
    return any(c.rect.x <= start and start + length <= c.rect.x + c.rect.w for c in cards)
