"""An offline game with free rewards for the tests of ``cocbot rewards``.

The village is ``upgrade_rig.home`` in the view "zr" with small crops of the loot cart and
the two buttons; the pass, the chest and the profile are plain screens with crops at their
real places (``tests/data/rewards``, no names). ``RewardsGame`` is the device: it answers
taps and swipes as the game does and fails the test on a tap that must never happen.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import cache

import numpy as np
import upgrade_rig
from fakes import FakeClock
from frames import SIZE, data, popup_frame, put, shipped_layout
from obstacles_game import CLASSIFIER, Memo, inside, lawn

from cocbot.config import Config
from cocbot.geometry import Frame, Point, Region
from cocbot.rewards_flow import RewardFlow
from cocbot.rewards_hand import Hand
from cocbot.rewards_layout import (
    CART_REFERENCE,
    CHEST_AREA,
    CONTINUE,
    GOLDEN_ROW,
    PASS_BUTTON,
    PASS_X,
    PRICE_PANEL,
    PROFILE_BUTTON,
    PROFILE_X,
)
from cocbot.rewards_result import RewardResult
from cocbot.rewards_state import RewardLog
from cocbot.rewards_tap import RewardTapper
from cocbot.rewards_vision import cart_place
from cocbot.upgrade_tap import UpgradeTapper
from cocbot.upgrade_view import view_fit

VIEW = "zr"
COLLECT = Region(607, 560, 95, 90)
CARD_Y = 375
BUTTONS_Y = (446, 526)
LAWN = Region(300, 120, 500, 380)


def r(name: str) -> Frame:
    return data(f"rewards/{name}.png")


@cache
def place() -> Point:
    probes = upgrade_rig.shipped_upgrade_layout().view_probes
    return cart_place(view_fit(upgrade_rig.home(view=VIEW), probes))


@cache
def _village(cart: str, bar: bool, pass_badge: bool, profile_badge: bool) -> Frame:
    frame = upgrade_rig.home(view=VIEW)
    lawn(frame, LAWN)
    if cart:
        at = place()
        put(frame, r(cart), Point(at.x + 95 - CART_REFERENCE.x, at.y + 190 - CART_REFERENCE.y))
    put(frame, r("pass_button_badge" if pass_badge else "pass_button"), Point(150, 668))
    put(frame, r("profile_badge" if profile_badge else "profile_no_badge"), Point(72, 20))
    if bar:
        put(frame, r("cart_bar"), Point(480, 512))
    return frame


def village(
    *, cart: str = "", bar: bool = False, pass_badge: bool = False, profile_badge: bool = False
) -> Frame:
    return _village(cart, bar, pass_badge, profile_badge).copy()


def plain(value: int) -> Frame:
    return np.full((SIZE.height, SIZE.width, 3), value, np.uint8)


def pass_screen(cards: dict[int, str], *, top: str = "pass_top", page: int = 0) -> Frame:
    frame = plain(60)
    frame[365:515, 286:1190] = 60 + 60 * page
    for x, name in cards.items():
        put(frame, r(f"card_{name}"), Point(x, CARD_Y))
    put(frame, r(top), Point(540, 10))
    return frame


def chest_screen(hammers: int) -> Frame:
    frame = plain(40)
    if hammers:
        put(frame, r("hammers_4" if hammers > 1 else "hammers_1"), Point(470, 572))
    else:
        put(frame, r("continue"), Point(500, 590))
    return frame


def profile_screen(tab: str, buttons: tuple[int, ...], *, page: int = 0) -> Frame:
    frame = plain(150)
    frame[192:688, 130:885] = 150 - 70 * page
    put(frame, r(tab), Point(120, 46))
    put(frame, r("profile_x"), Point(1030, 57))
    for y in buttons:
        put(frame, r("claim_button"), Point(884, y))
    return frame


@dataclass
class RewardsGame:
    cart: bool = False
    # Pages of the pass, the last one first shown: x of a card -> its crop.
    pages: list[dict[int, str]] = field(default_factory=list)
    # Pages of the achievements, the first one first: y of each button.
    lists: list[list[int]] = field(default_factory=list)
    hud: dict[str, int | None] = field(
        default_factory=lambda: {
            "gold": 1_000_000,
            "elixir": 9_000_000,
            "dark_elixir": 100_000,
            "gems": 2000,
        }
    )
    # What goes wrong: "no_pass", "claim_ignored", "collect_ignored", "x_ignored", "gems",
    # "deselect_ignored", "popup_on_cart", "popup_at_end" (a popup comes up), "leaves" (the
    # open screen is gone after ``leaves_after`` looks).
    fault: str = ""
    looks: int = 0
    leaves_after: int = 0
    zoom: int = 0
    screen: str = "village"
    selected: bool = False
    page: int = 0
    row: int = 0
    hammers: int = 0
    clock: FakeClock = field(default_factory=FakeClock)
    actions: list[tuple] = field(default_factory=list)
    on_tap: Callable[["RewardsGame", Point], None] | None = None
    size = SIZE

    def __post_init__(self) -> None:
        self.page = max(len(self.pages) - 1, 0)

    @property
    def cards(self) -> int:
        return sum(name in ("gold", "chest", "dark") for p in self.pages for name in p.values())

    @property
    def achievements(self) -> int:
        return sum(len(buttons) for buttons in self.lists)

    @property
    def taps(self) -> list[Point]:
        return [action[1] for action in self.actions if action[0] == "tap"]

    def screenshot(self) -> Frame:
        if self.fault == "leaves" and self.screen in ("pass", "profile"):
            self.looks += 1
            if self.looks > self.leaves_after:
                self.screen = "strange"
        if self.screen == "popup":
            return popup_frame()
        if self.screen == "pass":
            return pass_screen(self.pages[self.page], page=self.page)
        if self.screen == "chest":
            return chest_screen(self.hammers)
        if self.screen == "profile":
            tab = {0: "profile_tab", 1: "profile_tab_1"}.get(self.achievements, "profile_tab_2")
            return profile_screen(tab, tuple(self.lists[self.row]), page=self.row)
        if self.screen == "strange":
            return plain(90)
        if self.zoom:
            return upgrade_rig.zoomed(self.zoom)
        return village(
            cart=("cart_selected" if self.selected else "cart") if self.cart else "",
            bar=self.selected,
            pass_badge=self.cards > 0,
            profile_badge=self.achievements > 0,
        )

    def wheel(self, _point: Point, notches: int) -> None:
        self.actions.append(("wheel", notches))
        self.zoom = min(max(self.zoom + notches, 0), 10)

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.actions.append(("swipe", start, end, duration_ms))
        if self.screen == "pass":
            assert end.x > start.x
            self.page = max(self.page - 1, 0)
        else:
            assert self.screen == "profile" and end.y < start.y
            self.row = min(self.row + 1, len(self.lists) - 1)

    def tap(self, point: Point) -> None:
        self.actions.append(("tap", point))
        if self.on_tap is not None:
            self.on_tap(self, point)
        getattr(self, f"_tap_{self.screen}")(point)

    def _tap_strange(self, _point: Point) -> None:
        raise AssertionError("a tap on an unknown screen")

    def _tap_village(self, point: Point) -> None:
        at = place()
        if self.selected:
            if inside(point, COLLECT):
                if self.fault != "collect_ignored":
                    self.hud["gold"] += 5_000_000
                return
            self.selected = self.fault == "deselect_ignored"
            if self.fault == "popup_on_cart":
                self.screen = "popup"
        elif self.cart and abs(point.x - at.x) < 18 and abs(point.y - at.y) < 12:
            self.selected = True
        elif inside(point, PASS_BUTTON):
            assert self.cards, "the pass was opened without a badge"
            self.screen = "strange" if self.fault == "no_pass" else "pass"
        elif inside(point, PROFILE_BUTTON):
            assert self.achievements, "the profile was opened without a badge"
            self.screen, self.row = "profile", 0
        else:
            raise AssertionError(f"tap on the village at {point}")

    def _tap_pass(self, point: Point) -> None:
        if inside(point, PASS_X):
            after = {"x_ignored": "pass", "popup_at_end": "popup"}
            self.screen = after.get(self.fault, "village")
            if self.fault == "gems":
                self.hud["gems"] -= 10
            return
        assert not inside(point, PRICE_PANEL) and not inside(point, GOLDEN_ROW), point
        cards = self.pages[self.page]
        hit = [x for x in cards if x <= point.x < x + 155 and cards[x] != "done"]
        assert hit, f"no card to claim at {point}"
        if self.fault == "claim_ignored":
            return
        if cards[hit[0]] == "chest":
            self.screen, self.hammers = "chest", 4
        cards[hit[0]] = "done"

    def _tap_chest(self, point: Point) -> None:
        if self.hammers:
            assert inside(point, CHEST_AREA)
            self.hammers -= 1
        else:
            assert inside(point, CONTINUE)
            self.screen = "pass"

    def _tap_profile(self, point: Point) -> None:
        if inside(point, PROFILE_X):
            self.screen = "village"
            return
        buttons = self.lists[self.row]
        hit = [y for y in buttons if 884 <= point.x < 1064 and y <= point.y < y + 58]
        assert hit, f"no Claim Reward at {point}"
        if self.fault != "claim_ignored":
            buttons.remove(hit[0])

    def flow(
        self,
        config: Config,
        *,
        memory: RewardLog | None = None,
        device: object = None,
        saved: list | None = None,
        **rewards: object,
    ) -> RewardFlow:
        """A flow with ``rewards`` on top of the shipped section (and not dry)."""
        used = self if device is None else device
        farm = replace(config.farm, gold_capacity=10_000_000, elixir_capacity=10_000_000)
        section = replace(config.rewards, **{"dry_run": False, **rewards})
        config = replace(config, rewards=section, farm=farm)
        layout, collect = upgrade_rig.shipped_upgrade_layout(), shipped_layout().collect
        hand = Hand(
            device=used,
            eyes=UpgradeTapper(used, CLASSIFIER, layout, collect, self.clock, cost_cap=0),
            tapper=RewardTapper(used, self.clock.sleep),
            config=config,
            memory=memory if memory is not None else RewardLog(None),
            result=RewardResult(),
            read_hud=lambda _frame: dict(self.hud),
            save=lambda _frame, label: saved.append(label) if saved is not None else None,
            sleep=self.clock.sleep,
            clock=self.clock,
        )
        return RewardFlow(hand, config, collect)


def speed_up(monkeypatch) -> None:
    """The slow looks at the village, each computed once per picture."""
    from cocbot import rewards_hand, upgrade_tap

    probes = upgrade_rig.shipped_upgrade_layout().view_probes
    fit = Memo(lambda frame: view_fit(frame, probes))
    monkeypatch.setattr(rewards_hand, "bar_shown", Memo(rewards_hand.bar_shown))
    monkeypatch.setattr(upgrade_tap, "view_fit", lambda frame, _probes: fit(frame))
    monkeypatch.setattr(upgrade_tap, "selection", Memo(upgrade_tap.selection))
