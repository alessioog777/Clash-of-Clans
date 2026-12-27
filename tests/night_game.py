"""An offline game with both villages for the tests of ``cocbot night``.

The pictures are those of ``tests/data/night`` (no names). ``NightGame`` is the device: it
answers taps as the game does and fails the test on a tap that must never happen. What the
counters show is ``gold``/``elixir`` of the game, not the numbers of the pictures: see
``patch_counters``.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache

import numpy as np
import upgrade_rig
from fakes import FakeClock
from frames import SIZE, data, put
from obstacles_game import CLASSIFIER, Memo

from cocbot import night_bubbles as bubbles_module
from cocbot import night_collect, night_flow, night_menu, night_travel, night_upgrade
from cocbot.errors import InputError
from cocbot.geometry import Frame, Point, Region
from cocbot.night_bubbles import NightBubble, night_bubbles
from cocbot.night_config import NightConfig
from cocbot.night_hand import NightHand
from cocbot.night_rows import NightDialog, night_panel, read_night_dialog, read_night_page
from cocbot.night_state import NightLog
from cocbot.night_tap import KINDS, SWIPES, NightTapper
from cocbot.night_travel import NightTravel
from cocbot.night_view import cart_place, find_boat, night_view
from cocbot.state import Resources

SHORE_AT = Point(200, 540)
# The badge above the hull.
HOME_BOAT = Point(283, 591)
# The two windows' places where a tap would be a disaster, per picture.
NEVER = {
    "home": (Region(1060, 615, 140, 135), Region(15, 20, 185, 185), Region(10, 585, 130, 160)),
    "night": (Region(1095, 330, 95, 90), Region(1000, 100, 50, 40), Region(890, 672, 158, 78)),
}
WINDOWS = {
    "cart": "cart.png",
    "boost": "boost.png",
    "dialog": "dialog.png",
    "troop": "troop_dialog.png",
    "units": "upgrade_units.png",
    "start": "start.png",
    "army": "army.png",
    "bonus": "bonus.png",
    "result": "result.png",
    "battle": "battle.png",
    "search": "search.png",
    "clock": "clock_bar.png",
}
CLOSE = {
    "cart": "x_cart",
    "boost": "x_boost",
    "dialog": "x_dialog",
    "troop": "x_troop",
    "units": "x_troop",
    "start": "x_start",
    "army": "x_army",
    "search": "search_cancel",
    "bonus": "bonus_okay",
    "result": "return_home",
    "menu": "x_menu",
}
# Where the X of a window leads when it is not the village.
BEHIND = {"troop": "menu", "units": "menu"}


def night(name: str) -> Frame:
    return data(f"night/{name}")


@cache
def home_village(boat: bool = True) -> Frame:
    frame = upgrade_rig.home(view="zr").copy()
    if boat:
        put(frame, night("home_shore.png"), SHORE_AT)
    return frame


@cache
def shown_bubbles(view: str) -> tuple[NightBubble, ...]:
    return tuple(night_bubbles(night(view)))


def inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def close_to(a: Point, b: Point | None, px: int = 25) -> bool:
    return b is not None and abs(a.x - b.x) <= px and abs(a.y - b.y) <= px


@dataclass
class NightGame:
    """``place``: "home", "night" or a window over the night village (``WINDOWS``)."""

    place: str = "home"
    # The picture of the night village: village, village_shifted, village_zoomed,
    # clock_moved, outpost.
    view: str = "village.jpg"
    boat: bool = True
    gold: int = 1000
    elixir: int = 1000
    gems: int = 2884
    builders: tuple[int, int] = (2, 2)
    lab: tuple[int, int] = (1, 1)
    # The bubbles over the first part of the map, and the one over the outpost.
    bubbles: set[str] = field(default_factory=lambda: {"gold", "elixir", "gem", "clock"})
    outpost_bubble: bool = True
    # So many swipes lead there.
    outpost_after: int = 1
    # What waits in the elixir cart.
    in_cart: int = 0
    # What goes wrong: "no_sail" (the boats do nothing), "no_close" (no X works),
    # "no_wheel", "no_collect" (bubbles stay), "pays" (a bubble costs elixir) ...
    fault: str = ""
    # The bonus window waits on arrival.
    bonus: bool = False
    # The panel: its lists as pages, the shown one, and the rows (page, top) whose red
    # price is drawn white.
    pages: dict[str, list[str]] = field(
        default_factory=lambda: {
            "builders": ["menu_1.png", "menu_2.png", "menu_3.png", "menu_4.png"],
            "lab": ["menu_lab.png"],
        }
    )
    white: set[tuple[str, int]] = field(default_factory=set)
    tab: str = "builders"
    page: int = 0
    # The window behind a row says this; None: the picture of the star laboratory's.
    offer: NightDialog | None = None
    # Where the row of the laboratory was tapped that opened the window of its troop.
    tapped: Point | None = None
    bought: list[str] = field(default_factory=list)
    clock: FakeClock = field(default_factory=FakeClock)
    actions: list[tuple] = field(default_factory=list)
    on_tap: Callable[["NightGame", Point], bool] | None = None
    size = SIZE

    @property
    def taps(self) -> list[Point]:
        return [action[1] for action in self.actions if action[0] == "tap"]

    @property
    def swipes(self) -> list[str]:
        names = {(start, end): name for name, (start, end, _) in SWIPES.items()}
        return [names[a[1], a[2]] for a in self.actions if a[0] == "swipe"]

    def resources(self) -> Resources:
        return Resources(gold=self.gold, elixir=self.elixir, gems=self.gems)

    # -- the device ----------------------------------------------------------------------
    def screenshot(self) -> Frame:
        if self.place == "home":
            return home_village(self.boat).copy()
        if self.place == "strange":
            return np.full((SIZE.height, SIZE.width, 3), 90, np.uint8)
        if self.place == "night":
            return self.map()
        if self.place == "menu":
            return self.panel()
        frame = night(WINDOWS[self.place]).copy()
        if self.place == "troop" and self.tapped is not None:
            self.draw_list(frame, self.tapped.y)
        return frame

    def draw_list(self, frame: Frame, y: int) -> None:
        """The list beside the window, at half its light, the row at ``y`` framed white."""
        frame[55:658, 1071:] = self.panel()[55:658, 1071:] // 2
        for top in (y - 30, y + 26):
            frame[top : top + 4, 1071:1196] = 128
        frame[y - 30 : y + 30, 1193:1196] = 128

    def map(self) -> Frame:
        frame = night(self.view).copy()
        for bubble in shown_bubbles(self.view):
            if not self.has(bubble.kind):
                x, y = bubble.at.x, bubble.at.y
                frame[y - 22 : y + 26, x - 24 : x + 24] = (90, 110, 70)
        return frame

    def panel(self) -> Frame:
        name = self.pages[self.tab][self.page]
        frame = night(name).copy()
        for page, top in self.white:
            if page == name:
                price = frame[top + 27 : top + 52, 1040:1168]
                red = (price[:, :, 2] > 100) & (price[:, :, 2] > price[:, :, 1] * 1.6)
                price[red] = price[red][:, 2:3]
        return frame

    def tap_panel(self, point: Point) -> None:
        if inside(point, KINDS["x_menu"].band):
            self.place = "night"
        elif inside(point, KINDS["tab_builders"].band):
            self.tab, self.page = "builders", 0
        elif inside(point, KINDS["tab_lab"].band):
            self.tab, self.page = "lab", 0
        else:
            rows = [r for r in PAGE(self.panel()) if close_to(point, r.tap, 28)]
            assert len(rows) == 1 and inside(point, KINDS["row"].band), point
            row = rows[0]
            assert not (row.new or row.busy or row.locked), f"tapped the row {row}"
            assert row.resource != "gem", "tapped a row that costs gems"
            window = "troop" if self.tab == "lab" and self.fault != "other_window" else "dialog"
            self.place = "strange" if self.fault == "strange_window" else window
            self.tapped = point

    def pay_troop(self) -> None:
        """The troop of ``troop_dialog.png``; the game shows "Upgrade Units" afterwards."""
        self.bought.append("boxer_giant")
        self.place = "units"
        if self.fault != "no_effect":
            self.elixir, self.lab = self.elixir - 1_200_000, (0, 1)
            self.pages["lab"] = ["menu_lab_busy.png"]

    def pay(self) -> None:
        said = self.offer or read_night_dialog(night("dialog.png"))[0]
        self.bought.append(said.name)
        self.place = "night"
        if self.fault == "no_effect":
            return
        self.view = "clock_moved.jpg"  # the game jumps to the building
        if said.resource == "gold":
            self.gold -= said.price
        else:
            self.elixir -= said.price
        if said.name != "wall":
            self.builders = (self.builders[0] - 1, self.builders[1])
        if said.name == "star_laboratory":
            self.pages["builders"][0] = "menu_busy.png"

    def has(self, kind: str) -> bool:
        return self.outpost_bubble if self.view == "outpost.jpg" else kind in self.bubbles

    def collect(self, kind: str) -> None:
        if self.fault == "no_collect":
            return
        if self.view == "outpost.jpg":
            self.outpost_bubble = False
        else:
            self.bubbles.discard(kind)
        if kind == "gold":
            self.gold += 1000
        elif kind == "elixir":
            self.elixir += -500 if self.fault == "pays" else 1000

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.actions.append(("swipe", start, end))
        name = self.swipes[-1]
        if self.place == "menu":
            step = {"list_down": 1, "list_up": -1}[name]
            self.page = min(max(self.page + step, 0), len(self.pages[self.tab]) - 1)
            return
        if name == "to_outpost" and self.fault == "strange_swipe":
            self.place = "strange"
        elif name == "to_outpost" and self.swipes.count(name) >= self.outpost_after:
            self.view = "outpost.jpg"
        elif name in ("to_village", "view_down") and self.fault != "no_view":
            self.view = "village.jpg"

    def wheel(self, _point: Point, notches: int) -> None:
        if self.fault == "no_wheel":
            raise InputError("no wheel")
        self.actions.append(("wheel", notches))

    def tap(self, point: Point) -> None:
        self.actions.append(("tap", point))
        for region in NEVER.get(self.place, ()):
            assert not inside(point, region), f"{self.place}: tapped {point}"
        if self.on_tap is not None and self.on_tap(self, point):
            return
        if self.place == "home":
            assert close_to(point, HOME_BOAT)
            if self.fault != "no_sail":
                self.place = "bonus" if self.bonus else "night"
        elif self.place == "night":
            self.tap_map(point)
        elif self.place == "menu":
            self.tap_panel(point)
        elif self.place == "dialog" and inside(point, KINDS["buy"].band):
            self.pay()
        elif self.place == "troop" and inside(point, KINDS["buy_troop"].band):
            self.pay_troop()
        elif self.place == "clock":
            assert inside(point, KINDS["free_boost"].band)
            self.place = "boost"
        elif self.place == "cart" and inside(point, KINDS["cart_collect"].band):
            self.elixir, self.in_cart = self.elixir + self.in_cart, 0
        elif self.place == "boost" and inside(point, KINDS["boost_go"].band):
            self.place = "night"
        else:
            closes = inside(point, KINDS[CLOSE[self.place]].band)
            assert closes or self.place not in BEHIND, f"{self.place}: tapped {point}"
            if closes and self.fault != "no_close":
                self.place = BEHIND.get(self.place, "night")

    def tap_map(self, point: Point) -> None:
        frame = night(self.view)
        if inside(point, KINDS["build"].band):
            self.place, self.page = "menu", 0
            return
        for bubble in shown_bubbles(self.view):
            if self.has(bubble.kind) and close_to(point, bubble.at, 8):
                if bubble.kind == "clock":
                    self.place = "clock"
                else:
                    self.collect(bubble.kind)
                return
        if close_to(point, find_boat(frame)):
            if self.fault not in ("no_sail", "no_return"):
                self.place = "home"
        elif night_view(frame).ok and close_to(point, cart_place(night_view(frame))):
            self.place = "cart"
        else:
            raise AssertionError(f"tapped the map at {point}")


PAGE = Memo(read_night_page)
PANEL = Memo(night_panel)
DIALOG = Memo(read_night_dialog)
FAST_BUBBLES = Memo(night_bubbles)
FAST_VIEW = Memo(night_view)


def patch_counters(monkeypatch, game: NightGame) -> None:
    """The counters show what the game holds (the readers have their own tests), and each
    picture is searched once."""
    monkeypatch.setattr(night_collect, "night_bubbles", FAST_BUBBLES)
    monkeypatch.setattr(bubbles_module, "night_view", FAST_VIEW)
    monkeypatch.setattr(night_travel, "night_view", FAST_VIEW)
    monkeypatch.setattr(night_collect, "night_resources", lambda frame: game.resources())
    monkeypatch.setattr(night_flow, "night_resources", lambda frame: game.resources())
    monkeypatch.setattr(
        night_upgrade, "night_resources", lambda frame, panel_open=False: game.resources()
    )
    monkeypatch.setattr(
        night_upgrade, "builders_free", lambda frame, panel_open=False: game.builders
    )
    monkeypatch.setattr(night_upgrade, "lab_free", lambda frame, panel_open=False: game.lab)
    monkeypatch.setattr(
        night_upgrade,
        "read_night_dialog",
        lambda frame: (game.offer, "") if game.offer and game.place == "dialog" else DIALOG(frame),
    )
    monkeypatch.setattr(night_upgrade, "night_panel", PANEL)
    monkeypatch.setattr(night_menu, "night_panel", PANEL)
    monkeypatch.setattr(night_menu, "read_night_page", PAGE)
    monkeypatch.setattr(night_collect, "builders_free", lambda frame: game.builders)
    monkeypatch.setattr(night_collect, "lab_free", lambda frame: game.lab)


def make_hand(game: NightGame, config: NightConfig | None = None, **parts: object) -> NightHand:
    return NightHand(
        device=parts.get("device", game),
        tapper=NightTapper(parts.get("device", game), game.clock.sleep),
        classifier=CLASSIFIER,
        config=config or NightConfig(enabled=True, dry_run=False),
        memory=parts.get("memory", NightLog(None)),
        save=parts.get("save", lambda frame, label: None),
        sleep=game.clock.sleep,
        clock=game.clock,
    )


def make_travel(hand: NightHand, *, problem: str = "", zoom: Callable[[], str] | None = None):
    return NightTravel(hand, lambda frame: problem, zoom or (lambda: ""))
