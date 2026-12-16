from pathlib import Path

import pytest
from fakes import FakeDevice, make_frame, png_bytes, solid_frame

from cocbot.adb import Adb
from cocbot.device import AdbDevice, Device
from cocbot.errors import (
    CommandTimeout,
    CorruptImageError,
    DeviceOffline,
    InputError,
    WrongResolutionError,
)
from cocbot.geometry import Point, Size

EXE = str(Path("C:/fake/adb.exe"))
SERIAL = "emulator-5556"
SIZE = Size(1280, 720)
SCREENCAP = (EXE, "-s", SERIAL, "exec-out", "screencap", "-p")


@pytest.fixture(scope="module")
def png() -> bytes:
    return png_bytes(solid_frame(SIZE, (40, 50, 60)))


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def device(runner, sleeps):
    return AdbDevice(
        Adb(Path(EXE), runner, 15, SERIAL),
        SIZE,
        screenshot_timeout_s=20,
        screenshot_retries=2,
        retry_backoff_s=0.5,
        sleep=sleeps.append,
    )


def test_screenshot_argv_and_timeout(device, runner, png, sleeps):
    runner.script(SCREENCAP, stdout=png)
    frame = device.screenshot()
    assert frame.shape == (720, 1280, 3)
    assert frame[10, 10].tolist() == [40, 50, 60]
    assert runner.calls == [SCREENCAP]
    assert runner.timeouts == [20]
    assert sleeps == []


def test_screenshot_succeeds_after_transient_failures(device, runner, png, sleeps):
    runner.script(SCREENCAP, stdout=b"")
    runner.script(SCREENCAP, raises=CommandTimeout(SCREENCAP, 20))
    runner.script(SCREENCAP, stdout=png)
    assert device.screenshot().shape == (720, 1280, 3)
    assert runner.calls == [SCREENCAP] * 3
    assert sleeps == [0.5, 0.5]


def test_screenshot_retries_a_classified_adb_failure(device, runner, png, sleeps):
    runner.script(SCREENCAP, returncode=1, stderr=b"error: device offline")
    runner.script(SCREENCAP, stdout=png[:-30])
    runner.script(SCREENCAP, stdout=png)
    device.screenshot()
    assert sleeps == [0.5, 0.5]


def test_screenshot_gives_up_after_the_configured_retries(device, runner, png, sleeps):
    runner.script(SCREENCAP, stdout=b"")
    runner.script(SCREENCAP, returncode=1, stderr=b"error: device offline")
    runner.script(SCREENCAP, stdout=png[:-30])
    runner.script(SCREENCAP, stdout=png)  # must never be reached
    with pytest.raises(CorruptImageError, match="truncated"):
        device.screenshot()
    assert runner.calls == [SCREENCAP] * 3
    assert sleeps == [0.5, 0.5]


def test_screenshot_with_zero_retries_fails_at_once(runner, sleeps):
    device = AdbDevice(
        Adb(Path(EXE), runner, 15, SERIAL),
        SIZE,
        screenshot_timeout_s=20,
        screenshot_retries=0,
        retry_backoff_s=0.5,
        sleep=sleeps.append,
    )
    runner.script(SCREENCAP, returncode=1, stderr=b"error: device offline")
    with pytest.raises(DeviceOffline):
        device.screenshot()
    assert runner.calls == [SCREENCAP]
    assert sleeps == []


def test_wrong_resolution_is_not_retried(device, runner, sleeps):
    runner.script(SCREENCAP, stdout=png_bytes(solid_frame(Size(720, 1280), (9, 9, 9))), repeat=True)
    with pytest.raises(WrongResolutionError):
        device.screenshot()
    assert runner.calls == [SCREENCAP]
    assert sleeps == []


def test_blank_frame_is_retried(device, runner, png, sleeps):
    runner.script(SCREENCAP, stdout=png_bytes(solid_frame(SIZE, (0, 0, 0))))
    runner.script(SCREENCAP, stdout=png)
    device.screenshot()
    assert sleeps == [0.5]


def test_tap_argv(device, runner):
    argv = (EXE, "-s", SERIAL, "shell", "input", "tap", "100", "200")
    runner.script(argv)
    device.tap(Point(100, 200))
    assert runner.calls == [argv]


def test_tap_accepts_the_screen_corners(device, runner):
    for x, y in ((0, 0), (1279, 719)):
        runner.script((EXE, "-s", SERIAL, "shell", "input", "tap", str(x), str(y)))
        device.tap(Point(x, y))
    assert len(runner.calls) == 2


def test_swipe_argv(device, runner):
    argv = (EXE, "-s", SERIAL, "shell", "input", "swipe", "10", "20", "300", "400", "750")
    runner.script(argv)
    device.swipe(Point(10, 20), Point(300, 400), 750)
    assert runner.calls == [argv]


def test_swipe_default_duration(device, runner):
    argv = (EXE, "-s", SERIAL, "shell", "input", "swipe", "10", "20", "300", "400", "300")
    runner.script(argv)
    device.swipe(Point(10, 20), Point(300, 400))
    assert runner.calls == [argv]


BAD_POINTS = [
    Point(-1, 0),
    Point(0, -1),
    Point(1280, 0),
    Point(0, 720),
    Point(1.5, 2),
    Point(2, 3.0),
    Point(True, 1),
    Point(1, False),
    Point("5", 5),
]


@pytest.mark.parametrize("point", BAD_POINTS)
def test_bad_tap_coordinates_spawn_no_process(device, runner, point):
    with pytest.raises(InputError):
        device.tap(point)
    assert runner.calls == []


@pytest.mark.parametrize("point", BAD_POINTS)
def test_bad_swipe_coordinates_spawn_no_process(device, runner, point):
    with pytest.raises(InputError):
        device.swipe(point, Point(5, 5))
    with pytest.raises(InputError):
        device.swipe(Point(5, 5), point)
    assert runner.calls == []


@pytest.mark.parametrize("duration_ms", [49, 5001, 0, -300, 300.0, True, "300", None])
def test_bad_swipe_durations_spawn_no_process(device, runner, duration_ms):
    with pytest.raises(InputError):
        device.swipe(Point(1, 1), Point(2, 2), duration_ms)
    assert runner.calls == []


@pytest.mark.parametrize("notches", [-6, 1])
def test_the_adb_backend_refuses_a_wheel_turn_without_a_process(device, runner, notches):
    with pytest.raises(InputError, match="cannot turn a mouse wheel"):
        device.wheel(Point(600, 330), notches)
    assert runner.calls == []


@pytest.mark.parametrize(
    ("point", "notches"), [(Point(1280, 0), -1), (Point(5, 5), 0), (Point(5, 5), 11)]
)
def test_a_bad_wheel_turn_is_reported_as_such(device, runner, point, notches):
    with pytest.raises(InputError) as info:
        device.wheel(point, notches)
    assert "cannot turn" not in str(info.value)
    assert runner.calls == []


def test_tap_is_not_retried_after_a_timeout(device, runner, sleeps):
    argv = (EXE, "-s", SERIAL, "shell", "input", "tap", "1", "2")
    runner.script(argv, raises=CommandTimeout(argv, 15))
    runner.script(argv)  # a retry would consume this
    with pytest.raises(CommandTimeout):
        device.tap(Point(1, 2))
    assert runner.calls == [argv]
    assert sleeps == []


def test_swipe_is_not_retried_after_a_transient_failure(device, runner, sleeps):
    argv = (EXE, "-s", SERIAL, "shell", "input", "swipe", "1", "2", "3", "4", "300")
    runner.script(argv, returncode=1, stderr=b"error: device offline")
    runner.script(argv)
    with pytest.raises(DeviceOffline):
        device.swipe(Point(1, 2), Point(3, 4))
    assert runner.calls == [argv]
    assert sleeps == []


@pytest.mark.parametrize(
    ("stdout", "expected"),
    [
        (b"package:com.supercell.clashofclans\r\n", True),
        (
            b"package:com.supercell.clashofclans.beta\r\npackage:com.supercell.clashofclans\r\n",
            True,
        ),
        (b"package:com.supercell.clashofclans.beta\r\n", False),
        (b"xpackage:com.supercell.clashofclans\r\n", False),
        (b"", False),
    ],
)
def test_is_package_installed_matches_the_exact_line(device, runner, stdout, expected):
    package = "com.supercell.clashofclans"
    argv = (EXE, "-s", SERIAL, "shell", "pm", "list", "packages", package)
    runner.script(argv, stdout=stdout)
    assert device.is_package_installed(package) is expected
    assert runner.calls == [argv]


def test_is_package_installed_rejects_unsafe_names(device, runner):
    with pytest.raises(InputError):
        device.is_package_installed("com.example; reboot")
    assert runner.calls == []


def test_adb_device_needs_a_bound_client(runner):
    with pytest.raises(ValueError):
        AdbDevice(
            Adb(Path(EXE), runner),
            SIZE,
            screenshot_timeout_s=20,
            screenshot_retries=0,
            retry_backoff_s=0,
        )


def test_adb_device_satisfies_the_device_protocol(device):
    assert isinstance(device, Device)
    assert device.size == SIZE
    assert device.serial == SERIAL


def test_fake_device_satisfies_the_device_protocol():
    first, second = make_frame(SIZE, 1), make_frame(SIZE, 2)
    fake = FakeDevice([first, second], SIZE)
    assert isinstance(fake, Device)
    assert (fake.screenshot() == first).all()
    assert (fake.screenshot() == second).all()
    assert (fake.screenshot() == second).all()  # the last frame repeats
    fake.tap(Point(1, 2))
    fake.swipe(Point(1, 2), Point(3, 4), 500)
    fake.wheel(Point(5, 6), -6)
    assert fake.actions[3:] == [
        ("tap", Point(1, 2)),
        ("swipe", Point(1, 2), Point(3, 4), 500),
        ("wheel", Point(5, 6), -6),
    ]
