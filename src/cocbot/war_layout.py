"""Where things are on the screens of the clan war (1200x750), measured on the pictures of
24.12.2026: the end of one war and the Preparation Day of another. Buttons and header stand
still; the bases are where the enemy map shows them when it opens (the same in both wars).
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
SPECTATOR = Region(522, 141, 158, 34)

# --- the bases of the enemy map --------------------------------------------------------------
# The middle of each label "N. name", by number.
BASES = {
    1: Point(440, 226),
    2: Point(748, 265),
    3: Point(869, 422),
    4: Point(717, 578),
    5: Point(488, 690),
}
# Left of that middle the number is searched: names are centred, so a long one moves it.
NUMBER_LEFT, NUMBER_RIGHT, NUMBER_HALF = 100, 4, 13
# So far left of a number no other digit may stand: base 12 is not base 2.
NUMBER_BEFORE = 8
# From the middle of the label to the middle of each star, from left to right.
STARS = (Point(-27, -25), Point(-2, -31), Point(25, -25))
STAR_HALF = 17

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
