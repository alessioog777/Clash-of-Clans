"""A PC on which the reference size is no step of Google Play Games."""

from itertools import product

import numpy as np
import pytest
from fakes import FakeWindow, FakeWindowApi

from cocbot import scaled
from cocbot.errors import WindowResizing, WrongResolutionError
from cocbot.events import is_fatal
from cocbot.geometry import Point, Size
from cocbot.window import GameWindow, WindowDevice
from cocbot.window_fit import Fit, clients_to_try, same_shape, shape_name, usable

SIZE = Size(1200, 750)
HWND = FakeWindow().hwnd


def steps(maximized: Size):
    """The largest 5 % step of ``maximized`` that fits into the client area asked for."""

    def surface(client: Size) -> Size:
        for part in range(100, 0, -5):
            size = Size(maximized.width * part // 100, maximized.height * part // 100)
            if size.width <= client.width and size.height <= client.height:
                return size
        raise AssertionError(client)

    return surface


def rig(config, clock, maximized: Size) -> tuple[FakeWindowApi, WindowDevice]:
    surface = steps(maximized)
    api = FakeWindowApi([FakeWindow(client=Size(1000, 625), surface=surface(Size(1000, 625)))])
    api.surface_for = surface
    window = GameWindow(api, config.window, sleep=clock.sleep)
    device = WindowDevice(window, screenshot_retries=0, retry_backoff_s=0, sleep=clock.sleep)
    return api, device


@pytest.mark.parametrize("width", [1400, 1500, 1541, 1600, 1715, 1912, 2400, 3000, 3800])
def test_a_well_read_step_is_taken_on_every_16_10_screen(window_config, clock, width):
    api, device = rig(window_config, clock, Size(width, round(width / 1.6)))
    frame = device.screenshot()
    assert frame.shape == (750, 1200, 3)
    surface = api.surface_size(HWND)
    assert 1200 <= surface.width < 1200 * 1.32
    resized = api.count("resize_client")
    device.screenshot()
    device.tap(Point(600, 375))
    assert api.count("resize_client") == resized  # found once


def test_the_readers_are_told_that_the_picture_was_scaled(window_config, clock):
    rig(window_config, clock, Size(1680, 1050))[1].screenshot()
    assert scaled.active()
    rig(window_config, clock, Size(2400, 1500))[1].screenshot()
    assert not scaled.active()


@pytest.mark.parametrize(
    "maximized, chosen",
    [(1523, 1446), (1920, 1440), (2560, 1408), (1366, 1366), (3840, 1344)],
)
def test_the_step_whose_texts_are_read_best_is_chosen(window_config, clock, maximized, chosen):
    api, device = rig(window_config, clock, Size(maximized, maximized * 10 // 16))
    device.screenshot()
    assert api.surface_size(HWND).width == chosen


def test_a_small_screen_gets_the_largest_step_there_is(window_config, clock):
    api, device = rig(window_config, clock, Size(1150, 719))
    assert device.screenshot().shape == (750, 1200, 3)
    assert api.surface_size(HWND).width >= 1000


def test_a_second_command_keeps_the_size_of_the_first(window_config, clock):
    api, device = rig(window_config, clock, Size(1541, 963))
    device.screenshot()
    client, resized = api.client_size(HWND), api.count("resize_client")
    again = GameWindow(api, window_config.window, sleep=clock.sleep)
    again.prepare()
    assert api.client_size(HWND) == client
    assert api.count("resize_client") == resized


def test_taps_swipes_and_the_wheel_land_on_the_larger_picture(window_config, clock):
    api, device = rig(window_config, clock, Size(1541, 963))
    device.screenshot()
    surface = api.surface_size(HWND)
    api.calls.clear()
    device.tap(Point(1199, 749))
    down = next(call for call in api.calls if call[0] == "mouse_down")
    assert down[2] == Point(surface.width - 1, surface.height - 1)
    api.calls.clear()
    device.swipe(Point(0, 0), Point(600, 375), 100)
    ends = [call[2] for call in api.calls if call[0] in ("mouse_down", "mouse_up")]
    assert ends[0] == Point(0, 0)
    assert abs(ends[1].x - surface.width / 2) <= 1 and abs(ends[1].y - surface.height / 2) <= 1
    api.calls.clear()
    device.wheel(Point(600, 375), -1)
    assert {call[2] for call in api.calls if call[0].startswith("mouse_")} == {ends[1]}


def test_only_the_game_is_scaled_not_the_black_rest():
    fit = Fit(SIZE, Size(1248, 780), Size(1233, 770))
    picture = np.zeros((780, 1248, 3), np.uint8)
    picture[:770, :1233] = 200
    assert int(fit.frame(picture).min()) == 200


def test_the_point_of_a_spot_is_where_the_frame_shows_it():
    fit = Fit(SIZE, Size(1296, 810), Size(1286, 804))
    for x, y in product((3, 400, 1190), (5, 370, 744)):
        spot = fit.point(Point(x, y))
        picture = np.zeros((810, 1296, 3), np.uint8)
        picture[max(spot.y - 1, 0) : spot.y + 2, max(spot.x - 1, 0) : spot.x + 2] = 255
        rows, columns = np.nonzero(fit.frame(picture)[:, :, 0] > 60)
        assert abs(rows.mean() - y) <= 1 and abs(columns.mean() - x) <= 1


@pytest.mark.parametrize("surface", [Size(1200, 749), Size(1198, 750), Size(1199, 750)], ids=str)
def test_a_16_10_picture_is_measured_by_its_width(window_config, clock, surface):
    """One row or column less is not too small, and its width alone decides, as ever."""
    client = Size(1200, 750)
    assert usable(client, surface, SIZE) is (surface.width >= 1200)
    api = FakeWindowApi([FakeWindow(client=client, surface=surface)])
    api.surface_for = lambda wanted: surface if wanted == client else wanted
    window = GameWindow(api, window_config.window, sleep=clock.sleep)
    window._fitted = HWND
    window.prepare()
    if surface.width >= 1200:
        assert window.fit == Fit(SIZE, client, surface) and api.count("resize_client") == 0
    else:
        assert window.fit.surface.width >= 1200


def test_a_step_that_is_a_column_short_is_not_the_reference_step(window_config, clock):
    api = FakeWindowApi([FakeWindow(client=Size(900, 600), surface=Size(900, 562))])
    api.surface_for = lambda wanted: Size(1199, 750)
    window = GameWindow(api, window_config.window, sleep=clock.sleep)
    window.prepare()
    assert window.fit.client.width < 1200  # only then is a smaller picture taken


def test_the_reference_size_changes_nothing():
    fit = Fit(SIZE, SIZE, SIZE)
    picture = np.zeros((750, 1200, 3), np.uint8)
    assert fit.frame(picture) is picture
    assert fit.point(Point(17, 23)) == Point(17, 23)


def test_a_screen_of_another_shape_is_refused_and_named(window_config, clock):
    _, device = rig(window_config, clock, Size(1500, 1000))
    with pytest.raises(WrongResolutionError, match="3:2 screen, the bot needs 16:10"):
        device.screenshot()


def test_shapes():
    assert shape_name(Size(1147, 645)) == "16:9"
    assert shape_name(Size(943, 589)) == "16:10"
    assert shape_name(Size(1000, 100)) == "1000x100"
    assert not same_shape(Size(0, 0), SIZE)
    assert next(iter(clients_to_try(SIZE))).width > 1200


def test_a_window_the_user_makes_larger_while_the_bot_runs_is_kept(window_config, clock):
    api = FakeWindowApi([FakeWindow()])
    window = GameWindow(api, window_config.window, sleep=clock.sleep)
    window.prepare()
    api.windows[0].client, api.windows[0].surface = Size(1700, 1100), Size(1629, 1018)
    window.prepare()
    assert api.count("resize_client") == 0
    assert (window.fit.client, window.fit.surface) == (Size(1700, 1100), Size(1629, 1018))


def test_a_window_that_is_large_at_the_start_gets_the_exact_size(window_config, clock):
    api, device = rig(window_config, clock, Size(1500, 938))
    api.windows[0].client = api.windows[0].surface = Size(1500, 938)
    device.screenshot()
    assert api.windows[0].client == SIZE


def test_a_little_larger_than_the_picture_is_cut_off(window_config, clock):
    """Pulled by 40 pixels: the next step of the picture is 60 away, the rest is black."""
    api, device = rig(window_config, clock, Size(1500, 938))
    device.screenshot()
    api.windows[0].client, api.windows[0].surface = Size(1240, 775), SIZE
    assert device.screenshot().shape == (750, 1200, 3)


def held_by_the_user(api: FakeWindowApi) -> None:
    pulls = iter(range(1, 1000))

    def pull(_hwnd: int) -> Size:
        return Size(1100 - next(pulls), 700)

    api.client_size = pull


def test_a_window_that_is_being_pulled_smaller_does_not_end_the_run(window_config, clock):
    api, device = rig(window_config, clock, Size(1500, 938))
    device.screenshot()
    held_by_the_user(api)
    with pytest.raises(WindowResizing) as error:
        device.tap(Point(5, 5))
    assert not is_fatal(error.value) and error.value.transient


def test_a_size_that_changes_during_the_picture_is_looked_at_again(window_config, clock):
    api, _ = rig(window_config, clock, Size(1500, 938))
    window = GameWindow(api, window_config.window, sleep=clock.sleep)
    device = WindowDevice(window, screenshot_retries=1, retry_backoff_s=0, sleep=clock.sleep)
    device.screenshot()
    capture = api.capture_client

    def pulled(hwnd):
        api.capture_client = capture
        api.windows[0].client = api.windows[0].surface = Size(1350, 844)
        return capture(hwnd)

    api.capture_client = pulled
    assert device.screenshot().shape == (750, 1200, 3)


def test_a_window_minimized_while_it_is_resized_does_not_end_the_run(window_config, clock):
    api, device = rig(window_config, clock, Size(1500, 938))
    device.screenshot()
    api.windows[0].client = api.windows[0].surface = Size(1100, 688)

    def minimized(_hwnd, _size):
        api.windows[0].minimized, api.windows[0].client = True, Size(0, 0)

    api.resize_client = minimized
    with pytest.raises(WindowResizing, match="minimized"):
        device.tap(Point(5, 5))


def test_a_search_that_was_stopped_is_done_again(window_config, clock):
    """1224x765 with a picture of 1155 is a step on the way, not the size of a small screen."""
    api, device = rig(window_config, clock, Size(1500, 938))
    api.windows[0].client, api.windows[0].surface = Size(1224, 765), Size(1155, 722)
    device.screenshot()
    assert api.windows[0].surface.width >= SIZE.width


def test_a_second_command_leaves_the_size_to_the_bot_that_plays(window_config, clock):
    api, _ = rig(window_config, clock, Size(1500, 938))
    api.windows[0].client = api.windows[0].surface = Size(1500, 938)
    GameWindow(api, window_config.window, sleep=clock.sleep, shared=lambda: True).prepare()
    assert api.count("resize_client") == 0


def test_the_next_command_keeps_the_size_of_a_small_screen(window_config, clock):
    api, device = rig(window_config, clock, Size(1150, 719))
    device.screenshot()
    before = api.count("resize_client")
    window = GameWindow(api, window_config.window, sleep=clock.sleep)
    window.prepare()
    assert api.count("resize_client") == before


def limited(api: FakeWindowApi, most: Size) -> None:
    """Windows makes no window larger than ``most``."""
    resize = api.resize_client

    def smaller(hwnd: int, size: Size) -> None:
        resize(hwnd, Size(min(size.width, most.width), min(size.height, most.height)))

    api.resize_client = smaller


@pytest.mark.parametrize("width", [1205, 1215, 1230, 1245, 1260, 1275, 1300])
def test_a_screen_hardly_larger_than_the_picture_is_searched_only_once(window_config, clock, width):
    most = Size(width, round(width / 1.6) + 1)
    api, device = rig(window_config, clock, Size(width, round(width / 1.6)))
    limited(api, most)
    device.screenshot()
    client, resized = api.client_size(HWND), api.count("resize_client")
    for _ in range(3):
        GameWindow(api, window_config.window, sleep=clock.sleep).prepare()
    assert api.client_size(HWND) == client
    assert api.count("resize_client") == resized


def test_a_size_that_an_older_version_chose_is_looked_for_anew_once(window_config, clock):
    """It took the smallest picture that is large enough, where fewer texts are read."""
    api, device = rig(window_config, clock, Size(1541, 963))
    api.windows[0].client, api.windows[0].surface = Size(1248, 780), Size(1232, 770)
    device.screenshot()
    assert api.surface_size(HWND).width / SIZE.width > 1.1
    resized = api.count("resize_client")
    GameWindow(api, window_config.window, sleep=clock.sleep).prepare()
    assert api.count("resize_client") == resized
