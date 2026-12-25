"""A minimized game window goes on beside the desktop and comes back on a click."""

import pytest

from cocbot.errors import WindowError
from cocbot.geometry import Region
from cocbot.window_place import GAP, Parking

GAME = 42
HOME = Region(349, 161, 1216, 789)
DESKTOP = Region(0, 0, 1920, 1200)
SECOND_LEFT = Region(-1920, 0, 3840, 1200)


class FakePlace:
    def __init__(self, at=HOME, desktop=DESKTOP):
        self.at, self.normal, self.screens = at, at, desktop
        self.active = 7
        self.minimized = True
        self.broken = False

    def is_active(self, hwnd):
        return self.active == hwnd

    def rect(self, hwnd):
        if self.broken:
            raise WindowError("GetWindowRect failed")
        return self.at

    def desktop(self):
        return self.screens

    def work_area(self):
        return Region(0, 0, 1920, 1152)

    def normal_rect(self, hwnd):
        return self.normal

    def restore_at(self, hwnd, corner):
        if self.broken:
            raise WindowError("SetWindowPlacement failed")
        x = max(corner.x, self.screens.x)  # as Windows does it
        self.at = self.normal = Region(x, corner.y, self.normal.w, self.normal.h)
        self.minimized = False

    def move(self, hwnd, corner, *, behind=False):
        self.behind = behind
        self.at = self.normal = Region(corner.x, corner.y, self.at.w, self.at.h)

    def minimize_at(self, hwnd, corner):
        self.normal = Region(corner.x, corner.y, self.normal.w, self.normal.h)
        self.minimized = True


@pytest.mark.parametrize("desktop", [DESKTOP, SECOND_LEFT])
def test_a_minimized_window_comes_back_beside_every_screen(desktop):
    api = FakePlace(desktop=desktop)
    assert Parking(api).park(GAME)
    assert not api.minimized and api.behind
    assert api.at.x + api.at.w == desktop.x - GAP and api.at.y == HOME.y
    assert (api.at.w, api.at.h) == (HOME.w, HOME.h)


def test_it_stays_there_until_the_user_opens_it():
    api = FakePlace()
    parking = Parking(api)
    parking.park(GAME)
    away = api.at
    parking.look(GAME)
    assert api.at == away
    api.active = GAME
    parking.look(GAME)
    assert api.at == HOME


def test_a_window_in_sight_is_never_moved():
    api = FakePlace(at=Region(-300, 900, HOME.w, HOME.h))
    api.active = GAME
    before = api.at
    parking = Parking(api)
    parking.look(GAME)
    parking.leave(GAME)
    assert api.at == before


def test_a_window_left_outside_by_a_killed_bot_comes_to_the_middle():
    api = FakePlace(at=Region(-5000, 100, HOME.w, HOME.h))
    parking = Parking(api)
    parking.look(GAME)
    assert api.at.x == -5000
    api.active = GAME
    parking.look(GAME)
    assert api.at == Region((1920 - HOME.w) // 2, (1152 - HOME.h) // 2, HOME.w, HOME.h)


def test_the_place_out_there_is_never_taken_for_the_home():
    """A window minimized while it is parked: its normal place is outside."""
    api = FakePlace()
    parking = Parking(api)
    parking.park(GAME)
    parking.park(GAME)
    api.active = GAME
    parking.look(GAME)
    assert api.at == HOME


def test_when_the_bot_ends_the_window_is_minimized_and_opens_at_home():
    api = FakePlace()
    parking = Parking(api)
    parking.park(GAME)
    parking.leave(GAME)
    assert api.minimized and api.normal == HOME


def test_a_window_that_was_opened_again_is_not_minimized_at_the_end():
    api = FakePlace()
    parking = Parking(api)
    parking.park(GAME)
    api.active = GAME
    parking.look(GAME)
    parking.leave(GAME)
    assert not api.minimized


def test_a_window_that_is_opened_as_the_bot_ends_stays_open():
    api = FakePlace()
    parking = Parking(api)
    parking.park(GAME)
    api.active = GAME
    parking.leave(GAME)
    assert not api.minimized and api.at == HOME


def test_a_parked_window_that_was_woken_goes_back_out():
    api = FakePlace()
    parking = Parking(api)
    parking.park(GAME)
    away = api.at
    api.at = Region(0, away.y, away.w, away.h)  # Windows opens it on the desktop
    parking.again(GAME)
    assert api.at == away and api.behind
    api.active = GAME
    parking.look(GAME)
    assert api.at == HOME  # the place of the user is still known
    parking.again(GAME)
    assert api.at == HOME


def test_a_minimized_window_does_not_open_beside_the_desktop():
    api = FakePlace()
    parking = Parking(api)
    parking.park(GAME)
    api.minimized = True
    parking.repair_minimized(GAME)
    assert api.minimized and api.normal == HOME


def test_errors_of_windows_stop_nothing():
    api = FakePlace()
    api.broken = True
    parking = Parking(api)
    assert not parking.park(GAME)
    parking.look(GAME)
    parking.leave(GAME)
