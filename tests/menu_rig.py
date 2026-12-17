"""Frames of the builder menu for the tests, and what each of them shows.

The crops in ``tests/data/menu`` are the panel strip of a capture (x 808..1199, all
rows): no player name is in it. ``panel`` pastes one into a black 1200x750 frame at its
place. ``neg_c1_village``, ``neg_c10_closed`` and ``neg_c8_placement`` keep only the
title band and the tab band (y < 62 and y >= 655), where every menu anchor lies.

The expectations were checked by eye against the captures: one entry per box from top
to bottom, a full row as (kind, name, count, badge, price, resource, sale).
"""

import frames
import numpy as np

from cocbot.geometry import Frame
from cocbot.upgrade_menu_layout import PANEL, RowKind
from cocbot.upgrade_menu_vision import MenuRow

HEADER = "header"
CUT = "cut"

POSITIVES = (
    "menu_c1_top",
    "menu_c4_p1",
    "menu_c4_p2",
    "menu_c4_p3",
    "menu_c4_p4",
    "menu_c5_hall_sel",
    "menu_c6_th_sel",
    "menu_c9_wall_sel",
    "menu_s5x_03",
    "menu_s5x_04",
    "menu_s5x_05",
    "menu_s5x_06",
    "menu_s5x_07",
    "menu_s5x_18_sel",
)
NEGATIVES = (
    "neg_c5_hero_dialog",
    "neg_c6_th_popup",
    "neg_c8_placement",
    "neg_c1_village",
    "neg_c10_closed",
    "neg_s5x_17_dialog",
)

TOP = [
    HEADER,
    ("hero", "bogenschuetzen_koenigin", 1, 49, 41000, "dark", True),
    ("new", "squad_kaserne", 1, None, 850000, "elixir", True),
    ("new", "fertigungsstation", 1, None, None, "free", False),
    HEADER,
    ("hero", "barbarenkoenig", 1, 41, 29000, "dark", True),
    ("hero", "lakaienprinz", 1, 37, 21000, "dark", True),
    ("hero", "grosser_waechter", 1, 34, 3700000, "elixir", True),
    ("building", "bogenschuetzenturm", 7, 15, 650000, "coin", True),
    ("building", "kanone", 6, 15, 600000, "coin", True),
    CUT,
]
SECOND = [
    CUT,
    ("hero", "lakaienprinz", 1, 37, 21000, "dark", True),
    ("hero", "grosser_waechter", 1, 34, 3700000, "elixir", True),
    ("building", "bogenschuetzenturm", 7, 15, 650000, "coin", True),
    ("building", "kanone", 6, 15, 600000, "coin", True),
    ("building", "kanone", 1, 14, 500000, "coin", True),
    ("building", "suchende_luftmine", 6, 3, 600000, "coin", True),
    ("building", "skelettfalle", 3, 4, 500000, "coin", True),
    ("building", "sprungfalle", 8, 6, 500000, "coin", True),
    CUT,
]
LAST = [
    CUT,
    ("building", "riesenbombe", 6, 4, 375000, "coin", True),
    ("building", "luftbombe", 6, 5, 275000, "coin", True),
    ("building", "bombe", 6, 8, 250000, "coin", True),
    ("wall", "mauer", 3, 13, 750000, "coin", True),
    ("wall", "mauer", 10, 12, 500000, "coin", True),
    ("wall", "mauer", 278, 11, 250000, "coin", True),
    ("wall", "mauer", 2, 10, 100000, "coin", True),
    ("town_hall", "rathaus", 1, None, 4500000, "coin", True),
]
EXPECTED = {
    "menu_c1_top": TOP,
    "menu_c4_p1": SECOND,
    "menu_c4_p2": [
        CUT,
        ("building", "kanone", 1, 14, 500000, "coin", True),
        ("building", "suchende_luftmine", 6, 3, 600000, "coin", True),
        ("building", "skelettfalle", 3, 4, 500000, "coin", True),
        ("building", "sprungfalle", 8, 6, 500000, "coin", True),
        ("building", "riesenbombe", 6, 4, 375000, "coin", True),
        ("building", "luftbombe", 6, 5, 275000, "coin", True),
        ("building", "bombe", 6, 8, 250000, "coin", True),
        ("wall", "mauer", 3, 13, 750000, "coin", True),
        CUT,
    ],
    "menu_c4_p3": LAST,
    "menu_c4_p4": LAST,
    "menu_c5_hall_sel": TOP,
    "menu_c6_th_sel": LAST,
    "menu_c9_wall_sel": LAST,
    "menu_s5x_03": TOP,
    "menu_s5x_04": TOP,
    "menu_s5x_05": SECOND,
    "menu_s5x_06": [
        CUT,
        ("building", "sprungfalle", 8, 6, 500000, "coin", True),
        ("building", "riesenbombe", 6, 4, 375000, "coin", True),
        ("building", "luftbombe", 6, 5, 275000, "coin", True),
        ("building", "bombe", 6, 8, 250000, "coin", True),
        ("wall", "mauer", 2, 13, 750000, "coin", True),
        ("wall", "mauer", 1, 12, 500000, "coin", True),
        ("wall", "mauer", 294, 11, 250000, "coin", True),
        ("wall", "mauer", 2, 10, 100000, "coin", True),
        CUT,
    ],
    "menu_s5x_07": [
        CUT,
        ("building", "riesenbombe", 6, 4, 375000, "coin", True),
        ("building", "luftbombe", 6, 5, 275000, "coin", True),
        ("building", "bombe", 6, 8, 250000, "coin", True),
        ("wall", "mauer", 2, 13, 750000, "coin", True),
        ("wall", "mauer", 1, 12, 500000, "coin", True),
        ("wall", "mauer", 294, 11, 250000, "coin", True),
        ("wall", "mauer", 2, 10, 100000, "coin", True),
        ("town_hall", "rathaus", 1, None, 4500000, "coin", True),
        # The empty end of the list below the town hall.
        CUT,
    ],
    "menu_s5x_18_sel": TOP,
}
# Which row of a page is selected (its index in the page), where one is.
SELECTED = {"menu_c6_th_sel": 8, "menu_c9_wall_sel": 6, "menu_s5x_18_sel": 8}


def panel(name: str) -> Frame:
    """The crop ``name`` at its place in an otherwise black frame."""
    frame = np.zeros((750, 1200, 3), np.uint8)
    frame[:, PANEL.x :] = frames.data(f"menu/{name}.png")
    return frame


def as_expected(row: MenuRow) -> object:
    """A row in the form of EXPECTED."""
    if row.kind is RowKind.HEADER:
        return HEADER
    if row.partial:
        return CUT
    return (
        row.kind.value,
        row.name_id,
        row.count,
        row.badge,
        row.price,
        row.resource.value,
        row.sale,
    )
