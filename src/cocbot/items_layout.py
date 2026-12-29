"""Where things are on the backpack ("Magic Items") and on the event treat bar. Pure data.

Measured on the English captures of 21.12. (``captures/en/more/*_m04 .. m10``) at
1200x750: the backpack button right of the treat box at the bottom right of the village,
the "Magic Items" window it opens (rows of items, an item's dialog with a red "Sell" and,
for some items, a green "Use"), and the bar of event treats the box opens over the village.

Every item the captures show, by the title of its dialog (``ITEMS``): ``use`` says whether
its dialog shows the green "Use" (the others are used elsewhere: on a building, a wall, in
the Builder Base, at the barracks, or not owned) and ``target`` names what such an item
would be used on (never done: only logged, the target's dialog was never captured).
"""

from dataclasses import dataclass

from cocbot.geometry import Point, Region, Size

FRAME = Size(1200, 750)
TEMPLATE_DIR = "items"


@dataclass(frozen=True)
class ItemSpec:
    name: str
    title: str
    # The dialog shows the green "Use" (captured): only these are ever used by the bot.
    use: bool
    effect: str
    # Items used on something else (a building, a wall): what. Logged only.
    target: str = ""


ITEMS: tuple[ItemSpec, ...] = (
    ItemSpec("power_potion", "Power Potion", True, "troops, spells, sieges at max level 1h"),
    ItemSpec("resource_potion", "Resource Potion", True, "resource collectors boosted 1d"),
    ItemSpec("builder_potion", "Builder Potion", True, "builders 10x speed 1h (home village)"),
    ItemSpec("clock_tower_potion", "Clock Tower Potion", False, "Builder Base clock tower 30m"),
    ItemSpec("hero_potion", "Hero Potion", True, "heroes and pets at max level 1h"),
    ItemSpec("research_potion", "Research Potion", True, "laboratory 24x speed 1h"),
    ItemSpec("super_potion", "Super Potion", False, "one super troop for 3 days"),
    ItemSpec("builder_star_jar", "Builder Star Jar", False, "Builder Base star bonus"),
    ItemSpec("shovel_of_obstacles", "Shovel of Obstacles", False, "one obstacle movable"),
    ItemSpec(
        "book_of_building",
        "Book of Building",
        False,
        "finish one building upgrade at once",
        "the longest running building upgrade",
    ),
    ItemSpec("rune_of_builder_elixir", "Rune of Builder Elixir", False, "fill Builder Base elixir"),
    ItemSpec(
        "wall_ring",
        "Wall Ring",
        False,
        "upgrade one wall piece",
        "a wall piece of the lowest level",
    ),
    ItemSpec(
        "hammer_of_building",
        "Hammer of Building",
        False,
        "upgrade one building at once (needs a free builder)",
        "the next building upgrade while a builder is free",
    ),
    ItemSpec("pet_potion", "Pet Potion", False, "pet upgrades 24x speed 1h (none owned: 0/5)"),
)
ITEM_NAMES = {spec.name: spec for spec in ITEMS}
# Potions the rules may use (their dialog has "Use").
USABLE = tuple(spec.name for spec in ITEMS if spec.use)
# Items with a target: detected and logged as "would use ... on ...", never used.
TARGETED = tuple(spec.name for spec in ITEMS if spec.target)
# Items with an icon template for the backpack's slots: the Pet Potion was only seen
# greyed out (0/5), so it has none and is never found.
WITH_ICON = tuple(spec.name for spec in ITEMS if spec.name != "pet_potion")

# --- the village HUD ---------------------------------------------------------------------
BACKPACK_BUTTON = Region(980, 673, 68, 68)
BACKPACK_POINT = Point(1013, 707)
BACKPACK_SEARCH = Region(972, 665, 84, 84)
BOX_BUTTON = Region(893, 673, 68, 68)
BOX_POINT = Point(921, 712)
BOX_SEARCH = Region(888, 672, 60, 66)
# Never tapped by this feature: the gem offer ("Free!"), the shop ("Build"), "Battle".
FREE_GEMS = Region(1095, 325, 95, 95)
SHOP_BUTTON = Region(1065, 620, 135, 130)
BATTLE_BUTTON = Region(10, 620, 125, 130)

# --- the "Magic Items" window ------------------------------------------------------------
BAG_HEADER_SEARCH = Region(355, 118, 165, 42)
BAG_X = Region(1112, 114, 44, 44)
BAG_X_POINT = Point(1133, 136)
# The item icons of the two visible rows: slot centres (icon centre, not the count).
SLOT_X = (155, 305, 455, 605, 750, 900, 1045)
SLOT_Y = (290, 440)
SLOT_SEARCH = 18  # the icon is searched this far around its slot
ICON_SIZE = 56
# Where an item is tapped: anywhere inside the grid of the two rows.
GRID = Region(90, 240, 1020, 290)

# --- an item's dialog --------------------------------------------------------------------
TITLE_SEARCH = Region(440, 116, 320, 40)
DIALOG_X = Region(882, 114, 44, 44)
DIALOG_X_POINT = Point(903, 135)
USE_SEARCH = Region(686, 528, 220, 88)
USE_POINT = Point(795, 570)
USE_AREA = Region(700, 538, 190, 64)
SELL_SEARCH = Region(292, 528, 222, 88)
# The whole red "Sell" button with a margin: no input of this feature ever lands here.
SELL_FORBIDDEN = Region(285, 520, 236, 104)

# --- the treat bar -----------------------------------------------------------------------
# The bar of cards above the box (x 432..965, y 518..647); cards come every ~122 px.
BAR = Region(430, 515, 540, 135)
# The green "Use" banner on top of a usable card, the "i" of an active one.
BANNER_SEARCH = Region(430, 518, 540, 32)
CARD_WIDTH = 106
# Left edge of a card relative to the "Use" text of its banner (the template's left) and
# to its "i" (an active card); the treat icon and the expiry line ("21H 52M") lie in fixed
# bands below, from the card's left edge.
CARD_FROM_USE = -12
CARD_FROM_INFO = -79
ICON_X = (10, 100)
ICON_Y = (538, 606)
EXPIRY_X = (4, 112)
EXPIRY_Y = (606, 636)
# Treat icons and what they are. The cake is the loot boost: an active one shows
# "Battles Left: 3/3" and the search shows "Loot Available 2x" with the same cake. The
# cupcake's effect was never captured; the lollipop ("3x Defense") was only seen active.
TREATS = ("cake", "cupcake", "lollipop")

# --- the confirm dialog after "Use" ------------------------------------------------------
# Measured on the live capture of 21.12. 13:13 (Builder Potion): "Speed Up Builders?" over
# the dimmed backpack, a red X, and one blue button with the item count ("1") and the
# item's own icon. Its title is centred: "Speed Up" starts further right for a longer one.
# The Power Potion's (21.12. 16:12) is the same dialog titled "Boost Troops and Spells?", the
# Hero Potion's (29.12. 20:58) "Boost Heroes?".
CONFIRM_TITLE_SEARCH = Region(340, 222, 456, 54)
# The title template each item's confirm must show: another item's title is refused.
CONFIRM_TITLES = {
    "builder_potion": "confirm_speed_up",
    "power_potion": "confirm_boost_troops",
    "hero_potion": "confirm_boost_heroes",
}
CONFIRM_X = Region(796, 222, 64, 60)
CONFIRM_X_POINT = Point(826, 252)
# The blue button; taps of the confirm land only inside its inner part.
CONFIRM_BUTTON = Region(492, 409, 211, 98)
CONFIRM_AREA = Region(505, 418, 185, 80)
CONFIRM_POINT = Point(597, 456)
# Left of the item icon (the count and the blue body) and the icon itself.
CONFIRM_BODY = Region(500, 412, 140, 90)
CONFIRM_ICON_SEARCH = Region(628, 410, 84, 94)
# After the confirm, under the item's slot centre: its count ("3/5") and the green timer
# of the running potion ("59m 56s"), as offsets (dx, dy, w, h) from the icon centre.
COUNT_BELOW = (-45, 50, 90, 28)
TIMER_BELOW = (-50, 88, 100, 22)
