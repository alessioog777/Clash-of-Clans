"""An offline night battle for the tests: two stages, the troop bar and the speed button.

The pictures are cut from the battles of 23.12.2026 (``tests/data/night/fight``, names
blanked). ``BattleGame`` is the device: it draws every card by the state of its troop and
answers taps as the game does. A tap that must never happen fails the test at once.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

import cv2
import numpy as np
from fakes import FakeClock
from frames import SIZE, data
from night_game import inside, make_hand

from cocbot.geometry import Frame, Point, Region
from cocbot.night_cards import CARD_POINTS, HERO
from cocbot.night_config import NightConfig
from cocbot.night_hand import NightHand
from cocbot.night_layout import HERO_WINDOW_CARDS, RETURN_HOME, SPEED
from cocbot.night_tap import KINDS
from cocbot.vision import TEMPLATES_DIR

BAR_AT = Point(110, 606)
# The pictures of the bar: which one shows a card in which state.
BARS = {"hand": "hand", "field": "placed", "used": "used", "dead": "dead", "left": "left"}
SIX = {"hand": "left", "left": "left", "field": "six", "used": "six_used", "dead": "dead"}
# Drawn by hand around the red line of the three scouted villages (their left and lower
# sides exactly), independent of the reader.
RED = {
    "scout_a": [(235, 341), (530, 117), (665, 117), (805, 222), (965, 390), (745, 557),
                (487, 580), (266, 391)],
    "scout_b": [(262, 360), (610, 75), (675, 95), (965, 360), (965, 434), (790, 562),
                (644, 575), (500, 565), (344, 444)],
    "scout_c": [(262, 395), (280, 285), (572, 90), (704, 90), (869, 210), (950, 346),
                (931, 410), (675, 601), (541, 601), (379, 529), (297, 470)],
}  # fmt: skip
# The two battles of 27.12.2026 (970 and 977) with no room at the lower left.
LEFT = [(6, 395), (282, 189), (353, 125), (476, 113), (865, 399), (590, 612), (282, 613)]
RED_LEFT = {"scout_left_a": LEFT, "scout_left_b": LEFT}
# The cards of a squad of four in "cards_counted.png": how many are left -> its place, not
# chosen and chosen. Each picture begins 44 px left of the middle of the card.
COUNTED = {4: (0, 1), 3: (2, 2), 2: (3, 3), 1: (7, 4), 0: (6, 6)}
# While "Battle starts in" counts, a tap from here down on a card hits its green button.
SWAP_Y = 688
CHANGE_AT = 440
CHANGE_WINDOW = Region(171, 455, 1029, 160)
CHANGE_CARDS = Region(183, 487, 1010, 110)
# The hero's ability loads for so long (game time), and "4x" runs four times as fast.
LOAD_S = 13.0
FAST = 4
SPEED_RECT = Region(1127, 451, 57, 61)
SPEED_4X = cv2.imread(str(TEMPLATES_DIR / "battle" / "speed_4x.png"))
END_BATTLE = Region(0, 535, 160, 55)
BOOST_ARMY = Region(150, 533, 185, 57)
# Only in the first stage, until the battle begins.
BOOST_HEROES = Region(345, 538, 174, 46)


def fight(name: str) -> Frame:
    return data(f"night/fight/{name}")


def polygon(points) -> np.ndarray:
    return np.array(points, np.int32).reshape(-1, 1, 2)


def outside(shape: np.ndarray, point: Point) -> float:
    return -float(cv2.pointPolygonTest(shape, (float(point.x), float(point.y)), True))


def _slot_region(slot: int) -> Region:
    x = 118 if slot == HERO else CARD_POINTS[slot].x - 42
    return Region(x, 606, 84, 144)


def draw_card(frame: Frame, slot: int, state: str) -> None:
    """``state``: hand, left (in the hand, hurt), field, used, dead or "" (no card)."""
    region = _slot_region(slot)
    if not state:
        return
    if slot == HERO and state == "dead":
        # From battle 1 of the trip of 24.12.2026, 05:06.
        frame[region.y : region.y + region.h, region.x : region.x + region.w] = fight(
            "hero_dead.png"
        )
        return
    if slot == HERO and state == "left":
        state = "hand"
    name = SIX[state] if slot >= 6 else BARS[state]
    if name == "left" and slot == 3:  # the giant had fallen in that picture
        frame[region.y : region.y + region.h, region.x : region.x + region.w] = fight(
            "giant_left.png"  # from battle 1265 of 27.12.2026
        )
        return
    bar = fight(f"bar_{name}.png")
    source = 6 if slot >= 6 else slot
    x = _slot_region(source).x - BAR_AT.x
    frame[region.y : region.y + region.h, region.x : region.x + region.w] = bar[:, x : x + region.w]


def counted_card(place: int) -> Frame:
    return fight("cards_counted.png")[:, 84 * place : 84 * (place + 1)]


def draw_chosen(frame: Frame, slot: int) -> None:
    """The white frame, as wide as in the game."""
    x = 113 if slot == HERO else CARD_POINTS[slot].x - 42
    frame[636:738, x : x + 3] = 250


@dataclass
class BattleGame:
    maps: tuple[str, str] = ("scout_b.jpg", "second_a.jpg")
    # Seconds of a stage until it is won once all its troops are down; 0: never won.
    wins_after: tuple[float, float] = (40.0, 40.0)
    # Refuses a troop: (stage, slot, point) -> True. The red ground is always refused.
    refuses: Callable[[int, int, Point], bool] = lambda stage, slot, point: False
    # The speed button is there from so many seconds after the first troop on.
    speed_from: float = 5.0
    # The header is not readable in these seconds of a battle ("blinks").
    blink: tuple[float, float] | None = None
    # Seconds after the hero was placed (first stage) at which his life runs out: a ready
    # ability goes off by itself (``saves``), without one he falls.
    hero_low: tuple[float, ...] = ()
    saves: bool = True
    clock: FakeClock = field(default_factory=FakeClock)
    stage: int = 1
    place: str = "fight"
    look: str = "1x"
    # One per army camp; the reinforcement of the second stage is the card after them.
    squads: int = 5
    cards: dict[int, str] = field(default_factory=dict)
    selected: int | None = None
    # Squads of several troops: how many of each are still in the hand.
    counts: dict[int, int] = field(default_factory=dict)
    # The picture of the machine in the second stage: "hero_low", "hero_hurt" or none.
    hero_card: str = ""
    # The window "Change Troops": open for this card.
    changing: int | None = None
    began: float | None = None
    complete_at: float | None = None
    # (seconds, kind, what) of every tap.
    log: list[tuple[float, str, object]] = field(default_factory=list)
    size = SIZE

    def __post_init__(self) -> None:
        self.opened = self.clock()
        self.cards = self.cards or dict.fromkeys(range(self.squads + 1), "hand")
        self.hero_at = self.load_at = 0.0
        self.fast_at: float | None = None

    def game_s(self, since: float) -> float:
        """Seconds of the battle since then."""
        now = self.clock()
        fast = 0.0 if self.fast_at is None else now - max(since, self.fast_at)
        return now - since + (FAST - 1) * fast

    def _hero(self) -> None:
        if self.cards[HERO] == "used" and self.game_s(self.load_at) >= LOAD_S:
            self.cards[HERO] = "field"
        now = self.clock()
        if self.stage == 1 and self.hero_low and self.cards[HERO] in ("field", "used"):
            if now - self.hero_at < self.hero_low[0]:
                return
            self.hero_low = self.hero_low[1:]
            if self.cards[HERO] == "field" and self.saves:
                self.log.append((now, "itself", HERO))
                self.cards[HERO], self.load_at = "used", now
            else:
                self.cards[HERO] = "dead"

    # -- what is shown -----------------------------------------------------------------
    def _advance(self) -> None:
        now = self.clock()
        if self.place != "fight":
            return
        if self.began is None and now - self.opened >= 60:
            self.began = now
        if self.began is None:
            return
        self._hero()
        wins = self.wins_after[self.stage - 1]
        if wins and self.complete_at is not None and now - self.complete_at >= wins:
            if self.stage == 2:
                self.place = "result"
                return
            self.stage, self.opened, self.began, self.complete_at = 2, now, None, None
            self.look, self.fast_at = "1x", None
            self.cards = {
                slot: "left" if state in ("field", "used") else state
                for slot, state in self.cards.items()
            }
            self.cards[2] = "dead"
            self.cards[self.squads + 1] = "hand"
        elif now - self.began >= 120:
            self.place = "result"

    def screenshot(self) -> Frame:
        self.clock.sleep(0.1)
        self._advance()
        if self.place == "result":
            return data("night/result_six.png" if self.stage == 2 else "night/result.png").copy()
        if self.place != "fight":
            return data("night/village.jpg").copy()
        frame = fight(self.maps[self.stage - 1]).copy()
        if self.began is not None:
            since = self.clock() - self.began
            header = fight("ends_in.png")
            frame[5:62, 520:680] = header
            if self.blink and self.blink[0] <= since < self.blink[1] and int(since) % 2:
                frame[5:62, 520:680] = 60
            if since >= self.speed_from:
                button = fight("speed.png")
                if self.look != "1x":
                    button = button.copy()
                    button[6:67, 7:64] = SPEED_4X
                frame[445:519, 1120:1190] = button
        for slot, state in self.cards.items():
            if slot in self.counts and state in ("hand", "left"):
                x = CARD_POINTS[slot].x - 44
                card = counted_card(COUNTED[self.counts[slot]][slot == self.selected])
                frame[606:, x : x + 84] = card
                continue
            draw_card(frame, slot, state)
            if slot == HERO and state == "left" and self.hero_card:
                frame[606:750, 118:202] = fight(f"{self.hero_card}.png")
            if slot == self.selected and state in ("hand", "left"):
                draw_chosen(frame, slot)
        if self.changing is not None:
            frame = (frame * 0.4).astype(np.uint8)
            if self.changing == HERO:
                frame[440:750, :420] = fight("change_heroes.jpg")
            else:
                frame[CHANGE_AT:] = fight("change_troops.jpg")
        return frame

    def _change(self, point: Point) -> None:
        """A tap while "Change Troops" is open."""
        if self.changing == HERO and inside(point, HERO_WINDOW_CARDS):
            assert point.x > 208, "the machine was taken again"
            self.log.append((self.clock(), "copter", self.stage))
            self.hero_card = ""
        elif inside(point, CHANGE_CARDS):
            self.log.append((self.clock(), "changed", self.changing))
            self.counts[self.changing] = 4
        elif inside(point, CHANGE_WINDOW):
            return
        else:
            assert point.y < CHANGE_AT, f"tapped {point} beside the open window"
            self.log.append((self.clock(), "closed", self.changing))
        self.changing = None

    # -- what taps do ------------------------------------------------------------------
    def in_hand(self) -> list[int]:
        return [slot for slot, state in self.cards.items() if state in ("hand", "left")]

    def refused(self, slot: int, point: Point) -> bool:
        name = self.maps[self.stage - 1].partition(".")[0]
        line = {**RED, **RED_LEFT}.get(name)
        red = line is not None and outside(polygon(line), point) < 8
        return red or self.refuses(self.stage, slot, point)

    def tap(self, point: Point) -> None:
        self._advance()
        now = self.clock()
        for never in (END_BATTLE, BOOST_ARMY):
            assert not inside(point, never), f"tapped {point}"
        if self.place == "result":
            assert inside(point, KINDS["return_home"].band)
            self.log.append((now, "home", point))
            self.place = "village"
        elif self.place != "fight":
            raise AssertionError(f"tapped {point} in the village")
        elif self.changing is not None:
            self._change(point)
        elif point.y >= 640:
            slot = next(s for s, at in enumerate(CARD_POINTS) if abs(at.x - point.x) <= 25)
            state = self.cards.get(slot, "")
            self.log.append((now, "card" if state in ("hand", "left") else "ability", slot))
            if self.began is None and point.y >= SWAP_Y and state in ("hand", "left"):
                self.changing = slot
            self.selected = slot
            if state == "field":
                self.cards[slot] = "used"
                self.load_at = now if slot == HERO else self.load_at
        elif inside(point, SPEED):
            assert inside(point, SPEED_RECT), point
            assert not self.in_hand(), f"speed with {self.in_hand()} in the hand"
            self.log.append((now, "speed", self.stage))
            self.look = "4x" if self.look == "1x" else "1x"
            self.fast_at = now if self.look == "4x" else None
        else:
            slot = self.selected
            assert slot in self.in_hand(), f"the ground was tapped with card {slot}"
            waits = self.began is None and self.stage == 1
            on_button = waits and inside(point, BOOST_HEROES)
            assert not on_button, f"tapped {point} on Boost Heroes"
            if self.refused(slot, point):
                self.log.append((now, "refused", (slot, point)))
                return
            self.log.append((now, "ground", (slot, point)))
            if self.counts.get(slot):
                self.counts[slot] -= 1
            # Nobody left in the hand: the card of such a squad is grey from then on.
            if not self.counts.get(slot):
                self.cards[slot] = "dead" if slot in self.counts else "field"
            self.hero_at = now if slot == HERO else self.hero_at
            self.began = now if self.began is None else self.began
            if not self.in_hand():
                self.complete_at = now

    def swipe(self, *_args) -> None:
        raise AssertionError("a swipe in a battle")

    wheel = swipe

    def kinds(self, kind: str) -> list:
        return [what for _, name, what in self.log if name == kind]


def battle_hand(game: BattleGame, **config) -> NightHand:
    return make_hand(game, NightConfig(enabled=True, dry_run=False, **config))


__all__ = ["RETURN_HOME", "BattleGame", "battle_hand"]
