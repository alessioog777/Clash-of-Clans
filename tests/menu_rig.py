"""Frames of the builder menu for the tests, and what each of them shows.

The crops in ``tests/data/menu`` are the panel strip of a capture (x 808..1199, all
rows): no player name is in it. ``panel`` pastes one into a black 1200x750 frame at its
place. ``menu_e*`` and ``neg_e*`` come from the English captures of 18.12.
(``captures/en``: e01 p1..p6 one pass down the list, e02/e11 the top again, e04 with the
archer tower row selected, e06 with the Hero Hall selected on the map, e07/e09 with the
wall row selected; the dialogs e03, e05, e08 and the "Upgrade Locked" popup e10 over the
menu). ``neg_c1_village``, ``neg_c10_closed`` and ``neg_c8_placement`` (village frames
of 17.12., no text) keep only the title band and the tab band (y < 62 and y >= 655),
where every menu anchor lies.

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
    "menu_e01_p1",
    "menu_e01_p2",
    "menu_e01_p3",
    "menu_e01_p4",
    "menu_e01_p5",
    "menu_e01_p6",
    "menu_e02_top",
    "menu_e04_tower_sel",
    "menu_e06_hero_hall",
    "menu_e07_wall_sel",
    "menu_e09_wall_sel",
    "menu_e11_top2",
)
NEGATIVES = (
    "neg_e03_tower_dialog",
    "neg_e05_king_dialog",
    "neg_e08_wall_dialog",
    "neg_e10_th_popup",
    "neg_c8_placement",
    "neg_c1_village",
    "neg_c10_closed",
)

# The busy Archer Queen on top (the smaller font of a row in progress, no price).
QUEEN = ("hero", "archer_queen", 1, None, None, "unknown", False)
TOP = [
    CUT,
    QUEEN,
    HEADER,
    ("hero", "barbarian_king", 1, 41, 29000, "dark", True),
    ("new", "squad_barracks", 1, None, 850000, "elixir", True),
    ("new", "crafting_station", 1, None, None, "free", False),
    HEADER,
    ("hero", "minion_prince", 1, 37, 21000, "dark", True),
    ("hero", "grand_warden", 1, 34, 3700000, "elixir", True),
    ("building", "archer_tower", 7, 15, 650000, "coin", True),
    ("building", "cannon", 6, 15, 600000, "coin", True),
    CUT,
]
SECOND = [
    HEADER,
    ("hero", "minion_prince", 1, 37, 21000, "dark", True),
    ("hero", "grand_warden", 1, 34, 3700000, "elixir", True),
    ("building", "archer_tower", 7, 15, 650000, "coin", True),
    ("building", "cannon", 6, 15, 600000, "coin", True),
    ("building", "cannon", 1, 14, 500000, "coin", True),
    ("building", "seeking_air_mine", 6, 3, 600000, "coin", True),
    ("building", "skeleton_trap", 3, 4, 500000, "coin", True),
    ("building", "spring_trap", 8, 6, 500000, "coin", True),
    CUT,
]
THIRD = [
    CUT,
    ("building", "cannon", 1, 14, 500000, "coin", True),
    ("building", "seeking_air_mine", 6, 3, 600000, "coin", True),
    ("building", "skeleton_trap", 3, 4, 500000, "coin", True),
    ("building", "spring_trap", 8, 6, 500000, "coin", True),
    ("building", "giant_bomb", 6, 4, 375000, "coin", True),
    ("building", "air_bomb", 6, 5, 275000, "coin", True),
    ("building", "bomb", 6, 8, 250000, "coin", True),
    ("wall", "wall", 6, 13, 750000, "coin", True),
    CUT,
]
WALLS = [
    ("building", "giant_bomb", 6, 4, 375000, "coin", True),
    ("building", "air_bomb", 6, 5, 275000, "coin", True),
    ("building", "bomb", 6, 8, 250000, "coin", True),
    ("wall", "wall", 6, 13, 750000, "coin", True),
    ("wall", "wall", 1, 12, 500000, "coin", True),
    ("wall", "wall", 273, 11, 250000, "coin", True),
    ("wall", "wall", 2, 10, 100000, "coin", True),
]
TOWN_HALL = ("town_hall", "town_hall", 1, None, 4500000, "coin", True)
# The last page: the list at rest, the town hall last, the empty end below it.
LAST = [CUT, *WALLS, TOWN_HALL, CUT]
EXPECTED = {
    "menu_e01_p1": TOP,
    "menu_e01_p2": SECOND,
    "menu_e01_p3": THIRD,
    # Still moving (overscroll): the town hall row is stretched, its coin not seen.
    "menu_e01_p4": [
        CUT,
        *WALLS,
        ("town_hall", "town_hall", 1, None, 4500000, "unknown", True),
        CUT,
    ],
    "menu_e01_p5": LAST,
    "menu_e01_p6": LAST,
    "menu_e02_top": TOP,
    "menu_e04_tower_sel": TOP,
    "menu_e06_hero_hall": LAST,
    "menu_e07_wall_sel": LAST,
    "menu_e09_wall_sel": LAST,
    "menu_e11_top2": TOP,
}
# Which row of a page is selected (its index in the page), where one is.
SELECTED = {"menu_e04_tower_sel": 9, "menu_e07_wall_sel": 6, "menu_e09_wall_sel": 6}
# The pages of one pass from the top to the end (p4 is still moving and is left out).
FIRST_PASS = ("menu_e01_p1", "menu_e01_p2", "menu_e01_p3", "menu_e01_p5", "menu_e01_p6")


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
