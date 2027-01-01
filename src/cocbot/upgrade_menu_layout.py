"""Where things are in the builder menu ("Buildings & Heroes"). Pure data, no logic.

The menu is a panel at the right edge of the frame (x >= 808) with a list of upgrades.
The game runs in English: every text template is English, cut from the read-only
captures of 18.12. (``captures/en/*_e01_menu_p1..p6``, ``e02`` .. ``e11``) at 1200x750;
the geometry is the one measured on the earlier captures (16./17.12.), unchanged there.
Row offsets are relative to the top of a row's box (``top``): the first pixel row below
its dark upper border.
"""

from enum import StrEnum

from cocbot.geometry import Region

# The panel. Nothing of the frame left of it is read by the menu reader.
PANEL = Region(808, 0, 392, 750)
# The list between the title bar (its black line ends at y 54) and the fade above the
# bottom tabs (it starts at y 656).
LIST_TOP, LIST_BOTTOM = 55, 656
# A row border is a frame row in which almost every pixel of SEPARATOR_X is dark.
SEPARATOR_X = (820, 1190)
SEPARATOR_MAX = 75
SEPARATOR_SHARE = 0.9
# The light shimmer over the blue "New" rows (top_burst, 18.12.) lights the left end of a
# border (x up to 870) and may drop it below SEPARATOR_SHARE: 238..307 or 238..367 read as
# one box. Such a box is split again where SHEEN_X is wholly dark (``upgrade_menu_rows``).
SHEEN_X = (880, 1190)
SHEEN_SHARE = 0.98
# A span between two borders shorter than this is the inside of a section header (its
# text lies between two dark bands): it is no row.
MIN_SPAN = 20
# A plain row is 58 px high (57..59 seen), a selected one 65 with its white border, the
# town hall row 84..86 (78 visible when it is the last row of a full page).
ROW_HEIGHT = (54, 66)
TOWN_HALL_MIN_HEIGHT = 76
# An upgrade in progress: a low row at the top of the list (e01: "Archer Queen", 34 px,
# "2d 22h" right, a green progress fill from the left edge), never priced or tapped.
BUSY_HEIGHT = (30, 40)
# Its name, in a smaller font: first letter at x 824, the time right of x 1100.
BUSY_NAME_BAND = (3, 26)
BUSY_NAME_X = (816, 1100)
BUSY_NAME_ANCHOR = 824
# The unfilled part of a busy row's bar is dark grey (68..81, the border limit is 75), so
# its lower half may read as a border: 2 rows on p1_busy2 (18.12.), 3 of 130..133 on
# busy3top (19.12., a cannon's upgrade just started, its bar almost empty), up to all of
# them with a darker frame. A real border holds a black row, one whose SEPARATOR_X is at
# least half below BORDER_BLACK (0 in every border, the bar 68 and more). Up to
# BUSY_SPLIT dark rows without a black one are joined into the busy row.
BORDER_BLACK = 40
BUSY_SPLIT = 20
# A white border line (selected row): this share of WHITE_LINE_X is white.
WHITE_LINE_X = (880, 1100)
WHITE_LINE_MIN = 230
WHITE_LINE_SHARE = 0.9
WHITE_LINE_DEPTH = 8

# Upper line of a row: the name, the count "x N" and (right) the time with a clock.
NAME_BAND = (5, 28)  # rows top+5 .. top+27
NAME_X = (866, 1140)
NAME_ANCHOR = 875
NEW_NAME_ANCHOR = 872
ANCHOR_TOLERANCE = 3
# Left of the name's first column (icon glitter reaches x 864 on "New" rows).
LEFT_GAP = 6
# After the name: at least this many empty columns before " x N" (7 seen) or the end.
NAME_END_GAP = 5
CLOCK_AREA = (1164, 0, 32, 30)  # x, dy, w, h
CLOCK_MIN_SCORE, CLOCK_MAX_DIFF = 0.6, 40.0
# Lower line: the price (white, right-aligned) and the resource icon right of it.
PRICE_AREA = (1040, 27, 128, 23)
ICON_PROBE = (1176, 34, 10, 10)
# Share of the probe that must fit the colour of one resource (highlights do not).
ICON_MIN_SHARE = 0.6
# "FREE" in place of a price (e01: the new Crafting Station).
FREE_AREA = (1080, 24, 92, 30)
# "FREE" is matched on the darkest channel only (white text, blue body): the body's
# gradient and the list's fractional scroll took the colour match down to 0.899 (gap,
# 19.12.) while the darkest channel scores 0.92..1.0 on every captured FREE and 0.48 at
# most on a price ("850,000").
FREE_MIN_SCORE = 0.75
# The level badge on the icon (target level), small grey digits in a dark box.
BADGE_AREA = (819, 38, 15, 11)
# The green sale tag sits on the row's upper left corner.
SALE_AREA = (806, -8, 28, 18)
SALE_MIN_PIXELS = 40
# "New" rows: the blue body and the yellow "New" label under the name (right of an "i").
NEW_LABEL_AREA = (888, 24, 60, 28)
BLUE_BODY = (960, 40, 100, 14)
BLUE_MIN_SHARE = 0.7
# Anything green on the right part of a row (price, icon, time) counts as a gem.
GEM_AREA = (1040, 0, 156, 54)
GEM_MIN_PIXELS = 12

# The town hall row: "Town Hall" centred, a yellow "Level N" below, time and price right.
TOWN_HALL_NAME_AREA = (890, 14, 110, 32)
TOWN_HALL_LEVEL_WORD = (895, 38, 70, 26)
TOWN_HALL_LEVEL_DIGITS = (956, 38, 50, 26)
TOWN_HALL_LEVEL_TINT = (128, 250, 255)
TOWN_HALL_CLOCK = (1164, 14, 32, 30)
TOWN_HALL_PRICE = (1040, 40, 128, 24)
TOWN_HALL_ICON = (1176, 47, 10, 10)
TOWN_HALL_CONTENT = 64  # the price line ends above top+64
# Above its box the town hall row has a light band (4 rows) and then its own dark border.
# The glow of the town hall's icon (animated, x up to 875) may light that border's left
# end so that it misses SEPARATOR_SHARE (live 19.12., p5_3 and p5_5: 0.86, 0.87): the box
# then starts at the band, 5 px high. A row within this many rows of the box's top whose
# SHEEN_X is wholly dark is that border: the row starts below it.
TOWN_HALL_EDGE = 6

# Section headers ("Suggested upgrades", "Other upgrades"), searched over the list.
HEADER_AREA = Region(840, LIST_TOP, 340, LIST_BOTTOM - LIST_TOP)
# A header's box around its text (the text's upper edge at y): y-8 .. y+24.
HEADER_ABOVE, HEADER_BELOW = 8, 24

# The builders tab ("4/5") at the bottom left of the panel. Its digits are 12 px high:
# 1.1 brings them to the size of the counter templates (score 0.90..0.91 on c1, c4).
BUILDERS_TAB = Region(830, 702, 52, 30)
BUILDERS_TAB_SCALE = 1.1

# The background strip at the top left of each bottom tab (builders, apprentice, anvil).
# The active tab is lit: 120 on every capture, the inactive ones 100 (ratio 1.19, which
# dimming keeps). The tab template alone cannot tell them apart (the face covers 90 %).
TAB_BACKGROUNDS = (Region(815, 668, 16, 5), Region(915, 668, 16, 5), Region(1015, 668, 16, 5))
ACTIVE_TAB_MIN_RATIO = 1.1
# In a scaled picture the dark border right above it may reach into the strip, which is even
# from this many rows further down.
SCALED_TAB_DOWN = 3

# The anchors of the open, lit menu: (template, search region). All lie in the panel.
# With a popup over the menu (c6) the panel is dimmed and differs by 60 and more.
# While an event lends a free goblin, his face is on the builders tab.
ANCHOR_ALTERNATIVES = {"menu/tab_builders.png": ("menu/goblin_tab.png",)}
MENU_ANCHORS = (
    ("menu/close_x.png", Region(1150, 3, 50, 48)),
    ("menu/title_en.png", Region(893, 7, 218, 40)),
    ("menu/filter.png", Region(826, 6, 46, 40)),
    ("menu/tab_builders.png", Region(830, 660, 47, 50)),
)
ANCHOR_MIN_SCORE = 0.9
ANCHOR_MAX_DIFF = 15.0
TEXT_MIN_SCORE = 0.9
TEXT_MAX_DIFF = 25.0


class RowKind(StrEnum):
    BUILDING = "building"
    HERO = "hero"
    NEW = "new"
    WALL = "wall"
    TOWN_HALL = "town_hall"
    HEADER = "header"
    UNKNOWN = "unknown"


class Resource(StrEnum):
    COIN = "coin"
    ELIXIR = "elixir"
    DARK = "dark"
    GEM = "gem"
    FREE = "free"
    UNKNOWN = "unknown"
