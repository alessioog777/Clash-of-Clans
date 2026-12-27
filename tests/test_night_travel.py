import night_game
import pytest
from frames import popup_frame, put, village_frame
from night_game import HOME_BOAT, NightGame, close_to, home_village, make_hand, make_travel, night

from cocbot.errors import SessionLocked
from cocbot.geometry import Point
from cocbot.handlers import DryRunDevice
from cocbot.night_result import NightEnd, NightStatus
from cocbot.night_tap import DryStop
from cocbot.night_travel import NightTravel, home_boat


@pytest.fixture
def game():
    return NightGame()


def kinds(hand):
    return hand.tapper.sent


def test_the_boat_at_home_is_found_in_two_views_by_hull_and_badge():
    assert close_to(home_boat(home_village()), HOME_BOAT, 6)
    frame = village_frame()
    put(frame, night("home_shore_2.png"), Point(255, 440))
    seen = home_boat(frame)
    assert seen is not None and close_to(seen, Point(340, 492), 8)
    bare = home_village().copy()
    bare[570:612, 262:304] = 90  # the badge is gone
    assert home_boat(bare) is None
    assert home_boat(home_village(boat=False)) is None
    assert home_boat(night("village.jpg")) is None


@pytest.mark.parametrize("x", [150, 110])
def test_the_boat_is_found_when_the_map_was_pushed_to_the_left(x):
    # 27.12.2026: part of its hull lay outside the area that was searched.
    frame = village_frame()
    put(frame, night("home_shore_left.png"), Point(x, 480))
    assert close_to(home_boat(frame), Point(x + 67, 503), 4)


def test_go_and_back(game):
    hand = make_hand(game)
    travel = make_travel(hand)
    travel.go()
    assert game.place == "night"
    assert travel.back()
    assert game.place == "home" and kinds(hand) == ["boat_home", "boat_back"]


def test_go_does_nothing_when_the_trip_starts_in_the_night_village():
    game = NightGame(place="night")
    make_travel(make_hand(game)).go()
    assert game.actions == []


def test_no_boat_is_tapped_when_none_is_seen():
    game = NightGame(boat=False)
    game.swipe = lambda *args: None  # the map is dragged up a little
    zooms = []
    travel = make_travel(make_hand(game), zoom=lambda: zooms.append(1) or "")
    with pytest.raises(NightEnd) as end:
        travel.go()
    assert end.value.status is NightStatus.BOAT_NOT_FOUND
    assert (zooms, game.taps) == ([1], [])


def test_a_boat_behind_the_bar_is_freed_by_dragging_the_map():
    """The village of a town hall 19 stood so after zooming out (26.12.2026)."""

    class LowBoat(NightGame):
        def screenshot(self):
            self.boat = self.place != "home" or bool(self.drags)
            return super().screenshot()

        drags = 0

        def swipe(self, start, end, duration_ms=300):
            assert self.place == "home" and start.x == end.x and start.y - end.y == 60
            self.drags += 1

    game = LowBoat()
    hand = make_hand(game)
    make_travel(hand).go()
    assert game.place == "night" and game.drags == 1 and kinds(hand) == ["pan", "boat_home"]


def test_nothing_is_dragged_over_a_window_that_came_up_meanwhile():
    game, why = NightGame(boat=False), []
    travel = NightTravel(
        make_hand(game), lambda frame: why[0] if why else "", lambda: why.append("a popup") or ""
    )
    with pytest.raises(NightEnd) as end:
        travel.go()
    assert end.value.status is NightStatus.BOAT_NOT_FOUND and game.actions == []


def test_a_village_that_is_not_plain_is_left_alone(game):
    travel = make_travel(make_hand(game), problem="a building is selected")
    with pytest.raises(NightEnd) as end:
        travel.go()
    assert end.value.status is NightStatus.UNREADABLE and game.taps == []


def test_a_boat_that_does_not_sail_is_tapped_twice_at_most():
    game = NightGame(fault="no_sail")
    with pytest.raises(NightEnd) as end:
        make_travel(make_hand(game)).go()
    assert end.value.status is NightStatus.UNREADABLE
    assert len(game.taps) == 2


def test_a_dry_run_stops_at_the_boat(game):
    dry = DryRunDevice(game)
    hand = make_hand(game, device=dry)
    with pytest.raises(DryStop):
        make_travel(hand).go()
    assert game.actions == [] and kinds(hand) == ["boat_home"]


@pytest.mark.parametrize("window", sorted(night_game.CLOSE.keys() - {"menu"}))
def test_back_closes_what_is_open(window):
    game = NightGame(place=window)
    hand = make_hand(game)
    assert make_travel(hand).back()
    panel = ["x_menu"] if window in night_game.BEHIND else []
    assert kinds(hand) == [night_game.CLOSE[window], *panel, "boat_back"]


@pytest.mark.parametrize(
    ("view", "moves"),
    [
        ("village_zoomed.jpg", []),
        ("outpost.jpg", ["to_village"]),
        ("clock_moved.jpg", ["view_down"]),
    ],
)
def test_back_restores_the_view_first(view, moves):
    game = NightGame(place="night", view=view)
    assert make_travel(make_hand(game)).back()
    assert game.swipes == moves


def test_without_a_wheel_the_swipes_still_restore_the_view():
    game = NightGame(place="night", view="outpost.jpg", fault="no_wheel")
    assert make_travel(make_hand(game)).restore_view()
    assert game.swipes == ["to_village"]


def test_a_view_that_stays_lost_ends_as_not_home():
    game = NightGame(place="night", view="clock_moved.jpg", fault="no_view")
    saved = []
    travel = make_travel(make_hand(game, save=lambda frame, label: saved.append(label)))
    assert not travel.back()
    assert game.taps == [] and "night_stuck" in saved
    assert len(game.swipes) <= 6


@pytest.mark.parametrize("fault", ["no_close", "no_return"])
def test_back_gives_up_after_two_tries(fault):
    game = NightGame(place="cart" if fault == "no_close" else "night", fault=fault)
    assert not make_travel(make_hand(game)).back()
    assert len(game.taps) == 2


def test_an_unknown_screen_gets_no_tap():
    game = NightGame(place="strange")
    assert not make_travel(make_hand(game)).back()
    assert game.actions == []


def test_a_running_battle_is_waited_for_and_never_ended():
    game = NightGame(place="battle")
    sleep = game.clock.sleep

    def passing(seconds):
        sleep(seconds)
        if game.clock.now > 100 and game.place == "battle":
            game.place = "result"

    game.clock.sleep = passing
    hand = make_hand(game)
    assert make_travel(hand).back()
    assert kinds(hand) == ["return_home", "boat_back"]


def test_a_locked_session_goes_through(game):
    def locked(_game, _point):
        raise SessionLocked("locked")

    game.on_tap = locked
    with pytest.raises(SessionLocked):
        make_travel(make_hand(game)).go()


def test_a_popup_of_the_game_is_left_to_the_supervisor(game):
    game.place = "night"
    game.map = popup_frame
    assert not make_travel(make_hand(game)).back()
    assert game.actions == []


def test_no_boat_is_tapped_on_a_frame_that_is_not_the_plain_village(game):
    looks = []

    def problem(_frame):
        looks.append(1)
        return "a window" if len(looks) > 3 else ""  # it comes up after the first look

    travel = NightTravel(make_hand(game), problem, lambda: "")
    with pytest.raises(NightEnd):
        travel.go()
    assert game.taps == [] and len(looks) > 3


def test_the_x_of_a_panel_that_just_closed_is_not_tapped():
    game = NightGame(place="menu")
    shot = game.screenshot

    def closing():
        frame = shot()
        game.place = "night" if game.place == "menu" else game.place
        return frame

    game.screenshot = closing
    hand = make_hand(game)
    assert make_travel(hand).back()
    assert kinds(hand) == ["boat_back"]
