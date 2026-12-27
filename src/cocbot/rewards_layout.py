"""Where the free rewards are on the 1200x750 frame. Pure data, measured on 23.12.2026.

Three sources: the loot cart above the zoomed-out village, the button of the season or
event pass left of the event bar, and the profile picture with the achievements behind it.
"""

from cocbot.geometry import Point, Region, Size

FRAME = Size(1200, 750)
TEMPLATE_DIR = "rewards"

# --- the village HUD ---------------------------------------------------------------------
# The buttons and the corner where the red badge with a number sits.
PASS_BUTTON = Region(156, 676, 60, 60)
PASS_POINT = Point(183, 712)
# The shield on it, the same in every season: only what the badge and the bouncing arrow
# above it never cover.
PASS_SHIELD = Region(158, 698, 52, 36)
PASS_BADGE = Region(188, 666, 38, 38)
PROFILE_BUTTON = Region(20, 48, 80, 62)
PROFILE_POINT = Point(58, 78)
PROFILE_BADGE = Region(72, 20, 38, 38)

# --- the loot cart -----------------------------------------------------------------------
# Where the cart stood on the reference picture and the view (``ViewFit``) it was taken in.
CART_REFERENCE = Point(133, 257)
CART_VIEW = (1.055, 2.75, 24.555)
CART_PAN = 14
# From the middle of the cart: the search areas of its picture and of "Collect" above it.
CART_HALF = (18, 11)
CART_LABEL_OFF = Point(0, -29)
CART_LABEL_HALF = (19, 7)
CART_TAP = Region(100, 200, 70, 90)
# The bar of the selected cart: its name and its one button ("Collect"; the event treat
# beside it is no button).
CART_TITLE = Region(490, 512, 220, 46)
CART_COLLECT = Region(380, 612, 440, 34)
# From the middle of the button's label to the point tapped.
CART_COLLECT_TAP = Point(0, -24)
CART_BUTTON = Region(400, 556, 400, 96)
# What is in the cart, over it while it is selected: rows of an icon and a small number.
CART_ROWS = ((206, 219), (217, 230), (229, 242))
CART_ICON_X = (103, 109)
CART_NUMBER_X = (111, 168)

# --- the pass ----------------------------------------------------------------------------
PASS_X = Region(1130, 17, 56, 56)
PASS_X_POINT = Point(1158, 45)
PASS_TAB = Region(548, 12, 140, 62)
# The lower row of cards. Left of it is the panel with the price button, above it the
# golden row and the line of the track: neither is ever tapped.
PASS_CARDS = Region(286, 365, 904, 150)
PASS_CLAIM = Region(286, 422, 904, 42)
# On 16:9 the right end of that row is shown here once more (``wide_layouts.SEASON_PASS``).
PASS_CLAIM_MORE = Region(950, 597, 250, 42)
# From a card of the row to the same card there: the two overlap by more than a word.
PASS_MORE_OFF = Point(-134, 175)
# From the top-left of "Claim!" to the green body of its card.
CARD_BODY = Region(4, 58, 60, 10)
PRICE_PANEL = Region(0, 75, 286, 675)
GOLDEN_ROW = Region(0, 75, 1200, 285)
PASS_SWIPE = (Point(450, 380), Point(1100, 380))
SWIPE_MS = 700

# --- a chest and what it held --------------------------------------------------------------
HAMMERS = Region(470, 572, 240, 66)
CHEST_POINT = Point(592, 420)
CHEST_AREA = Region(510, 340, 170, 140)
CONTINUE = Region(500, 590, 220, 80)
CONTINUE_POINT = Point(609, 630)

# --- the profile -------------------------------------------------------------------------
PROFILE_X = Region(1030, 57, 56, 56)
PROFILE_X_POINT = Point(1058, 85)
PROFILE_TAB = Region(120, 62, 150, 52)
PROFILE_TAB_BADGE = Region(240, 46, 34, 34)
# The column of the green "Claim Reward" buttons, only where a whole button shows.
PROFILE_CLAIMS = Region(888, 192, 172, 500)
PROFILE_LIST = Region(130, 192, 940, 496)
LIST_SWIPE = (Point(600, 620), Point(600, 260))

# Never tapped, whatever else is allowed: offers, the shop, "Battle", other tabs, chat.
FORBIDDEN: dict[str, Region] = {
    "free_gems": Region(1085, 325, 115, 100),
    "shop": Region(1060, 615, 140, 135),
    "battle": Region(10, 585, 130, 160),
    "chat": Region(10, 325, 100, 95),
    "gems": Region(995, 135, 205, 95),
}
PASS_FORBIDDEN: dict[str, Region] = {
    "price_panel": PRICE_PANEL,
    "golden_row": GOLDEN_ROW,
}
PROFILE_FORBIDDEN: dict[str, Region] = {"tabs": Region(105, 45, 922, 137)}
