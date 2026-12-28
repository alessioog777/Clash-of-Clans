"""Where the game puts its buttons and windows on a 16:9 screen, seen from the 16:10 picture.

The bot knows the game as a picture of 1200x750. At 16:9 the game draws the same things at the
same size, but the ones at the left and right edge stay at their edge, windows stay in the
middle and a few things have another size. A ``Layout`` says for one kind of screen which part
of the wide picture belongs where in the frame of 1200x750 (``wide_view`` draws it and sends
every tap back the same way).

Everything here was measured on 27.12.2026 on pictures of a game of 1613x907 against pictures
of the same account at 16:10. Wide coordinates are those of a picture 750 pixels high (1333.8
wide). A part keeps its distance to its side: ``L`` and ``R`` the edges, ``C`` the middle; down
it hangs from the top ``T``, the middle ``M`` or the bottom ``B``.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from cocbot.geometry import Region, Size

FRAME = Size(1200, 750)
# The width of the frame by that of the wide picture: the lowest zoom of a map is bound to the
# width, so there the map is larger by this much (``WHOLE``: the scale that undoes it).
WHOLE = 0.0

# Scales of what is not as large as at 16:10.
PANEL = 0.9093  # the panel of the builders and the laboratory
NIGHT_PANEL = 0.9045  # the same at night: names are read best at this one
ARMY = 1.1036
BAG = 1.1115
WAR_GROUND = 1.1119


@dataclass(frozen=True)
class Part:
    """``box`` of the frame shows the wide picture at ``scale``, held at a side."""

    box: Region
    side: str
    scale: float = 1.0
    hold: str = "T"
    dx: float = 0.0
    dy: float = 0.0
    # Shows once more what the base shows too: the base may still be tapped there.
    again: bool = False

    def x(self, wide: float) -> tuple[float, float]:
        """(factor, shift): the frame's x is at factor * x + shift of a picture ``wide``."""
        k = self.scale or wide / FRAME.width
        at, to = {"L": (0, 0.0), "C": (600, wide / 2), "R": (1200, wide)}[self.side]
        return k, to + self.dx - at * k

    def y(self, wide: float) -> tuple[float, float]:
        k = self.scale or wide / FRAME.width
        at = {"T": 0, "M": 375, "B": 750}[self.hold]
        return k, at + self.dy - at * k


ALL = Region(0, 0, FRAME.width, FRAME.height)


@dataclass(frozen=True)
class Sharpen:
    """A picture drawn at another size is softer than the templates; most readers live with
    it, some do not."""

    box: Region
    by: float
    # The same for a picture that is smaller than the frame (a small screen). Tried with three
    # ways to make a picture small: more of it and the title of the builders is not known.
    small: float


@dataclass(frozen=True)
class Layout:
    name: str
    base: Part
    parts: tuple[Part, ...] = ()
    # Also there, not shown, and never to be tapped through the base.
    keep_out: tuple[Part, ...] = ()
    # The base shows the map: points of it are asked for without having been seen.
    has_map: bool = False
    # The counters at the upper right are not in the frame: the device tells from the wide
    # picture whether the game is dimmed.
    ask_strip: bool = False
    sharpen: Sharpen | None = None


def _many(side: str, dx: float, *boxes: tuple[int, int, int, int]) -> tuple[Part, ...]:
    return tuple(Part(Region(*box), side, dx=dx) for box in boxes)


_MAP = Part(ALL, "C", WHOLE, "M")
_MIDDLE = Part(ALL, "C", dx=0.5)
_HOME = Part(ALL, "C", dx=-0.2)

_HOME_HUD = (
    *_many(
        "L",
        0.15,
        (0, 8, 250, 108),  # the player
        (0, 130, 86, 76),  # the league
        (0, 326, 110, 98),  # chat
        (0, 430, 108, 78),  # war
        (0, 585, 134, 165),  # Attack with the stars above it
        (0, 668, 572, 82),  # shield, calendar, news
    ),
    *_many(
        "R",
        0.45,
        (944, 10, 256, 88),  # gold and elixir
        (1004, 98, 196, 128),  # dark elixir, gems, shield
        (1092, 326, 108, 98),  # Free
        (1062, 565, 138, 185),  # builders, laboratory, Build
        (888, 666, 312, 84),  # box and bag
    ),
)
# Left of the open panel, which is narrower than at 16:10.
_BESIDE_PANEL = _many(
    "R",
    36.1,
    (549, 8, 256, 90),
    (609, 98, 196, 190),
    (700, 575, 105, 91),
    (489, 666, 316, 84),
)
_PANEL = (
    Part(Region(805, 0, 395, 664), "R", PANEL, dx=0.45),
    Part(Region(805, 664, 395, 86), "R", PANEL, "B", dx=0.45),
)
_CHAT = Part(Region(0, 326, 110, 98), "L", dx=0.15)
_COUNTERS = _many("R", 0.45, (944, 0, 256, 73))

# The pills "Army Boosted" and "Boost Heroes" of a battle stay left of the troop bar: a tap on
# one may open a window that takes gems.
_PILLS = Region(150, 566, 354, 54)
# At night the right one is wider: "Heroes Boosted".
_NIGHT_PILLS = Region(150, 534, 372, 56)

_BATTLE_HUD = (
    *_many("L", 0.0, (0, 0, 270, 62), (0, 62, 210, 153)),  # the enemy, the loot
    *_many("R", 0.2, (940, 0, 260, 140)),  # own counters
    *_many("C", 1.55, (520, 0, 160, 70)),  # the clock
    *_many("L", 0.5, (6, 560, 149, 60)),  # End Battle
    *_many("R", 0.3, (1005, 520, 195, 100), (1110, 385, 90, 135)),  # Next or damage, speed
    *_many("C", 1.55, (0, 620, 1200, 130)),  # the troop bar
)
_NIGHT_HUD = (
    *_many("L", 0.0, (0, 0, 250, 90), (0, 125, 205, 80), (10, 325, 96, 96), (10, 590, 130, 160)),
    *_many("L", 0.0, (148, 645, 72, 105), (240, 655, 335, 95)),
    *_many("R", 0.2, (940, 0, 260, 142), (1090, 325, 110, 100), (885, 650, 170, 100)),
    *_many("R", 0.2, (1060, 565, 140, 185)),
)
_NIGHT_BATTLE_HUD = (
    *_many("L", 0.0, (0, 0, 270, 70)),
    *_many("R", 0.2, (930, 0, 270, 70)),
    *_many("C", 1.55, (500, 0, 200, 70)),
    *_many("L", 0.6, (6, 533, 149, 55)),
    *_many("R", 0.2, (1003, 548, 197, 66)),
    *_many("R", 0.6, (1110, 385, 90, 143)),
    *_many("C", 0.7, (0, 622, 1200, 128)),
)

# What every other window is shown with. No picture proves where its buttons are, so nothing
# is assumed: the middle of the picture as it is. Seen through it, what lies at the edges of a
# lit village or battle is still never tapped.
WINDOW = Layout(
    "window",
    _MIDDLE,
    keep_out=(
        *_many("R", 0.45, (995, 135, 205, 95), (1085, 325, 115, 100), (1060, 555, 140, 195)),
        *_many("L", 0.15, (10, 325, 100, 95), (10, 555, 130, 195)),
    ),
    ask_strip=True,
)
VILLAGE = Layout("village", _HOME, _HOME_HUD, has_map=True)
STORAGE_TIP = Layout(
    "storage_tip",
    _HOME,
    (*_HOME_HUD, *_many("R", 0.45, (826, 38, 374, 200))),
    has_map=True,
)
TREATS = Layout(
    "treats", _HOME, (*_HOME_HUD, *_many("R", 0.45, (425, 510, 775, 240))), has_map=True
)
# The buttons of a selected building, in the middle of what the panel leaves free.
_BAR_BESIDE_PANEL = Part(Region(0, 440, 700, 310), "C", dx=17.7)
MENU = Layout(
    "menu",
    _HOME,
    (_BAR_BESIDE_PANEL, _CHAT, *_BESIDE_PANEL, *_PANEL),
    has_map=True,
    sharpen=Sharpen(Region(805, 0, 395, 750), 0.0, small=0.1),
)
MENU_FILTER = Layout(
    "menu_filter",
    _HOME,
    (*MENU.parts, Part(Region(205, 60, 679, 390), "R", dx=36.1, dy=1.9)),
)
ATTACK_MENU = Layout(
    "attack_menu",
    Part(ALL, "L", dx=0.15),
    _many("R", 0.45, (950, 0, 250, 750), (944, 0, 6, 98)),
)
ARMY_WINDOW = Layout(
    "army",
    Part(ALL, "C", ARMY, "M", dy=0.8),
    (*_COUNTERS, *_many("L", 0.15, (0, 684, 160, 66))),
)
BACKPACK = Layout("backpack", Part(ALL, "C", BAG, "M", dx=0.15), _COUNTERS)
RESULT = Layout(
    "result",
    Part(ALL, "C", dx=0.2),
    (*_many("L", 0.0, (0, 0, 270, 70)), *_many("R", 0.2, (940, 0, 260, 140))),
)
# The result of an attack on the own village: nothing at the edges but "Return Home".
ATTACKED = Layout("attacked", RESULT.base, _many("L", 0.15, (0, 610, 146, 140)))
# "Welcome Back Chief!" is larger than at 16:10, its title not quite as much: measured on a
# picture of a player (28.12., 1587x893).
WELCOME = Layout(
    "welcome",
    Part(ALL, "C", 1.04, "M"),
    (Part(Region(370, 70, 460, 62), "C", 1.026, "M"),),
    keep_out=WINDOW.keep_out,
    ask_strip=True,
)
# The season pass: its price hangs on the left edge, the tabs and the X on the right one. The
# lower row of cards runs from edge to edge; its right end, for which the frame has no room, is
# shown below, where the reader of the cards looks too (``rewards_layout.PASS_CLAIM_MORE``). It
# begins more than a "Claim!" left of where the frame ends, so one of the two has it whole.
SEASON_PASS = Layout(
    "season_pass",
    Part(ALL, "L"),
    (
        *_many("R", 0.45, (440, 0, 760, 75)),
        Part(Region(950, 540, 250, 150), "R", dy=-175, again=True),
    ),
)
WAR_RESULTS = Layout(
    "war_results",
    _HOME,
    (_CHAT, *_many("L", 0.15, (0, 618, 130, 132)), *_many("R", 0.45, (1130, 0, 70, 70))),
)
WAR_MAP = Layout(
    "war_map",
    Part(ALL, "C", WAR_GROUND, "T", dx=-0.2),
    (
        *_many("C", -0.2, (325, 20, 550, 175)),
        *_many("L", 0.15, (0, 290, 110, 134), (0, 555, 130, 195)),
        *_many("R", 0.45, (1066, 0, 134, 130), (1066, 290, 134, 140), (1062, 552, 138, 198)),
    ),
    has_map=True,
)
BATTLE = Layout(
    "battle",
    _MAP,
    _BATTLE_HUD,
    keep_out=(Part(_PILLS, "L"), *_many("C", 1.55, (385, 570, 355, 50))),
    has_map=True,
    # The troop bar: as soft as it is, no hero card was read.
    sharpen=Sharpen(Region(0, 620, 1200, 130), 0.2, small=0.5),
)
NIGHT_VILLAGE = Layout("night_village", _MAP, _NIGHT_HUD, has_map=True)
# With the clock tower selected: its name and its buttons are no part of the map, and as large
# as at 16:10. Bubbles are not searched here, one below them would be tapped beside it.
NIGHT_CLOCK = Layout(
    "night_clock",
    NIGHT_VILLAGE.base,
    (*NIGHT_VILLAGE.parts, *_many("C", 0.7, (330, 505, 540, 158))),
    has_map=True,
)
NIGHT_MENU = Layout(
    "night_menu",
    _MAP,
    (
        *_many("R", 36.2, (600, 0, 205, 142)),
        Part(Region(805, 0, 395, 660), "R", NIGHT_PANEL),
        Part(Region(805, 660, 395, 90), "R", NIGHT_PANEL, "B"),
    ),
    keep_out=(*_many("R", 36.2, (700, 575, 105, 91), (489, 666, 316, 84)), _CHAT),
    has_map=True,
    # Names and levels of the rows: 3 of 6 names were read without, 4 with it.
    sharpen=Sharpen(Region(805, 0, 395, 750), 0.3, small=0.6),
)
# A window over that panel, which stays visible, darkened, at the right edge: which of its rows
# has the white frame tells what a window of the star laboratory offers.
NIGHT_OFFER = Layout(
    "night_offer",
    WINDOW.base,
    (Part(Region(1071, 0, 129, 660), "R", NIGHT_PANEL),),
    keep_out=WINDOW.keep_out,
    ask_strip=True,
    sharpen=Sharpen(Region(1071, 0, 129, 660), 0.3, small=0.5),
)
NIGHT_START = Layout(
    "night_start",
    Part(ALL, "C", 1.051, "M", dx=0.7, dy=-0.8),
    _many("R", 0.2, (940, 0, 260, 95)),
)
NIGHT_ARMY = Layout(
    "night_army", Part(ALL, "C", dx=1.6, dy=-1.0), _many("R", 0.2, (940, 0, 260, 95))
)
NIGHT_BATTLE = Layout(
    "night_battle",
    _MAP,
    _NIGHT_BATTLE_HUD,
    keep_out=(Part(_NIGHT_PILLS, "L"),),
    has_map=True,
)
NIGHT_RESULT = Layout(
    "night_result",
    Part(ALL, "C", dx=0.2),
    (*_many("L", 0.0, (0, 0, 270, 70)), *_many("R", 0.2, (930, 0, 270, 70))),
)

LAYOUTS: Mapping[str, Layout] = {
    layout.name: layout
    for layout in (
        WINDOW,
        VILLAGE,
        STORAGE_TIP,
        TREATS,
        MENU,
        MENU_FILTER,
        ATTACK_MENU,
        ARMY_WINDOW,
        BACKPACK,
        RESULT,
        ATTACKED,
        WELCOME,
        SEASON_PASS,
        WAR_RESULTS,
        WAR_MAP,
        BATTLE,
        NIGHT_VILLAGE,
        NIGHT_CLOCK,
        NIGHT_MENU,
        NIGHT_OFFER,
        NIGHT_START,
        NIGHT_ARMY,
        NIGHT_BATTLE,
        NIGHT_RESULT,
    )
}
