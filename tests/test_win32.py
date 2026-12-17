import importlib
import sys

import pytest

from cocbot import win32
from cocbot.errors import WindowError
from cocbot.geometry import Point


def test_importing_the_module_loads_no_library():
    module = importlib.reload(win32)
    # Libraries are loaded and the process is configured only when the API is created.
    assert not any(name.startswith("_user32") for name in vars(module))
    assert callable(module.Win32Api)


def test_the_api_needs_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(WindowError, match="needs Windows") as info:
        win32.Win32Api()
    assert info.value.exit_code == 3


@pytest.mark.parametrize(
    ("point", "expected"),
    [(Point(0, 0), 0), (Point(337, 708), (708 << 16) | 337), (Point(1199, 749), 0x02ED04AF)],
)
def test_mouse_coordinates_are_packed_as_client_pixels(point, expected):
    assert win32._lparam(point) == expected


@pytest.mark.parametrize(
    ("delta", "expected"),
    [(120, 0x00780000), (-120, 0xFF880000), (240, 0x00F00000), (-32768, 0x80000000)],
)
def test_the_wheel_distance_is_the_signed_high_word(delta, expected):
    assert win32._wheel_wparam(delta) == expected


@pytest.mark.parametrize("delta", [0, 32768, -32769, 120.0, True, "120", None])
def test_a_bad_wheel_distance_is_rejected(delta):
    with pytest.raises(ValueError, match="wheel delta"):
        win32._wheel_wparam(delta)


@pytest.mark.parametrize(
    ("x", "y", "expected"),
    [(0, 0, 0), (700, 400, (400 << 16) | 700), (-1920, -8, 0xFFF8F880), (70000, 5, 0x00051170)],
)
def test_wheel_coordinates_are_packed_as_screen_pixels(x, y, expected):
    assert win32._screen_lparam(x, y) == expected


@pytest.mark.parametrize(
    ("message", "expected"),
    [(win32.WM_MOUSEMOVE, 0x02000001), (win32.WM_LBUTTONDOWN, 0x02010001), (0, 1)],
)
def test_hit_lparam_packs_htclient_and_message(message, expected):
    assert win32._hit_lparam(message) == expected


@pytest.mark.parametrize("message", [-1, 0x10000, 512.0, True, "0x0201", None])
def test_a_bad_hit_lparam_message_is_rejected(message):
    with pytest.raises(ValueError, match="window message"):
        win32._hit_lparam(message)


@pytest.mark.skipif(sys.platform != "win32", reason="needs the Win32 API")
def test_finding_a_class_that_does_not_exist_returns_nothing():
    api = win32.Win32Api()
    assert api.find_windows("cocbot-no-such-class", "x") == []
    # Creating the API twice is fine: the DPI setting is refused the second time.
    assert win32.Win32Api().find_windows("cocbot-no-such-class", "x") == []


@pytest.mark.skipif(sys.platform != "win32", reason="needs the Win32 API")
def test_the_api_is_per_monitor_dpi_aware():
    assert win32.Win32Api()._dpi_awareness() == 2


@pytest.mark.skipif(sys.platform != "win32", reason="needs the Win32 API")
@pytest.mark.parametrize("awareness", [0, 1, -1])
def test_the_api_refuses_a_process_that_is_not_per_monitor_dpi_aware(monkeypatch, awareness):
    monkeypatch.setattr(win32.Win32Api, "_dpi_awareness", lambda _self: awareness)
    with pytest.raises(WindowError, match="not per-monitor DPI aware") as info:
        win32.Win32Api()
    assert info.value.exit_code == 3


@pytest.mark.skipif(sys.platform != "win32", reason="needs the Win32 API")
@pytest.mark.parametrize(("class_prefix", "title_prefix"), [("", "x"), ("x", "")])
def test_empty_prefixes_are_rejected(class_prefix, title_prefix):
    with pytest.raises(ValueError, match="must not be empty"):
        win32.Win32Api().find_windows(class_prefix, title_prefix)
