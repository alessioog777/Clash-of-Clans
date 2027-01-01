"""Where things are in the night village (1200x750), measured on the pictures of 23.12.2026.

The windows, the counters and the buttons of the HUD stand still; what belongs to the map
moves with the view and is found in ``night_view``.
"""

from cocbot.geometry import Point, Region, Size

FRAME = Size(1200, 750)
TEMPLATE_DIR = "night"

# --- the HUD of the village ----------------------------------------------------------------
COUNTERS = {
    "gold": Region(1030, 20, 120, 24),
    "elixir": Region(1030, 63, 120, 24),
    "gems": Region(1045, 106, 105, 24),
}
# With the panel open the counters stand left of it.
PANEL_SHIFT = -395
# The inside of the icon right of each counter, and its colour (BGR).
COUNTER_ICONS = {
    "gold": (Region(1161, 28, 12, 12), (76, 230, 255)),
    "elixir": (Region(1161, 71, 12, 12), (255, 71, 163)),
    "gems": (Region(1161, 114, 12, 12), (121, 237, 210)),
}
ICON_TOLERANCE = 50
# "1/9": the stars of the day's bonus, over the Battle button, and the white star left of it.
# Neither is there once the bonus is earned.
STARS = Region(50, 593, 46, 26)
STAR_ICON = Region(26, 598, 14, 14)
BUILDERS = Region(1076, 594, 46, 24)
LAB = Region(1134, 594, 40, 24)
BUILDERS_TAB = Region(880, 705, 46, 24)
LAB_TAB = Region(1080, 705, 42, 24)

BUILD_BUTTON = Point(1128, 680)
TAB_BUILDERS = Point(905, 705)
TAB_LAB = Point(1100, 705)

# --- the windows ---------------------------------------------------------------------------
# The red X of each window.
X_CART = Point(1048, 75)
X_MENU = Point(1176, 27)
X_DIALOG = Point(976, 101)
# Both windows of the star laboratory: a troop's upgrade and "Upgrade Units".
X_TROOP = Point(1032, 53)
X_START = Point(1044, 149)
X_ARMY = Point(1044, 153)
X_BOOST = Point(848, 217)

CART_COLLECT = Region(852, 607, 120, 48)
CART_COLLECT_POINT = Point(912, 631)
BOOST_GO = Region(538, 458, 130, 52)
BOOST_GO_POINT = Point(604, 488)
RETURN_HOME = Point(600, 632)
BONUS_OKAY = Point(601, 574)

# The bar over a selected building, and its four or more buttons.
BAR_TITLE = Region(330, 512, 540, 50)
# The one button of the clock tower's bar that is ever tapped, by its words "Free Boost!":
# left of it is a hammer and right of it a potion, which are never used here.
FREE_BOOST_WORDS = Region(655, 555, 105, 100)
# Where they were seen on 16:9 (27.12.2026): without the hammer the bar has a button less.
FREE_BOOST_WORDS_WIDE = Region(601, 555, 159, 100)

# The three stars of a result window: gold after the first stage, silver from the fourth on.
RESULT_STARS = (Point(451, 225), Point(598, 190), Point(747, 225))

# --- the battle ----------------------------------------------------------------------------
BATTLE_BUTTON = Point(73, 680)
FIND_NOW = Region(808, 452, 200, 72)
FIND_NOW_POINT = Point(907, 487)
# The red "Cancel" while the game searches for an opponent.
SEARCH_CANCEL = Point(600, 607)
EDIT_ARMY = Region(318, 558, 134, 50)
EDIT_ARMY_POINT = Point(384, 582)
# "Choose Army": the squads that start, the first one that comes with the second stage, and
# the troops to choose from. The sixth place is there from the start, its army camp is not.
ARMY_CARDS = tuple(Point(x, 287) for x in (298, 389, 480, 571, 662, 753))
ARMY_RESERVE = Point(883, 287)
# From the middle of a card to its red minus.
ARMY_MINUS = (23, 41)
ARMY_POOL = Region(150, 440, 910, 190)
# The troop bar: slot 0 is the hero, 1 to 8 the squads. The eighth comes with the second
# stage when there are six army camps, a little closer to its neighbour (live 26.12.).
# While "Battle starts in" counts, the lower part of every card is a green button that opens
# the window "Change Troops": its picture begins at 706, on a chosen card at 704, and answers
# some 15 px above that too (27.12.: a tap at 690 on a chosen card opened it). The cards begin
# at 636, on the field at 620.
CARD_Y = 662
CARD_LEFTS = (*(219 + 88 * k for k in range(7)), 828)
CARD_POINTS = (Point(158, CARD_Y), *(Point(left + 38, CARD_Y) for left in CARD_LEFTS))
# The title of "Change Troops", and a point above that window: a tap there closes it and
# changes nothing (27.12., battles 970 and 977). One on its frame does nothing, one on a card
# in it changes the army.
CHANGE_TITLE = Region(120, 450, 900, 36)
CHANGE_CLOSE = Point(191, 417)
# The X of "Boost Troops and Spells?". Its blue button far below uses up a potion.
POTION_X = Point(827, 250)
# "Change Heroes" (live 28.12.): the green button on the hero's card, its title and its cards.
HERO_SWAP = Region(153, 713, 40, 20)
HERO_TITLE = Region(112, 466, 180, 34)
HERO_WINDOW_CARDS = Region(120, 500, 176, 110)
# Where a hero is taken: above the button "Boost Army" that lies under the window.
HERO_TAKE = Region(120, 505, 176, 25)
# The same button on the cards 1 to 6, and the twelve cards of "Change Troops". Their upper edge
# stood at 492 and at 499; the picture of the troop is searched in the whole row.
TROOP_SWAPS = tuple(Region(left + 32, 709, 36, 20) for left in CARD_LEFTS[:6])
TROOP_WINDOW_CARDS = Region(180, 500, 1020, 90)
# Where a troop is taken: above the buttons "Boost Army" and "Boost Heroes" (from 533 on).
TROOP_TAKE = Region(186, 505, 1000, 25)
HEADER = Region(520, 5, 160, 35)
DEFENDER = Region(45, 6, 90, 32)
SPEED = Region(1060, 400, 140, 140)

# --- the map -------------------------------------------------------------------------------
# All in the reference view: the one the game shows on arrival by boat (picture
# "village_before"). ``night_view`` finds it again after the view was moved or zoomed.
GATE_AT = Point(350, 165)
PIER_AT = Point(850, 70)
HULL_AT = Point(960, 84)
CART_AT = Point(814, 130)
# Points on the boat's hull, the best first. In the reference view the counters lie over the
# boat; the first point that is free of the HUD is tapped (live: (995, 90)).
HULL_POINTS = (Point(995, 98), Point(985, 98), Point(975, 98), Point(985, 112), Point(970, 112))
CART_POINT = Point(832, 148)
# How far the map is dragged from the reference view so that the boat, the cart, the gate and
# the pier all lie free of the HUD (the way back from the outpost ends near it).
OPEN_VIEW = (60, 90)

# What of the HUD lies over the map near the boat and the cart: the three counters with
# their icons and the green "+" that buys gems.
COUNTER_BARS = (
    Region(948, 14, 252, 36),
    Region(948, 57, 252, 36),
    Region(1000, 100, 200, 40),
)
