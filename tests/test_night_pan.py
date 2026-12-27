"""The way home from every view a purchase leaves behind: the map is dragged until the boat
can be tapped. The map is drawn from the templates, at any place, under the real HUD."""

from dataclasses import dataclass, field

import numpy as np
import pytest
from fakes import FakeClock, FakeDevice
from frames import SIZE, data
from night_game import home_village, inside, make_hand, make_travel

from cocbot.geometry import Point, Region
from cocbot.night_flow import NightFlow
from cocbot.night_layout import CART_AT, COUNTER_BARS, GATE_AT, HULL_AT, PIER_AT, STARS
from cocbot.night_run import NightReturn
from cocbot.night_tap import HUD_FORBIDDEN, KINDS, PAN_BUDGET, PAN_MAX, NightError, NightTapper
from cocbot.night_travel import MAX_PANS
from cocbot.night_view import find_boat, find_cart
from cocbot.night_vision import template
from cocbot.state import GameState, Screen

THINGS = {"gate": GATE_AT, "pier": PIER_AT, "hull": HULL_AT, "cart": CART_AT}
HUD = (*COUNTER_BARS, Region(15, 590, 118, 150), Region(1066, 568, 124, 172), STARS)
FREE = 10**4
# Where the view stands after a purchase and the wheel turn (23.12.2026, worked out from the
# pictures), and what stood in the way.
AFTER_BUYING = {
    "builder_hall": (-178, 45),  # the boat is seen, left of its band
    "clock_tower": (-235, -65),
    "gem_mine": (-365, 17),
    "gold_storage": (-295, -25),
    "battle_machine": (-282, 114),
    "elixir_collector": (51, -4),  # the boat lies under the counters
    "at the bottom": (-77, -116),  # and above the screen
}


@dataclass
class Camera:
    """The night village with its map ``at`` (dx, dy) from the reference view."""

    at: tuple[int, int]
    # The game does not drag the map further than this (to the right, down).
    limit: tuple[int, int] = (FREE, FREE)
    zoomed: bool = True
    home: bool = False
    pans: list[tuple[int, int]] = field(default_factory=list)
    taps: list[Point] = field(default_factory=list)
    clock: FakeClock = field(default_factory=FakeClock)
    size = SIZE

    def screenshot(self):
        if self.home:
            return home_village().copy()
        frame = np.full((SIZE.height, SIZE.width, 3), (80, 95, 60), np.uint8)
        for name, at in THINGS.items() if not self.zoomed else ():
            image = template(name).image
            x, y = at.x + self.at[0], at.y + self.at[1]
            x0, y0 = max(x, 0), max(y, 0)
            seen = (
                image[y0 - y : SIZE.height - y, x0 - x : SIZE.width - x]
                if y0 - y < len(image)
                else image[:0]
            )
            if seen.size:
                frame[y0 : y0 + seen.shape[0], x0 : x0 + seen.shape[1]] = seen
        for bar in HUD:
            area = np.s_[bar.y : bar.y + bar.h, bar.x : bar.x + bar.w]
            frame[area] = data("night/village.jpg")[area]
        return frame

    def wheel(self, _point, _notches):
        self.zoomed = False

    def swipe(self, start, end, _duration_ms=300):
        way = (end.x - start.x, end.y - start.y)
        self.pans.append(way)
        self.at = tuple(
            min(a + b, most) for a, b, most in zip(self.at, way, self.limit, strict=True)
        )

    def tap(self, point):
        self.taps.append(point)
        assert inside(point, KINDS["boat_back"].band) and point == find_boat(self.screenshot())
        self.home = True


@pytest.mark.parametrize("bought", AFTER_BUYING)
def test_home_from_the_view_after_a_purchase(bought):
    camera = Camera(AFTER_BUYING[bought])
    assert make_travel(make_hand(camera)).back()
    assert camera.home and len(camera.pans) == 1


def test_a_map_that_stops_at_the_reference_view_is_enough():
    camera = Camera((-178, -100), limit=(0, 0))
    assert make_travel(make_hand(camera)).back()
    assert camera.home and camera.at == (0, 0)


def test_a_map_that_does_not_follow_gets_no_tap_and_a_few_drags():
    camera = Camera((-300, 0), limit=(-300, 0))
    assert not make_travel(make_hand(camera)).back()
    assert camera.taps == [] and 0 < len(camera.pans) <= 2 * MAX_PANS


def test_the_cart_is_brought_into_its_band():
    camera = Camera((-178, 45), zoomed=False)
    assert find_cart(camera.screenshot()) is None  # seen, but left of its band
    assert make_travel(make_hand(camera)).restore_view(find_cart)
    assert find_cart(camera.screenshot()) is not None


def test_a_stray_game_comes_home_from_such_a_view():
    camera = Camera(AFTER_BUYING["builder_hall"])

    def flow(_device):
        hand = make_hand(camera)
        return NightFlow(hand, make_travel(hand))

    home = NightReturn(flow)
    device = FakeDevice([data("night/village.jpg")], SIZE)

    class Tick:
        classification = type("Seen", (), {"screen": Screen.NIGHT_VILLAGE})
        state = GameState()
        now = 0.0

    Tick.device = device
    home.handle(Tick)
    assert camera.home and home.failed == 0


@pytest.mark.parametrize("way", [(5000, 5000), (-5000, 5000), (41, 0), (-7, -99)])
def test_a_drag_never_touches_the_hud(way):
    ends = []
    camera = Camera((0, 0))
    camera.swipe = lambda start, end, _ms: ends.extend((start, end))
    NightTapper(camera, camera.clock.sleep).pan(*way)
    start, end = ends
    want = tuple(max(-most, min(part, most)) for part, most in zip(way, PAN_MAX, strict=True))
    assert (end.x - start.x, end.y - start.y) == want
    assert not any(inside(point, area) for point in ends for area in HUD_FORBIDDEN.values())


def test_a_drag_too_short_to_be_one_is_refused_and_the_budget_ends():
    camera = Camera((0, 0))
    tapper = NightTapper(camera, camera.clock.sleep)
    with pytest.raises(NightError, match="no drag"):
        tapper.pan(20, -20)
    for _ in range(PAN_BUDGET):
        tapper.pan(100, 0)
    with pytest.raises(NightError, match="budget"):
        tapper.pan(100, 0)
