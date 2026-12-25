"""Where the game window is on the desktop: Win32 calls for ``window_place``.

Nothing here gives the window the focus or brings it to the front.
"""

import ctypes
from ctypes import wintypes

from cocbot.errors import WindowError
from cocbot.geometry import Point, Region

_SM_XVIRTUALSCREEN, _SM_YVIRTUALSCREEN, _SM_CXVIRTUALSCREEN, _SM_CYVIRTUALSCREEN = 76, 77, 78, 79
_SPI_GETWORKAREA = 0x30
_SW_SHOWNOACTIVATE, _SW_SHOWMINNOACTIVE = 4, 7
_SWP_NOSIZE, _SWP_NOZORDER, _SWP_NOACTIVATE = 0x1, 0x4, 0x10
_HWND_BOTTOM = 1
_SW_HIDE, _GA_ROOTOWNER = 0, 3


class _Placement(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("showCmd", wintypes.UINT),
        ("ptMinPosition", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("rcNormalPosition", wintypes.RECT),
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
