"""Where the game window is on the desktop, and the screens: Win32 calls for
``window_place`` and ``window_format``.

Only ``open_active`` gives the window the focus, for a start with a changed screen.
"""

import ctypes
from ctypes import wintypes

from cocbot.errors import WindowError
from cocbot.geometry import Point, Region
from cocbot.screen_modes import Mode, Shown

_SM_XVIRTUALSCREEN, _SM_YVIRTUALSCREEN, _SM_CXVIRTUALSCREEN, _SM_CYVIRTUALSCREEN = 76, 77, 78, 79
_SPI_GETWORKAREA = 0x30
_SW_SHOWNOACTIVATE, _SW_SHOWMINNOACTIVE = 4, 7
_SWP_NOSIZE, _SWP_NOZORDER, _SWP_NOACTIVATE = 0x1, 0x4, 0x10
_HWND_BOTTOM = 1
_SW_HIDE, _GA_ROOTOWNER = 0, 3
_SW_MINIMIZE, _SW_RESTORE = 6, 9
_ENUM_CURRENT, _ENUM_STORED = 0xFFFFFFFF, 0xFFFFFFFE
_SCREEN_ATTACHED, _SCREEN_MAIN = 0x1, 0x4
_MONITOR_NEAREST = 2
# Temporary: Windows undoes it when the process that asked for it ends.
_CDS_FULLSCREEN = 0x4
_DM_POSITION, _DM_ORIENTATION = 0x20, 0x80
_DM_MODE = 0x40000 | 0x80000 | 0x100000 | 0x400000  # bits, width, height, rate
_DM_INTERLACED = 0x2


class _Placement(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("showCmd", wintypes.UINT),
        ("ptMinPosition", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("rcNormalPosition", wintypes.RECT),
    ]


class _DevMode(ctypes.Structure):
    """``DEVMODEW`` with the fields of a screen."""

    _fields_ = [
        ("dmDeviceName", wintypes.WCHAR * 32),
        ("dmSpecVersion", wintypes.WORD),
        ("dmDriverVersion", wintypes.WORD),
        ("dmSize", wintypes.WORD),
        ("dmDriverExtra", wintypes.WORD),
        ("dmFields", wintypes.DWORD),
        ("dmPosition", wintypes.POINT),
        ("dmDisplayOrientation", wintypes.DWORD),
        ("dmDisplayFixedOutput", wintypes.DWORD),
        ("printer", ctypes.c_short * 5),
        ("dmFormName", wintypes.WCHAR * 32),
        ("dmLogPixels", wintypes.WORD),
        ("dmBitsPerPel", wintypes.DWORD),
        ("dmPelsWidth", wintypes.DWORD),
        ("dmPelsHeight", wintypes.DWORD),
        ("dmDisplayFlags", wintypes.DWORD),
        ("dmDisplayFrequency", wintypes.DWORD),
        ("rest", wintypes.DWORD * 8),
    ]


class _DisplayDevice(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("DeviceName", wintypes.WCHAR * 32),
        ("DeviceString", wintypes.WCHAR * 128),
        ("StateFlags", wintypes.DWORD),
        ("DeviceID", wintypes.WCHAR * 128),
        ("DeviceKey", wintypes.WCHAR * 128),
    ]


class _MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


def _region(rect: wintypes.RECT) -> Region:
    return Region(rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def show_console(visible: bool) -> bool:
    """Hide the console window of this process, or bring it back. In a terminal program with
    tabs the window may hold other work, so that one is only minimized. False: none is there."""
    kernel32, user32 = ctypes.WinDLL("kernel32"), ctypes.WinDLL("user32")
    kernel32.GetConsoleWindow.restype = user32.GetAncestor.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    console = kernel32.GetConsoleWindow()
    window = user32.GetAncestor(console, _GA_ROOTOWNER) if console else None
    if not window or not (visible or user32.IsWindowVisible(wintypes.HWND(window))):
        return False
    away = _SW_HIDE if window == console else _SW_SHOWMINNOACTIVE
    user32.ShowWindow(window, _SW_SHOWNOACTIVATE if visible else away)
    return True


class Win32Place:
    def __init__(self) -> None:
        # Handles of its own, so that the argument types here change nothing elsewhere.
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        for name in ("GetWindowPlacement", "SetWindowPlacement"):
            getattr(user32, name).argtypes = [wintypes.HWND, ctypes.POINTER(_Placement)]
        user32.SetWindowPos.argtypes = [
            wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT,
        ]  # fmt: skip
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        self._user32 = user32

    def is_active(self, hwnd: int) -> bool:
        return int(self._user32.GetForegroundWindow() or 0) == hwnd

    def rect(self, hwnd: int) -> Region:
        rect = wintypes.RECT()
        if not self._user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            raise WindowError(f"GetWindowRect failed (error {ctypes.get_last_error()})")
        return _region(rect)

    def desktop(self) -> Region:
        """All screens together."""
        metric = self._user32.GetSystemMetrics
        return Region(
            metric(_SM_XVIRTUALSCREEN), metric(_SM_YVIRTUALSCREEN),
            metric(_SM_CXVIRTUALSCREEN), metric(_SM_CYVIRTUALSCREEN),
        )  # fmt: skip

    def work_area(self) -> Region:
        """The main screen without the taskbar."""
        rect = wintypes.RECT()
        self._user32.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
        return _region(rect)

    def normal_rect(self, hwnd: int) -> Region:
        """Where a minimized window was before."""
        rect, area = _region(self._placement(hwnd).rcNormalPosition), self.work_area()
        # A placement counts from the work area, everything else from the screen.
        return Region(rect.x + area.x, rect.y + area.y, rect.w, rect.h)

    def _placement(self, hwnd: int) -> _Placement:
        placement = _Placement(length=ctypes.sizeof(_Placement))
        if not self._user32.GetWindowPlacement(hwnd, ctypes.byref(placement)):
            raise WindowError(f"GetWindowPlacement failed (error {ctypes.get_last_error()})")
        return placement

    def restore_at(self, hwnd: int, corner: Point) -> None:
        """Bring a minimized window back with its top left at ``corner``."""
        self._place(hwnd, corner, _SW_SHOWNOACTIVATE)

    def minimize_at(self, hwnd: int, corner: Point) -> None:
        """Minimize the window; it opens with its top left at ``corner``."""
        self._place(hwnd, corner, _SW_SHOWMINNOACTIVE)

    def _place(self, hwnd: int, corner: Point, show: int) -> None:
        placement, area = self._placement(hwnd), self.work_area()
        old, x, y = placement.rcNormalPosition, corner.x - area.x, corner.y - area.y
        placement.rcNormalPosition = wintypes.RECT(
            x, y, x + old.right - old.left, y + old.bottom - old.top
        )
        placement.flags = 0  # not back to maximized
        placement.showCmd = show
        if not self._user32.SetWindowPlacement(hwnd, ctypes.byref(placement)):
            raise WindowError(f"SetWindowPlacement failed (error {ctypes.get_last_error()})")

    def move(self, hwnd: int, corner: Point, *, behind: bool = False) -> None:
        """``behind``: below every other window, so that Windows does not make it the
        active one when the user closes another."""
        flags = _SWP_NOSIZE | _SWP_NOACTIVATE | (0 if behind else _SWP_NOZORDER)
        after = _HWND_BOTTOM if behind else None
        if not self._user32.SetWindowPos(hwnd, after, corner.x, corner.y, 0, 0, flags):
            raise WindowError(f"SetWindowPos failed (error {ctypes.get_last_error()})")

    def foreground(self) -> int:
        """The window the user works in; 0 when there is none."""
        return int(self._user32.GetForegroundWindow() or 0)

    def minimize(self, hwnd: int) -> None:
        """The focus goes to the next window, if this one had it."""
        self._user32.ShowWindow(hwnd, _SW_MINIMIZE)

    def open_active(self, hwnd: int) -> None:
        self._user32.ShowWindow(hwnd, _SW_RESTORE)

    def show(self, hwnd: int) -> None:
        self._user32.ShowWindow(hwnd, _SW_SHOWNOACTIVATE)


class Win32Screens:
    """``ScreenApi`` on top of user32. Nothing is ever stored in the settings of Windows."""

    def __init__(self) -> None:
        w = wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        mode_p = ctypes.POINTER(_DevMode)
        user32.EnumDisplayDevicesW.argtypes = [
            w.LPCWSTR, w.DWORD, ctypes.POINTER(_DisplayDevice), w.DWORD,
        ]  # fmt: skip
        user32.EnumDisplaySettingsExW.argtypes = [w.LPCWSTR, w.DWORD, mode_p, w.DWORD]
        user32.ChangeDisplaySettingsExW.argtypes = [
            w.LPCWSTR, mode_p, w.HWND, w.DWORD, w.LPVOID,
        ]  # fmt: skip
        user32.ChangeDisplaySettingsExW.restype = w.LONG
        user32.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
        user32.MonitorFromWindow.restype = w.HANDLE
        user32.GetMonitorInfoW.argtypes = [w.HANDLE, ctypes.POINTER(_MonitorInfo)]
        self._user32 = user32

    def _devices(self) -> list[tuple[str, bool]]:
        """The screens of the desktop, each with whether it is the main one."""
        found = []
        device = _DisplayDevice(cb=ctypes.sizeof(_DisplayDevice))
        number = 0
        while self._user32.EnumDisplayDevicesW(None, number, ctypes.byref(device), 0):
            if device.StateFlags & _SCREEN_ATTACHED:
                found.append((device.DeviceName, bool(device.StateFlags & _SCREEN_MAIN)))
            number += 1
        return found

    def _settings(self, device: str, number: int) -> _DevMode | None:
        raw = _DevMode(dmSize=ctypes.sizeof(_DevMode))
        if not self._user32.EnumDisplaySettingsExW(device, number, ctypes.byref(raw), 0):
            return None
        return raw

    def _all(self, which: int) -> tuple[Shown, ...]:
        screens = []
        for device, main in self._devices():
            raw = self._settings(device, which)
            if raw is None:
                raise WindowError(f"the settings of the screen {device} cannot be read")
            screens.append(Shown(device, raw.dmPosition.x, raw.dmPosition.y, main, _mode(raw)))
        return tuple(screens)

    def shown(self) -> tuple[Shown, ...]:
        return self._all(_ENUM_CURRENT)

    def stored(self) -> tuple[Shown, ...]:
        return self._all(_ENUM_STORED)

    def modes(self, device: str) -> list[Mode]:
        """What the screen can show, as it is turned now."""
        found, number = [], 0
        while (raw := self._settings(device, number)) is not None:
            if not raw.dmDisplayFlags & _DM_INTERLACED:
                found.append(_mode(raw))
            number += 1
        return found

    def of_window(self, hwnd: int) -> str:
        info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
        monitor = self._user32.MonitorFromWindow(hwnd, _MONITOR_NEAREST)
        if not self._user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            raise WindowError(f"GetMonitorInfoW failed (error {ctypes.get_last_error()})")
        return info.szDevice

    def change(self, device: str, mode: Mode) -> None:
        self._change(device, _raw(mode), _CDS_FULLSCREEN)

    def put(self, screen: Shown) -> None:
        raw = _raw(screen.mode)
        raw.dmPosition = wintypes.POINT(screen.x, screen.y)
        raw.dmFields |= _DM_POSITION
        self._change(screen.device, raw, 0)

    def reset(self) -> None:
        self._change(None, None, 0)

    def _change(self, device: str | None, raw: _DevMode | None, flags: int) -> None:
        mode = None if raw is None else ctypes.byref(raw)
        result = self._user32.ChangeDisplaySettingsExW(device, mode, None, flags, None)
        if result != 0:
            raise WindowError(f"ChangeDisplaySettingsExW returned {result}")


def _mode(raw: _DevMode) -> Mode:
    return Mode(
        raw.dmPelsWidth, raw.dmPelsHeight, raw.dmDisplayFrequency, raw.dmBitsPerPel,
        raw.dmDisplayOrientation,
    )  # fmt: skip


def _raw(mode: Mode) -> _DevMode:
    return _DevMode(
        dmSize=ctypes.sizeof(_DevMode), dmFields=_DM_MODE | _DM_ORIENTATION,
        dmPelsWidth=mode.width, dmPelsHeight=mode.height, dmDisplayFrequency=mode.rate,
        dmBitsPerPel=mode.bits, dmDisplayOrientation=mode.turn,
    )  # fmt: skip
