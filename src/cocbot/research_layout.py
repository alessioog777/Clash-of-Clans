"""Where things are in the lab tab of the builder menu ("Army Upgrades"). Pure data.

The builder menu (``upgrade_menu_layout``) has four tabs at the bottom of its panel:
the builders ("0/5"), the lab ("1/1", a builder with a flask), the forge (an anvil: hero
equipment, never touched here) and a locked one. The lab tab shows "Army Upgrades": the
same list as the builders tab (a header "Suggested upgrades", rows, "Other upgrades",
rows), each row with a unit's icon and level badge, its name, the time and the price
with a resource icon. Measured on the English captures of 21.12. at 1200x750
(``captures/en/more``: m01 builders tab, m02 lab tab, m03 forge tab).
"""

from cocbot.geometry import Point, Region
from cocbot.upgrade_menu_layout import LIST_BOTTOM, LIST_TOP, PANEL

# -- The bottom tabs -----------------------------------------------------------------------
# Index of each tab in ``upgrade_menu_layout.TAB_BACKGROUNDS`` (the lit one is the active).
BUILDERS, LAB, FORGE = 0, 1, 2
TAB_NAMES = {BUILDERS: "builders", LAB: "lab", FORGE: "forge"}
# The tabs' boxes (dark seams at x 904, 1002, 1104; m01..m03) and their tap points: the
# middle of the face above the counter.
TAB_TOP = LIST_BOTTOM + 4
BUILDERS_TAB_BOX = Region(PANEL.x, TAB_TOP, 96, 750 - TAB_TOP)
LAB_TAB_BOX = Region(906, TAB_TOP, 96, 750 - TAB_TOP)
BUILDERS_TAB_POINT = Point(855, 700)
LAB_TAB_POINT = Point(953, 700)
# A tab is tapped only within this many pixels of its point.
TAB_SLACK = 12
# The forge (hero equipment) and the locked tab right of it: never tapped.
FORGE_AND_LOCKED = Region(1003, LIST_BOTTOM, 1200 - 1003, 750 - LIST_BOTTOM)

# The lab's counter "F/T" on its tab (m01, m02: "1/1" = the lab is free; "0/1" busy, read
# on the live capture of 22.12. ``captures/en/lab/20261222-024036-427_labtab.png``): the
# builders tab's box (``BUILDERS_TAB``) one tab further right, at the same scale.
LAB_COUNTER = Region(930, 702, 52, 30)
LAB_COUNTER_SCALE = 1.1

# The title "Army Upgrades" (m02, its letters at y 19..33, x 927..1076), searched where
# "Buildings & Heroes" is.
TITLE_TEMPLATE = "research/title_army_en.png"
TITLE_AREA = Region(893, 7, 218, 40)

# -- The rows ------------------------------------------------------------------------------
# A unit's name: its first letter at x 875 (``upgrade_menu_layout.NAME_ANCHOR``). The band
# read for it starts at x 871: the icons reach x 870 (the Lightning Spell's bolt is white
# up to x 868). It ends at x 1090: the time of a research ("3d 12h", "2d 18h") starts at
# x 1118 on the same line, further left than any time of the builders tab.
NAME_X = (871, 1090)

# The list band the lab tab taps (entries and swipes): the name column of the builders tab.
LIST_BAND = Region(900, LIST_TOP, 100, LIST_BOTTOM - LIST_TOP)
