"""The only path from the night routine to ``device.tap``, ``swipe`` and ``wheel``.

Every kind of tap has the band it must lie in, the areas that are never tapped while it is
on screen, and a budget per trip, all in code. That the button is really there is the
caller's look right before. Swipes have fixed ends; ``pan`` drags the map around the middle of
the screen, by as much as is asked for. On a dry-run device the first input is
logged and the trip ends (``DryStop``).
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from cocbot.device import Device, sends_input
from cocbot.errors import BotError
from cocbot.geometry import MapPoint, Point, Region
from cocbot.night_layout import (
    ARMY_CARDS,
    ARMY_MINUS,
    ARMY_POOL,
    ARMY_RESERVE,
    CARD_POINTS,
    CHANGE_CLOSE,
    COUNTER_BARS,
    HERO_SWAP,
    HERO_TAKE,
    POTION_X,
    SEARCH_CANCEL,
    SPEED,
    TROOP_SWAPS,
    TROOP_TAKE,
    X_ARMY,
    X_BOOST,
    X_CART,
    X_DIALOG,
    X_MENU,
    X_START,
    X_TROOP,
)
from cocbot.rewards_tap import DryStop as DryStop
from cocbot.supervisor import format_event
from cocbot.wide_layouts import NIGHT_BATTLE, NIGHT_VILLAGE, VILLAGE, Layout
from cocbot.wide_view import hidden

log = logging.getLogger("cocbot.night")

AFTER_TAP_S = 0.8
SWIPE_MS = 700
X_HALF = 20
CARD_HALF = 25
MINUS_HALF = 9


class NightError(BotError):
    """The night routine refused an input: outside its band or over its budget. A mistake
    of the routine, never a state of the game."""

    exit_code = 3


# What is never tapped while the HUD of a village is shown (both villages have it alike).
HUD_FORBIDDEN: Mapping[str, Region] = {
    "profile and trophies": Region(15, 20, 185, 185),
    "chat": Region(15, 330, 90, 90),
    "shop": Region(1095, 330, 95, 90),
    # Its buttons answer above their picture: (238, 645) opened the pass (live 24.12.).
    "event bar": Region(135, 625, 430, 125),
    "inventory and bag": Region(890, 672, 158, 78),
    **{f"counter {i}": bar for i, bar in enumerate(COUNTER_BARS)},
}
# Over the troop bar of a battle: "Surrender" / "End Battle", the hints, the speed button.
BATTLE_FORBIDDEN: Mapping[str, Region] = {
    "end battle": Region(0, 535, 335, 55),
    "right edge": Region(1060, 400, 140, 240),
    "header": Region(430, 0, 340, 70),
    "names": Region(0, 0, 270, 95),
}


@dataclass(frozen=True)
class NightKind:
    band: Region
    budget: int
    forbidden: Mapping[str, Region] = field(default_factory=dict)
    # This tap pays: ``night_state`` notes it first.
    spends: bool = False
    # Only this close to one of these points (across and down): buttons in a row.
    spots: tuple[Point, ...] = ()
    half: int = 0
    # The pause after the tap, in seconds: a battle does not wait.
    after: float = AFTER_TAP_S


def _x(at: Point, budget: int = 8) -> NightKind:
    return NightKind(Region(at.x - X_HALF, at.y - X_HALF, 2 * X_HALF, 2 * X_HALF), budget)


KINDS: Mapping[str, NightKind] = {
    # -- the two boats --
    "boat_home": NightKind(Region(135, 480, 265, 185), 2, HUD_FORBIDDEN),
    "boat_back": NightKind(Region(850, 20, 325, 220), 4, HUD_FORBIDDEN),
    # -- collecting --
    "bubble": NightKind(Region(150, 140, 910, 430), 16, HUD_FORBIDDEN),
    "cart": NightKind(Region(700, 25, 310, 265), 4, HUD_FORBIDDEN),
    "cart_collect": NightKind(Region(820, 610, 180, 45), 2),
    "clock": NightKind(Region(150, 140, 910, 430), 2, HUD_FORBIDDEN),
    "free_boost": NightKind(Region(660, 560, 92, 88), 1, HUD_FORBIDDEN),
    # The same on 16:9, where the bar was seen with a button less.
    "free_boost_wide": NightKind(Region(606, 560, 146, 88), 1, HUD_FORBIDDEN),
    "boost_go": NightKind(Region(500, 447, 205, 86), 1),
    "bonus_okay": NightKind(Region(520, 550, 160, 47), 4),
    # -- the panel --
    "build": NightKind(Region(1075, 630, 105, 105), 24, HUD_FORBIDDEN),
    "tab_builders": NightKind(Region(815, 670, 180, 75), 24),
    "tab_lab": NightKind(Region(1010, 670, 180, 75), 24),
    "row": NightKind(Region(815, 60, 220, 590), 20),
    "buy": NightKind(Region(505, 570, 200, 85), 9, spends=True),
    # The button of a troop's window. Both share one budget (``NightTapper.left``).
    "buy_troop": NightKind(Region(840, 615, 185, 75), 9, spends=True),
    # "Not now" of the window "Notifications", which may come up after an upgrade began.
    "not_now": NightKind(Region(411, 485, 130, 38), 6),
    # -- the battle --
    "battle": NightKind(Region(20, 632, 108, 103), 18, HUD_FORBIDDEN),
    "find_now": NightKind(Region(790, 450, 238, 78), 10),
    # Of the search for an opponent. In a battle the ground lies there: only while it is shown.
    "search_cancel": NightKind(Region(SEARCH_CANCEL.x - 50, SEARCH_CANCEL.y - 12, 100, 24), 12),
    "edit_army": NightKind(Region(312, 558, 145, 52), 8),
    "army_minus": NightKind(
        Region(300, 310, 640, 40),
        28,
        spots=tuple(
            Point(card.x + ARMY_MINUS[0], card.y + ARMY_MINUS[1])
            for card in (*ARMY_CARDS, ARMY_RESERVE)
        ),
        half=MINUS_HALF,
    ),
    "army_pool": NightKind(ARMY_POOL, 28),
    "card": NightKind(
        Region(130, 645, 770, 35), 900, spots=CARD_POINTS, half=CARD_HALF, after=0.12
    ),
    # Beside the window "Change Troops", only while it is open.
    "change_close": NightKind(
        Region(CHANGE_CLOSE.x - 10, CHANGE_CLOSE.y - 10, 20, 20), 40, after=0.35
    ),
    # The X of "Boost Troops and Spells?", opened by a tap beside "Boost Army".
    "boost_close": NightKind(Region(POTION_X.x - 10, POTION_X.y - 10, 20, 20), 6, after=0.35),
    # The green button on the hero's card, and a hero in the window it opens.
    "swap_hero": NightKind(HERO_SWAP, 12, after=0.3),
    "take_hero": NightKind(HERO_TAKE, 12, after=0.3),
    # The same for a troop of the first stage.
    "swap_troop": NightKind(
        Region(251, 709, 476, 20),
        60,
        spots=tuple(button.center() for button in TROOP_SWAPS),
        half=8,
        after=0.3,
    ),
    "take_troop": NightKind(TROOP_TAKE, 60, after=0.3),
    "ground": NightKind(Region(150, 95, 860, 517), 300, BATTLE_FORBIDDEN, after=0.35),
    "speed": NightKind(SPEED, 24, after=0.3),
    "return_home": NightKind(Region(520, 612, 160, 43), 8),
    # -- the red X of each window --
    "x_cart": _x(X_CART),
    "x_menu": _x(X_MENU, 30),
    "x_dialog": _x(X_DIALOG, 24),
    "x_troop": _x(X_TROOP, 24),
    "x_start": _x(X_START),
    "x_army": _x(X_ARMY),
    "x_boost": _x(X_BOOST),
}
# What is tapped on the map, and the screen it is on: at 16:9 more of the map lies under the
# buttons (``wide_view``).
ON_MAP: Mapping[str, Layout] = {
    "boat_home": VILLAGE,
    "boat_back": NIGHT_VILLAGE,
    "bubble": NIGHT_VILLAGE,
    "cart": NIGHT_VILLAGE,
    "clock": NIGHT_VILLAGE,
    "ground": NIGHT_BATTLE,
}
# Fixed swipes: the ends, and how often per trip.
SWIPES: Mapping[str, tuple[Point, Point, int]] = {
    "to_outpost": (Point(300, 220), Point(900, 560), 4),
    "to_village": (Point(900, 560), Point(300, 220), 6),
    "view_down": (Point(600, 250), Point(600, 520), 6),
    "list_down": (Point(925, 560), Point(925, 230), 120),
    "list_up": (Point(925, 230), Point(925, 560), 120),
}
WHEEL_AT = Point(600, 360)
WHEEL_BUDGET = 8
# A drag of the map: its middle is ``WHEEL_AT``, so both ends stay clear of the HUD. A shorter
# one could be taken for a tap on what lies there.
PAN_MAX = (600, 360)
PAN_MIN = 40
PAN_BUDGET = 24


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def check_point(kind: str, point: Point) -> None:
    """``NightError`` unless a tap of ``kind`` may go to ``point``."""
    rule = KINDS.get(kind)
    if rule is None:
        raise NightError(f"the night tapper has no kind {kind!r}")
    where = f"{kind}: point ({point.x}, {point.y})"
    if not _inside(point, rule.band):
        raise NightError(f"{where} is outside its band")
    if rule.spots and not any(
        abs(point.x - at.x) <= rule.half and abs(point.y - at.y) <= rule.half for at in rule.spots
    ):
        raise NightError(f"{where} is beside its buttons")
    for name, region in rule.forbidden.items():
        if _inside(point, region):
            raise NightError(f"{where} lies in the forbidden area {name}")


def allowed(kind: str, point: Point) -> bool:
    """Whether a tap of ``kind`` may go to ``point``; not under a button of a 16:9 screen
    either (a fixed point there is no mistake: the device sends nothing and says so)."""
    if kind in ON_MAP and hidden(ON_MAP[kind], point):
        return False
    try:
        check_point(kind, point)
    except NightError:
        return False
    return True


class NightTapper:
    """One instance per trip; ``sent`` is every input it sent, in order."""

    def __init__(self, device: Device, sleep: Callable[[float], None]) -> None:
        self._device = device
        self._sleep = sleep
        self.sent: list[str] = []

    def left(self, kind: str) -> int:
        if kind == "wheel":
            return WHEEL_BUDGET - self.sent.count(kind)
        if kind == "pan":
            return PAN_BUDGET - self.sent.count(kind)
        if kind in KINDS and KINDS[kind].spends:
            paid = sum(self.sent.count(name) for name, rule in KINDS.items() if rule.spends)
            return KINDS[kind].budget - paid
        budget = SWIPES[kind][2] if kind in SWIPES else KINDS[kind].budget
        return budget - self.sent.count(kind)

    def _count(self, kind: str) -> None:
        if self.left(kind) <= 0:
            raise NightError(f"{kind}: its budget is used up")
        self.sent.append(kind)

    def tap(self, kind: str, point: Point) -> None:
        check_point(kind, point)
        self._count(kind)
        log.info(format_event("night_tap", kind=kind, x=point.x, y=point.y))
        self._device.tap(MapPoint.of(point) if kind in ON_MAP else point)
        self._after(kind)

    def swipe(self, kind: str) -> None:
        start, end, _ = SWIPES[kind]
        self._count(kind)
        log.info(format_event("night_swipe", kind=kind))
        if not kind.startswith("list"):
            start = MapPoint.of(start)
        self._device.swipe(start, end, SWIPE_MS)
        self._after(kind)

    def pan(self, dx: int, dy: int) -> None:
        """Drag the map by (dx, dy), at most ``PAN_MAX`` at once."""
        dx = min(max(dx, -PAN_MAX[0]), PAN_MAX[0])
        dy = min(max(dy, -PAN_MAX[1]), PAN_MAX[1])
        if max(abs(dx), abs(dy)) < PAN_MIN:
            raise NightError(f"pan: ({dx}, {dy}) is no drag")
        start = Point(WHEEL_AT.x - dx // 2, WHEEL_AT.y - dy // 2)
        self._count("pan")
        log.info(format_event("night_pan", dx=dx, dy=dy))
        self._device.swipe(MapPoint.of(start), Point(start.x + dx, start.y + dy), SWIPE_MS)
        self._after("pan")

    def wheel(self, notches: int) -> None:
        """Turn the wheel over the middle of the map. ``InputError``: the backend has none."""
        if notches == 0 or abs(notches) > 10:
            raise NightError(f"wheel: {notches} notches")
        self._count("wheel")
        log.info(format_event("night_wheel", notches=notches))
        self._device.wheel(MapPoint.of(WHEEL_AT), notches)
        self._after("wheel")

    def _after(self, kind: str) -> None:
        if not sends_input(self._device):
            raise DryStop(kind)
        self._sleep(KINDS[kind].after if kind in KINDS else AFTER_TAP_S)
