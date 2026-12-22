"""Reading the lab tab of the builder menu ("Army Upgrades") from one frame. Pure.

The lab tab is the builder menu's panel with its second tab lit (``research_layout``):
the screen classifier knows only the builders tab (``builder_menu``) and calls this one
unknown, so it is recognised here: the panel's X, filter and tab strip lit
(``upgrade_menu_vision.menu_anchors``), the lab tab the lit one and the title "Army
Upgrades". The forge tab (hero equipment) is only recognised, never read.

The rows are cut and read by the builders tab's reader (``segment_rows``, ``read_row``:
level badge, price, resource icon, time, gem, sale, the idle layout); only the name is
read again against the lab's whitelist (``research_names``). A unit row the whitelist
reads is a ``RowKind.BUILDING`` row of that unit (a plain row to the shared list and
swipe rules), any other row is ``RowKind.UNKNOWN`` with its fields as read (an unknown
name, a "New" row, a row of a research in progress).
"""

from dataclasses import dataclass, replace

from cocbot.geometry import Frame
from cocbot.glyphs import read_fraction
from cocbot.research_layout import (
    BUILDERS,
    FORGE,
    LAB,
    LAB_COUNTER,
    LAB_COUNTER_SCALE,
    TITLE_AREA,
    TITLE_TEMPLATE,
)
from cocbot.research_names import match_research_name
from cocbot.upgrade_menu_layout import ACTIVE_TAB_MIN_RATIO, TAB_BACKGROUNDS, RowKind
from cocbot.upgrade_menu_rows import RowBox
from cocbot.upgrade_menu_vision import (
    MenuRow,
    _found,
    _require,
    menu_anchors,
    read_row,
    segment_rows,
)

# The menu's anchors every tab shows (the title differs per tab).
PANEL_ANCHORS = ("menu/close_x.png", "menu/filter.png", "menu/tab_builders.png")


@dataclass(frozen=True)
class ResearchPage:
    rows: tuple[MenuRow, ...]
    # The lab's counter "F/T" (None: not read).
    lab: tuple[int, int] | None
    # The section each row lies in on this page ("suggested", "other", None: no header
    # above it on this page; a header row has its own section).
    sections: tuple[str | None, ...]


def panel_open(frame: Frame) -> bool:
    """The builder menu's panel is open and lit, whichever tab is active."""
    found = menu_anchors(frame)
    return all(found[name] for name in PANEL_ANCHORS)


def active_tab(frame: Frame) -> int | None:
    """The index of the lit tab (``research_layout.BUILDERS``, ``LAB``, ``FORGE``): its
    background brighter than both others by ACTIVE_TAB_MIN_RATIO; None otherwise."""
    means = [float(region.crop(_require(frame)).mean()) for region in TAB_BACKGROUNDS]
    for index, value in enumerate(means):
        others = [m for i, m in enumerate(means) if i != index]
        if all(value >= other * ACTIVE_TAB_MIN_RATIO for other in others):
            return index
    return None


def shown_tab(frame: Frame) -> int | None:
    """The tab the open, lit panel shows; None when the panel is not open and lit."""
    return active_tab(frame) if panel_open(frame) else None


def is_research_tab(frame: Frame) -> bool:
    """The lab tab is open and lit: the panel, its tab lit, the title "Army Upgrades"."""
    return shown_tab(frame) == LAB and _found(frame, TITLE_TEMPLATE, TITLE_AREA)


def is_forge_tab(frame: Frame) -> bool:
    """The forge tab (hero equipment) is shown: recognised only, never acted on."""
    return shown_tab(frame) == FORGE


def is_builders_tab(frame: Frame) -> bool:
    return shown_tab(frame) == BUILDERS


def read_lab(frame: Frame) -> tuple[int, int] | None:
    """The lab's "F/T" on its tab (any tab of the open panel); None when unsure."""
    if not panel_open(frame):
        return None
    lab = read_fraction(frame, LAB_COUNTER, scale=LAB_COUNTER_SCALE)
    if lab is None or not 0 <= lab[0] <= lab[1]:
        return None
    return lab


def research_row(frame: Frame, box: RowBox) -> MenuRow:
    """One row of the lab tab (see the module)."""
    row = read_row(frame, box)
    if row.kind is RowKind.HEADER or row.partial:
        return row
    if row.in_progress or row.kind in (RowKind.NEW, RowKind.TOWN_HALL):
        why = "in progress" if row.in_progress else f"{row.kind.value} row"
        return replace(row, kind=RowKind.UNKNOWN, name_id=None, count=None, reason=why)
    match = match_research_name(frame, box.top)
    kind = RowKind.UNKNOWN if match.name_id is None else RowKind.BUILDING
    return replace(
        row,
        kind=kind,
        name_id=match.name_id,
        name_score=round(match.score, 3),
        count=None if match.name_id is None else 1,
        reason=match.reason,
    )


def sections_of(rows: tuple[MenuRow, ...]) -> tuple[str | None, ...]:
    """The section each row lies in on its page (a header row: its own)."""
    current: str | None = None
    sections: list[str | None] = []
    for row in rows:
        if row.kind is RowKind.HEADER:
            current = row.name_id or None
        sections.append(current)
    return tuple(sections)


def read_research_page(frame: Frame) -> ResearchPage | None:
    """Every row of the open lab tab, top to bottom; None when it is not open and lit."""
    if not is_research_tab(frame):
        return None
    rows = tuple(research_row(frame, box) for box in segment_rows(frame))
    return ResearchPage(rows, read_lab(frame), sections_of(rows))
