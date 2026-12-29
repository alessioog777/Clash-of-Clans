"""Where things are on the screens of the clan war (1200x750), measured on the pictures of
24. and 25.12.2026: the end of one war, the Preparation Day and the Battle Day of another (the
Battle Day only as "War Spectator"). Buttons and header stand still; the bases are where the
enemy map shows them when it opens (the same in both wars).
"""

from cocbot.geometry import Point, Region, Size

FRAME = Size(1200, 750)
TEMPLATE_DIR = "war"

# --- the buttons: where their picture is searched ------------------------------------------
# The crossed swords of the war button in the home village. The word below them changes.
WAR_BUTTON = Region(31, 439, 55, 44)
RETURN_HOME = Region(24, 634, 100, 100)
VIEW_MAP = Region(539, 644, 122, 40)
# "Enemy" on the own map and "Home" on the enemy's stand at the same place.
ARROW = Region(1080, 332, 74, 90)
WAR_DETAILS = Region(1081, 632, 92, 102)
DETAILS_X = Region(1034, 60, 50, 50)

# --- the words -----------------------------------------------------------------------------
# The line "Total Destruction" of the result window.
DESTRUCTION = Region(535, 242, 136, 30)
DETAILS_TABS = {
    "tab_events": Region(455, 70, 138, 37),
    "tab_my_team": Region(621, 70, 110, 37),
    "tab_enemy_team": Region(756, 70, 144, 37),
}
WAR_ENDED = Region(539, 96, 126, 27)
PREPARATION = Region(511, 98, 182, 36)
# Smaller than "Preparation Day", at the same place.
BATTLE = Region(551, 92, 102, 36)
SPECTATOR = Region(522, 141, 158, 34)
# "23H 56M", in red like the phase below it, in the middle of the header.
TIME_LEFT = Region(541, 74, 122, 26)
# The end of our bar of stars: "0" alone in the grey bar. More than that was seen as "29" only.
OUR_STARS = Region(492, 71, 42, 26)

# --- the bases of the enemy map --------------------------------------------------------------
# The middle of each label "N. name", by number.
BASES = {
    1: Point(440, 226),
    2: Point(748, 265),
    3: Point(869, 422),
    4: Point(717, 578),
    5: Point(488, 690),
}
# Where a base is tapped to open its panel: its middle, well below its label. Bases 4 and 5
# stand too close to the panel and to the edge; from the others the arrows reach all.
BASE_TAPS = {1: Point(438, 284), 2: Point(746, 322), 3: Point(866, 478)}
# Left of that middle the number is searched: names are centred, so a long one moves it.
NUMBER_LEFT, NUMBER_RIGHT, NUMBER_HALF = 100, 4, 13
# So far left of a number no other digit may stand: base 12 is not base 2.
NUMBER_BEFORE = 8
# From the middle of the label to the middle of each star, from left to right.
STARS = (Point(-27, -25), Point(-2, -31), Point(25, -25))
STAR_HALF = 17

# --- the War Details: tab "Enemy Team" ---------------------------------------------------------
# The white tab and the two buttons below it, each with its word in two shades.
ENEMY_TAB_ON = Region(756, 60, 146, 56)
ATTACKS_TAB = Region(346, 134, 106, 40)
DEFENSES_TAB = Region(776, 134, 124, 40)
# The list scrolls behind this window; its rows are 83.25 apart and 74 high.
TEAM_VIEW = Region(126, 187, 951, 499)
ROW_PITCH = 83.25
# Every row has a dark line right of its number. It begins below the top of the row.
ROW_LINE_X, ROW_LINE_FROM, ROW_LINE_LEN = 188, 5, 60
# When the list is at its end the last row begins here, cut below its content.
# After a swipe that found nothing more to show, the list came to rest 14 px higher.
LAST_ROW_TOP = (602, 616)
# One swipe up the list, from and to: nothing that can be tapped lies between them. It moves
# the list by 363, so every row is in full view at least once.
TEAM_SWIPE = (Point(950, 640), Point(950, 300))
# One drag of the enemy map towards its top, from and to: left of all bases, off every button.
MAP_SWIPE = (Point(270, 230), Point(270, 640))
# Inside a row, from its top.
ROW_NUMBER = Region(129, 8, 58, 50)
ROW_NAME = Region(242, 6, 272, 32)
ROW_STARS = tuple(Region(x, 8, 21, 22) for x in (813, 832, 851))

# --- the panel of a tapped base ------------------------------------------------------------------
# Its light upper edge: 505 with the "Attack!" button, 566 with "Scout" alone.
PANEL_EDGE = Region(385, 495, 100, 90)
PANEL_SIDES = (365, 835)
# The title, from the upper edge down.
PANEL_TITLE = Region(385, 4, 430, 29)
PANEL_LEFT = Region(300, 584, 56, 76)
PANEL_RIGHT = Region(844, 584, 56, 76)
PANEL_ATTACK = Region(682, 570, 136, 60)
# On the Battle Day there is no "Replay": the button stands in the middle, "Scout" below it.
PANEL_ATTACK_DAY = Region(605, 578, 136, 60)

# --- the header of both maps: our clan left, theirs right -----------------------------------
CLAN_NAMES = (Region(345, 33, 203, 29), Region(652, 33, 203, 29))

# --- never tapped --------------------------------------------------------------------------
# Whatever war screen is shown: these areas get no tap of any kind.
FORBIDDEN = {
    "Start War!": Region(700, 625, 215, 75),
    "clan chat": Region(12, 328, 96, 94),
    "War Results": Region(498, 114, 206, 74),
    "War Details": Region(1066, 620, 124, 124),
    "war information": Region(1130, 8, 60, 58),
    # The panel under a tapped base with its arrows, down to the end of the button "Scout"
    # (an attack button is likely there). "View Map" of the result window begins below it.
    "base panel": Region(296, 526, 610, 119),
}
# The same inside the War Details, tab "Enemy Team", with the clan info in view.
DETAILS_FORBIDDEN = {
    "War Log": Region(515, 473, 177, 52),
    "clan statistics": Region(130, 326, 120, 135),
    "clan badges": Region(253, 388, 193, 55),
    "bookmark": Region(1026, 192, 54, 48),
}
# The buttons of an open base panel. Its arrows are the only thing on it that may be used.
PANEL_FORBIDDEN = {
    "Attack!": Region(684, 572, 132, 56),
    "Replay": Region(384, 655, 131, 42),
    "Scout": Region(684, 655, 132, 42),
    "Scout alone": Region(538, 606, 132, 42),
    "panel above": Region(490, 526, 206, 42),
    # On the Battle Day. The left part of this "Scout" is where "View Map" stands in the result
    # window; no kind of tap but that one gets there, and only while that window is read.
    "Attack! (Battle Day)": Region(606, 578, 132, 58),
    "Scout (Battle Day)": Region(656, 655, 82, 42),
    "panel above (Battle Day)": Region(490, 466, 206, 42),
    # The panel of one of our own bases.
    "Scout (own base)": Region(535, 683, 132, 40),
}
