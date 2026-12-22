"""The lab tab read on the panels of the real captures of 21.12. (``research_game``)."""

import research_game as rg

from cocbot.research_choose import research_at_top, research_listing
from cocbot.research_layout import BUILDERS, FORGE, LAB
from cocbot.research_names import match_research_name, readable_names
from cocbot.research_vision import (
    is_forge_tab,
    is_research_tab,
    read_lab,
    read_research_page,
    research_row,
    shown_tab,
)
from cocbot.upgrade_menu_layout import RowKind
from cocbot.upgrade_menu_vision import OTHER, SUGGESTED, segment_rows

HEADER, CUT = "header", "cut"
# (name, badge, price, resource) of every box of the lab page, top to bottom, as the
# capture shows them (checked by eye).
LAB_PAGE = [
    HEADER,
    ("bowler", 4, 31_250, "dark"),
    ("lightning_spell", 9, 3_150_000, "elixir"),
    HEADER,
    ("witch", 5, 31_250, "dark"),
    ("lava_hound", 4, 21_250, "dark"),
    ("earthquake_spell", 5, 21_000, "dark"),
    ("golem", 7, 19_250, "dark"),
    ("hog_rider", 7, 17_500, "dark"),
    ("minion", 7, 15_750, "dark"),
    CUT,
]


def _as_expected(row):
    if row.kind is RowKind.HEADER:
        return HEADER
    if row.partial:
        return CUT
    return (row.name_id, row.badge, row.price, row.resource.value)


def test_each_tab_is_told_apart():
    assert shown_tab(rg.panel("builders")) == BUILDERS
    assert shown_tab(rg.panel("lab")) == LAB
    assert shown_tab(rg.panel("forge")) == FORGE
    assert is_research_tab(rg.panel("lab"))
    assert not is_research_tab(rg.panel("builders")) and not is_research_tab(rg.panel("forge"))
    assert is_forge_tab(rg.panel("forge")) and not is_forge_tab(rg.panel("lab"))


def test_a_frame_without_the_panel_shows_no_tab():
    frame = rg.panel("lab")
    frame[:, 808:] //= 3  # dimmed by a window over it
    assert shown_tab(frame) is None and read_lab(frame) is None
    assert read_research_page(frame) is None


def test_the_lab_counter_reads_free_on_every_tab_and_busy_when_written_over():
    for tab in ("builders", "lab", "forge"):
        assert read_lab(rg.panel(tab)) == (1, 1)
    assert read_lab(rg.busy_lab(rg.panel("lab"))) == (0, 5)


def test_the_lab_page_reads_every_row_with_its_section():
    page = read_research_page(rg.panel("lab"))
    assert page is not None and page.lab == (1, 1)
    assert [_as_expected(row) for row in page.rows] == LAB_PAGE
    assert page.sections[1:3] == (SUGGESTED, SUGGESTED)
    assert set(page.sections[4:]) == {OTHER}
    plain = [row for row in page.rows if row.kind is RowKind.BUILDING]
    assert all(row.busy is False and not row.has_gem and row.count == 1 for row in plain)
    assert research_at_top(page)


def test_the_page_read_twice_is_a_complete_list_of_one_page():
    page = read_research_page(rg.panel("lab"))
    assert page is not None
    listing = research_listing([page, page])
    assert listing.complete and len(listing.rows) == 8
    assert listing.sections[:3] == (SUGGESTED, SUGGESTED, OTHER)
    assert not research_listing([page]).complete


def test_names_of_the_builders_tab_are_no_units():
    # "Minion Prince" starts like "Minion" and must not be read as it; no building or hero
    # name of the builders tab is a unit.
    frame = rg.panel("builders")
    rows = [research_row(frame, box) for box in segment_rows(frame)]
    named = [row.name_id for row in rows if row.kind is RowKind.BUILDING]
    assert named == []
    prince = next(box for box in segment_rows(frame) if box.top == 535)
    assert match_research_name(frame, prince.top).reason == "text after minion"


def test_only_the_captured_units_have_masks():
    assert readable_names() == (
        "bowler",
        "earthquake_spell",
        "golem",
        "hog_rider",
        "lava_hound",
        "lightning_spell",
        "minion",
        "witch",
    )


# The live busy lab of 22.12. (``panel_m04_lab_busy``): every box top to bottom. The
# research in progress (Lightning Spell, 3d 21h) is no unit row; the Invisibility Spell
# has no name mask yet (badge 2, 2 500 000 elixir); the Minion is cut at the bottom.
BUSY_PAGE = [
    CUT,
    (None, None, None, "unknown"),
    HEADER,
    ("bowler", 4, 31_250, "dark"),
    (None, 2, 2_500_000, "elixir"),
    HEADER,
    ("witch", 5, 31_250, "dark"),
    ("lava_hound", 4, 21_250, "dark"),
    ("earthquake_spell", 5, 21_000, "dark"),
    ("golem", 7, 19_250, "dark"),
    ("hog_rider", 7, 17_500, "dark"),
    CUT,
]


def test_the_live_busy_lab_reads_0_of_1_and_its_rows():
    frame = rg.panel("lab_busy")
    assert shown_tab(frame) == LAB and is_research_tab(frame)
    assert read_lab(frame) == (0, 1)
    assert read_lab(rg.real_busy_lab(rg.panel("builders"))) == (0, 1)
    page = read_research_page(frame)
    assert page is not None and page.lab == (0, 1)
    assert [_as_expected(row) for row in page.rows] == BUSY_PAGE
    running = page.rows[1]
    assert running.in_progress and running.kind is RowKind.UNKNOWN
    assert running.reason == "in progress" and running.name_id is None
    assert page.rows[4].kind is RowKind.UNKNOWN and page.rows[4].name_id is None
    assert page.sections[3:5] == (SUGGESTED, SUGGESTED) and set(page.sections[6:]) == {OTHER}
    plain = [row for row in page.rows if row.kind is RowKind.BUILDING]
    assert len(plain) == 6
    assert all(row.busy is False and not row.has_gem and row.count == 1 for row in plain)
