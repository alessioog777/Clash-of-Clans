"""Where things are on the hero equipment tab of the builder menu and in an equipment's
upgrade dialog. Pure data, no logic.

Measured on the English captures of 22.12. (``captures/en/lab``, 1200x750): the builder
menu opened by the builder face, its third tab (the anvil) "Hero Equipment", and the
dialog "Upgrade <Name> to Level N?" a row opens, before and after "Confirm".
"""

from collections.abc import Mapping

from cocbot.geometry import Point, Region, Size

FRAME = Size(1200, 750)
TEMPLATE_DIR = "equipment"

# -- the equipment ---------------------------------------------------------------------
# Id -> name as the game writes it. A name template (equipment/name_<id>.png) is cut
# from the list of forge2; the dialog title is matched with the same template scaled up.
ITEMS: Mapping[str, str] = {
    "barbarian_puppet": "Barbarian Puppet",
    "earthquake_boots": "Earthquake Boots",
    "giant_arrow": "Giant Arrow",
    "healer_puppet": "Healer Puppet",
    "dark_orb": "Dark Orb",
    "metal_pants": "Metal Pants",
    "eternal_tome": "Eternal Tome",
    "rage_gem": "Rage Gem",
}
ORES = ("shiny", "glowy", "starry")

# -- the village ------------------------------------------------------------------------
# The builder face above "5/5" opens the menu (``upgrade_menu_points.OPEN_POINT``).
OPEN_POINT = Point(1097, 584)
OPEN_BAND = Region(1079, 565, 42, 40)

# -- the menu, anvil tab ----------------------------------------------------------------
ANVIL_TAB_POINT = Point(1050, 700)
# The builders tab ("0/5"), tapped before the menu is closed.
BUILDERS_TAB_POINT = Point(853, 700)
BUILDERS_TAB_BAND = Region(815, 670, 80, 60)
ANVIL_TAB_BAND = Region(1010, 670, 85, 60)
# The lit tab: its background strip is brighter than the other two (as in
# ``upgrade_menu_layout.TAB_BACKGROUNDS``; the anvil is the third).
ANVIL_TAB_INDEX = 2
HEADER_AREA = Region(900, 8, 205, 40)
MENU_X_POINT = Point(1173, 27)
MENU_X_BAND = Region(1150, 3, 50, 48)
MENU_X_AREA = Region(1150, 3, 50, 48)
# The list: names start at x 915, rows are 65 px apart (centres 105 .. 565 on forge2).
LIST = Region(905, 85, 175, 560)
# Relative to the top-left of a matched name: the "Equipped" status below it, the price
# (white, right-aligned) and the ore icon right of the price.
STATUS_DXY = (-5, 19)
STATUS_AREA = (70, 26)
PRICE_X = (1100, 1168)
PRICE_DY = (16, 38)
ICON_AREA_X = (1160, 1198)
ICON_DY = (12, 42)
# A row is tapped on its name: x ROW_TAP_X, y the name's middle.
ROW_TAP_X = 980
ROW_BAND = Region(905, 85, 175, 560)
# The ore counters above the menu (white digits, groups of three; icon right of them).
COUNTER_REGIONS: Mapping[str, Region] = {
    "shiny": Region(650, 20, 100, 25),
    "glowy": Region(650, 62, 100, 25),
    "starry": Region(650, 105, 100, 25),
}
COUNTER_PROBES: Mapping[str, Region] = {
    "shiny": Region(766, 28, 8, 8),
    "glowy": Region(766, 71, 8, 8),
    "starry": Region(766, 114, 8, 8),
}
COUNTER_COLORS: Mapping[str, tuple[int, int, int]] = {
    "shiny": (255, 229, 140),
    "glowy": (212, 120, 229),
    "starry": (13, 180, 239),
}

# -- the upgrade dialog -----------------------------------------------------------------
DIALOG_X_POINT = Point(1110, 57)
DIALOG_X_BAND = Region(1083, 33, 55, 52)
DIALOG_X_AREA = Region(1070, 22, 80, 75)
TITLE_BAND = Region(280, 25, 640, 55)
# "Upgrade" of the longest titles starts left of that (at x 261).
QUESTION_BAND = Region(240, 25, 420, 55)
# The list name is 12..13 px high, the title's 22..24: the name template is scaled by
# these factors and the best one counts: 1.80..1.85 on most captures, 2.1 for the longest
# names ("Barbarian Puppet", "Earthquake Boots"), which the list writes smaller.
TITLE_SCALES = (1.75, 1.8, 1.85, 1.9, 2.05, 2.1, 2.15)
# The ore counters of the dialog: plain numbers (no groups) 18 px high, icon left of them.
DIALOG_COUNTERS: Mapping[str, Region] = {
    "shiny": Region(665, 535, 80, 36),
    "glowy": Region(815, 535, 65, 36),
    "starry": Region(965, 535, 55, 36),
}
# Five digits: "50000" reaches further (27.12.2026); the next icon begins at 779.
DIALOG_COUNTERS_WIDE = {**DIALOG_COUNTERS, "shiny": Region(665, 535, 100, 36)}
DIALOG_PROBES: Mapping[str, Region] = {
    "shiny": Region(639, 549, 8, 8),
    "glowy": Region(788, 549, 8, 8),
    "starry": Region(936, 549, 8, 8),
}
DIALOG_COLORS: Mapping[str, tuple[int, int, int]] = {
    "shiny": (255, 222, 126),
    "glowy": (235, 132, 224),
    "starry": (13, 159, 255),
}
# The green button right: its label ("Confirm" before, "Upgrade" after) and its price
# line, numbers each followed by an ore icon.
CONFIRM_AREA = Region(900, 608, 150, 36)
PRICE_LINE = Region(830, 642, 300, 46)
CONFIRM_POINT = Point(975, 655)
CONFIRM_BAND = Region(830, 612, 290, 80)
# The grey "Equip" left of it: never tapped.
EQUIP_FORBIDDEN = Region(555, 605, 250, 100)
