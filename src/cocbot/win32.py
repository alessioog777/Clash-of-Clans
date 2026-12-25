"""Win32 access for the window backend. Only this module and ``panel_input`` import ``ctypes``.

Everything here works on a window that is in the background: frames come from
``PrintWindow`` and input is posted to the window's message queue. Nothing in this module
moves the cursor, synthesizes hardware input or activates a window.
"""

import ctypes
import sys
from ctypes import wintypes
from typing import Protocol

import numpy as np

from cocbot.errors import ScreenshotError, WindowError
from cocbot.geometry import Frame, Point, Size
from cocbot.session_lock import (
    WTS_SESSIONSTATE_LOCK,
    WTS_SESSIONSTATE_UNLOCK,
    LockState,
    lock_state_from,
)

SURFACE_CLASS = "subWin"
_CLASS_NAME_CHARS = 256

_SW_SHOWNOACTIVATE = 4
_SW_HIDE, _SW_SHOWMINNOACTIVE, _GA_ROOTOWNER = 0, 7, 3
_GWL_STYLE = -16
_GWL_EXSTYLE = -20
# SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER
_SWP_FLAGS = 0x0002 | 0x0004 | 0x0010 | 0x0200
# PW_CLIENTONLY | PW_RENDERFULLCONTENT; without the second flag the frame is black.
_PRINT_FLAGS = 0x1 | 0x2
_WM_CLOSE = 0x0010
_WM_MOUSEMOVE = 0x0200
_WM_LBUTTONDOWN = 0x0201
_WM_LBUTTONUP = 0x0202
_WM_MOUSEWHEEL = 0x020A
# One notch of a mouse wheel; the sign is the direction (positive: away from the user).
WHEEL_DELTA = 120
_MK_LBUTTON = 0x0001
_PROCESS_PER_MONITOR_DPI_AWARE = 2
# Session lock detection, see ``cocbot.session_lock``.
_DESKTOP_READOBJECTS = 0x0001
_DESKTOP_SWITCHDESKTOP = 0x0100
_UOI_NAME = 2
_DESKTOP_NAME_CHARS = 256
_WTS_CURRENT_SESSION = 0xFFFFFFFF
_WTS_SESSION_INFO_EX = 25

_ABOVE_NORMAL_PRIORITY_CLASS = 0x8000


def go_first() -> None:
    """Other programs must not slow a battle down: with a busy PC the army took 43 and 51 s
    to go down instead of 25, and both battles were lost (25.12.)."""
    if sys.platform == "win32":
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        process = ctypes.c_void_p(kernel.GetCurrentProcess())
        kernel.SetPriorityClass(process, _ABOVE_NORMAL_PRIORITY_CLASS)


class WindowApi(Protocol):
    """What the window backend needs from the operating system. Tests use a fake."""

    def find_windows(self, class_prefix: str, title_prefix: str) -> list[int]: ...

    def is_minimized(self, hwnd: int) -> bool: ...

    def is_maximized(self, hwnd: int) -> bool: ...

    def client_size(self, hwnd: int) -> Size: ...

    def surface_size(self, hwnd: int) -> Size | None: ...

    def show_no_activate(self, hwnd: int) -> None: ...

    def resize_client(self, hwnd: int, size: Size) -> None: ...

    def capture_client(self, hwnd: int) -> Frame: ...

    def mouse_move(self, hwnd: int, point: Point, *, pressed: bool) -> None: ...

    def mouse_down(self, hwnd: int, point: Point) -> None: ...

    def mouse_up(self, hwnd: int, point: Point) -> None: ...

    def mouse_wheel(self, hwnd: int, point: Point, delta: int) -> None: ...

    def close(self, hwnd: int) -> None: ...

    def lock_state(self) -> LockState: ...


class _WtsInfoExLevel1(ctypes.Structure):
    _fields_ = [
        ("SessionId", wintypes.ULONG),
        ("SessionState", ctypes.c_int),
        ("SessionFlags", wintypes.LONG),
        ("WinStationName", wintypes.WCHAR * 33),
        ("UserName", wintypes.WCHAR * 21),
        ("DomainName", wintypes.WCHAR * 18),
        ("LogonTime", ctypes.c_longlong),
        ("ConnectTime", ctypes.c_longlong),
        ("DisconnectTime", ctypes.c_longlong),
        ("LastInputTime", ctypes.c_longlong),
        ("CurrentTime", ctypes.c_longlong),
        ("IncomingBytes", wintypes.DWORD),
        ("OutgoingBytes", wintypes.DWORD),
        ("IncomingFrames", wintypes.DWORD),
        ("OutgoingFrames", wintypes.DWORD),
        ("IncomingCompressedBytes", wintypes.DWORD),
        ("OutgoingCompressedBytes", wintypes.DWORD),
    ]


class _WtsInfoEx(ctypes.Structure):
    # The union of WTSINFOEXW has this one member; its 64-bit fields align it to 8 bytes.
    _fields_ = [("Level", wintypes.DWORD), ("Data", _WtsInfoExLevel1)]


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("bmiHeader", _BitmapInfoHeader), ("bmiColors", wintypes.DWORD * 3)]


def _lparam(point: Point) -> int:
    """Client coordinates packed the way mouse messages carry them."""
    return (point.y << 16) | (point.x & 0xFFFF)


def _wheel_wparam(delta: int) -> int:
    """The wheel distance as the signed high word of ``wParam``; no key is held."""
    if type(delta) is not int or delta == 0 or not -0x8000 <= delta <= 0x7FFF:
        raise ValueError(f"a wheel delta must be a non-zero 16-bit integer, got {delta!r}")
    return (delta & 0xFFFF) << 16


def _screen_lparam(x: int, y: int) -> int:
    """Screen coordinates (which may be negative left of or above the primary monitor)
    packed the way ``WM_MOUSEWHEEL`` carries them."""
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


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


class Win32Api:
    """``WindowApi`` implementation on top of user32 and gdi32."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise WindowError("the window backend needs Windows")
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        try:
            self._wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)
        except OSError:
            # Only the second opinion of the lock check is lost.
            self._wtsapi32 = None
        self._enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        try:
            # A second call in the same process is refused, which is harmless: what counts
            # is the awareness that is in effect, and that is checked below.
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(_PROCESS_PER_MONITOR_DPI_AWARE)
        except OSError:
            pass
        self._declare()
        awareness = self._dpi_awareness()
        if awareness != _PROCESS_PER_MONITOR_DPI_AWARE:
            # Sizes and client coordinates would be virtualized: frames would be scaled
            # and posted input would land on other pixels than the ones requested.
            raise WindowError(
                f"this process is not per-monitor DPI aware (awareness {awareness}): remove "
                "the DPI compatibility override of python.exe or start the bot from a "
                "process that does not fix the DPI awareness"
            )

    def _dpi_awareness(self) -> int:
        """DPI awareness in effect for the calling thread (2 = per monitor)."""
        context = self._user32.GetThreadDpiAwarenessContext()
        return int(self._user32.GetAwarenessFromDpiAwarenessContext(context))

    def _declare(self) -> None:
        w = wintypes
        rect_p = ctypes.POINTER(w.RECT)
        user32 = {
            "EnumWindows": (w.BOOL, [self._enum_proc, w.LPARAM]),
            "EnumChildWindows": (w.BOOL, [w.HWND, self._enum_proc, w.LPARAM]),
            "IsWindowVisible": (w.BOOL, [w.HWND]),
            "IsIconic": (w.BOOL, [w.HWND]),
            "IsZoomed": (w.BOOL, [w.HWND]),
            "GetClassNameW": (ctypes.c_int, [w.HWND, w.LPWSTR, ctypes.c_int]),
            "GetWindowTextW": (ctypes.c_int, [w.HWND, w.LPWSTR, ctypes.c_int]),
            "GetClientRect": (w.BOOL, [w.HWND, rect_p]),
            "ShowWindow": (w.BOOL, [w.HWND, ctypes.c_int]),
            "GetWindowLongW": (w.LONG, [w.HWND, ctypes.c_int]),
            "GetDpiForWindow": (w.UINT, [w.HWND]),
            "GetThreadDpiAwarenessContext": (w.HANDLE, []),
            "GetAwarenessFromDpiAwarenessContext": (ctypes.c_int, [w.HANDLE]),
            "AdjustWindowRectExForDpi": (w.BOOL, [rect_p, w.DWORD, w.BOOL, w.DWORD, w.UINT]),
            "SetWindowPos": (
                w.BOOL,
                [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT],
            ),
            "GetDC": (w.HDC, [w.HWND]),
            "ReleaseDC": (ctypes.c_int, [w.HWND, w.HDC]),
            "PrintWindow": (w.BOOL, [w.HWND, w.HDC, w.UINT]),
            "PostMessageW": (w.BOOL, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]),
            "ClientToScreen": (w.BOOL, [w.HWND, ctypes.POINTER(w.POINT)]),
            "OpenInputDesktop": (w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]),
            "GetUserObjectInformationW": (
                w.BOOL,
                [w.HANDLE, ctypes.c_int, w.LPWSTR, w.DWORD, ctypes.POINTER(w.DWORD)],
            ),
            "CloseDesktop": (w.BOOL, [w.HANDLE]),
        }
        gdi32 = {
            "CreateCompatibleDC": (w.HDC, [w.HDC]),
            "CreateCompatibleBitmap": (w.HBITMAP, [w.HDC, ctypes.c_int, ctypes.c_int]),
            "SelectObject": (w.HGDIOBJ, [w.HDC, w.HGDIOBJ]),
            "DeleteObject": (w.BOOL, [w.HGDIOBJ]),
            "DeleteDC": (w.BOOL, [w.HDC]),
            "GetDIBits": (
                ctypes.c_int,
                [
                    w.HDC,
                    w.HBITMAP,
                    w.UINT,
                    w.UINT,
                    ctypes.c_void_p,
                    ctypes.POINTER(_BitmapInfo),
                    w.UINT,
                ],
            ),
        }
        wtsapi32 = {
            "WTSQuerySessionInformationW": (
                w.BOOL,
                [
                    w.HANDLE,
                    w.DWORD,
                    ctypes.c_int,
                    ctypes.POINTER(ctypes.c_void_p),
                    ctypes.POINTER(w.DWORD),
                ],
            ),
            "WTSFreeMemory": (None, [ctypes.c_void_p]),
        }
        libraries = [(self._user32, user32), (self._gdi32, gdi32)]
        if self._wtsapi32 is not None:
            libraries.append((self._wtsapi32, wtsapi32))
        for library, functions in libraries:
            for name, (restype, argtypes) in functions.items():
                function = getattr(library, name)
                function.restype = restype
                function.argtypes = argtypes

    def _class_name(self, hwnd: int) -> str:
        buffer = ctypes.create_unicode_buffer(_CLASS_NAME_CHARS)
        self._user32.GetClassNameW(hwnd, buffer, _CLASS_NAME_CHARS)
        return buffer.value

    def find_windows(self, class_prefix: str, title_prefix: str) -> list[int]:
        """Visible top-level windows whose class and title start with the given prefixes.

        Only ``len(title_prefix)`` characters of a title are ever copied, so whatever
        follows the prefix (the player name) never enters this process.
        """
        if not class_prefix or not title_prefix:
            raise ValueError("class_prefix and title_prefix must not be empty")
        found: list[int] = []
        title = ctypes.create_unicode_buffer(len(title_prefix) + 1)

        def visit(hwnd, _lparam_value) -> bool:
            if not self._user32.IsWindowVisible(hwnd):
                return True
            if not self._class_name(hwnd).startswith(class_prefix):
                return True
            title.value = ""
            self._user32.GetWindowTextW(hwnd, title, len(title_prefix) + 1)
            if title.value == title_prefix:
                found.append(int(hwnd))
            return True

        if not self._user32.EnumWindows(self._enum_proc(visit), 0):
            raise WindowError(f"EnumWindows failed (error {ctypes.get_last_error()})")
        return found

    def is_minimized(self, hwnd: int) -> bool:
        return bool(self._user32.IsIconic(hwnd))

    def is_maximized(self, hwnd: int) -> bool:
        return bool(self._user32.IsZoomed(hwnd))

    def _client_rect(self, hwnd: int) -> Size | None:
        rect = wintypes.RECT()
        if not self._user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return None
        return Size(rect.right, rect.bottom)

    def client_size(self, hwnd: int) -> Size:
        size = self._client_rect(hwnd)
        if size is None:
            raise WindowError(f"GetClientRect failed (error {ctypes.get_last_error()})")
        return size

    def surface_size(self, hwnd: int) -> Size | None:
        """Client size of the visible child window that shows the game, if there is one."""
        children: list[int] = []

        def visit(child, _lparam_value) -> bool:
            if self._user32.IsWindowVisible(child) and self._class_name(child) == SURFACE_CLASS:
                children.append(int(child))
                return False
            return True

        # The return value is not meaningful here: stopping the enumeration looks like failure.
        self._user32.EnumChildWindows(hwnd, self._enum_proc(visit), 0)
        return self._client_rect(children[0]) if children else None

    def show_no_activate(self, hwnd: int) -> None:
        """Restore a minimized or maximized window without giving it the focus."""
        self._user32.ShowWindow(hwnd, _SW_SHOWNOACTIVATE)

    def resize_client(self, hwnd: int, size: Size) -> None:
        """Resize the window so that its client area is ``size``; position and z-order stay."""
        user32 = self._user32
        style = user32.GetWindowLongW(hwnd, _GWL_STYLE) & 0xFFFFFFFF
        ex_style = user32.GetWindowLongW(hwnd, _GWL_EXSTYLE) & 0xFFFFFFFF
        rect = wintypes.RECT(0, 0, size.width, size.height)
        dpi = user32.GetDpiForWindow(hwnd)
        if not user32.AdjustWindowRectExForDpi(ctypes.byref(rect), style, False, ex_style, dpi):
            raise WindowError(f"AdjustWindowRectExForDpi failed (error {ctypes.get_last_error()})")
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if not user32.SetWindowPos(hwnd, None, 0, 0, width, height, _SWP_FLAGS):
            raise WindowError(f"SetWindowPos failed (error {ctypes.get_last_error()})")

    def capture_client(self, hwnd: int) -> Frame:
        """Return the client area as a BGR frame. Works while the window is covered."""
        size = self._client_rect(hwnd)
        if size is None or size.width <= 0 or size.height <= 0:
            raise ScreenshotError("the game window has no client area (minimized?)")
        width, height = size.width, size.height
        user32, gdi32 = self._user32, self._gdi32
        window_dc = user32.GetDC(hwnd)
        if not window_dc:
            raise ScreenshotError("GetDC failed for the game window")
        memory_dc = None
        bitmap = None
        try:
            memory_dc = gdi32.CreateCompatibleDC(window_dc)
            bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
            if not memory_dc or not bitmap:
                raise ScreenshotError("cannot create a bitmap for the game window")
            previous = gdi32.SelectObject(memory_dc, bitmap)
            printed = user32.PrintWindow(hwnd, memory_dc, _PRINT_FLAGS)
            gdi32.SelectObject(memory_dc, previous)
            if not printed:
                raise ScreenshotError("PrintWindow failed for the game window")
            info = _BitmapInfo()
            info.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
            info.bmiHeader.biWidth = width
            info.bmiHeader.biHeight = -height  # top-down rows
            info.bmiHeader.biPlanes = 1
            info.bmiHeader.biBitCount = 32
            info.bmiHeader.biCompression = 0
            buffer = ctypes.create_string_buffer(width * height * 4)
            rows = gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer, ctypes.byref(info), 0)
            if rows != height:
                raise ScreenshotError(f"GetDIBits returned {rows} of {height} rows")
            pixels = np.frombuffer(buffer, dtype=np.uint8).reshape(height, width, 4)
            return pixels[:, :, :3].copy()
        finally:
            if bitmap:
                gdi32.DeleteObject(bitmap)
            if memory_dc:
                gdi32.DeleteDC(memory_dc)
            user32.ReleaseDC(hwnd, window_dc)

    def _post(self, hwnd: int, message: int, wparam: int, lparam: int) -> None:
        if not self._user32.PostMessageW(hwnd, message, wparam, lparam):
            raise WindowError(
                f"PostMessageW 0x{message:04X} failed (error {ctypes.get_last_error()})"
            )

    def mouse_move(self, hwnd: int, point: Point, *, pressed: bool) -> None:
        self._post(hwnd, _WM_MOUSEMOVE, _MK_LBUTTON if pressed else 0, _lparam(point))

    def mouse_down(self, hwnd: int, point: Point) -> None:
        self._post(hwnd, _WM_LBUTTONDOWN, _MK_LBUTTON, _lparam(point))

    def mouse_up(self, hwnd: int, point: Point) -> None:
        self._post(hwnd, _WM_LBUTTONUP, 0, _lparam(point))

    def mouse_wheel(self, hwnd: int, point: Point, delta: int) -> None:
        """Post one turn of the mouse wheel over the client point ``point``.

        The message carries screen coordinates, so the point is converted; the real
        cursor is neither read nor moved, and the window is not activated.
        """
        wparam = _wheel_wparam(delta)
        screen = wintypes.POINT(point.x, point.y)
        if not self._user32.ClientToScreen(hwnd, ctypes.byref(screen)):
            raise WindowError(f"ClientToScreen failed (error {ctypes.get_last_error()})")
        self._post(hwnd, _WM_MOUSEWHEEL, wparam, _screen_lparam(screen.x, screen.y))

    def close(self, hwnd: int) -> None:
        """Ask the window to close, as its close button does."""
        self._post(hwnd, _WM_CLOSE, 0, 0)

    def lock_state(self) -> LockState:
        """Whether the Windows session is locked; never raises (see ``lock_state_from``).

        While it is locked the game ignores posted input although ``PrintWindow`` still
        returns frames, so this is the only way to tell.
        """
        opened, desktop = self._input_desktop()
        flags = None if opened and desktop is not None else self._wts_session_flags()
        return lock_state_from(opened, desktop, flags)

    def _input_desktop(self) -> tuple[bool, str | None]:
        """Whether the input desktop can be opened, and its name when it can be read."""
        user32 = self._user32
        try:
            handle = user32.OpenInputDesktop(
                0, False, _DESKTOP_READOBJECTS | _DESKTOP_SWITCHDESKTOP
            )
        except OSError:
            return False, None
        if not handle:
            return False, None
        try:
            name = ctypes.create_unicode_buffer(_DESKTOP_NAME_CHARS)
            needed = wintypes.DWORD(0)
            size = ctypes.sizeof(name)
            if not user32.GetUserObjectInformationW(
                handle, _UOI_NAME, name, size, ctypes.byref(needed)
            ):
                return True, None
            return True, name.value
        except OSError:
            return True, None
        finally:
            user32.CloseDesktop(handle)

    def _wts_session_flags(self) -> int | None:
        """``SessionFlags`` of this session (0 locked, 1 unlocked); None when unknown."""
        wts = self._wtsapi32
        if wts is None:
            return None
        buffer = ctypes.c_void_p()
        returned = wintypes.DWORD(0)
        try:
            if not wts.WTSQuerySessionInformationW(
                None,
                _WTS_CURRENT_SESSION,
                _WTS_SESSION_INFO_EX,
                ctypes.byref(buffer),
                ctypes.byref(returned),
            ):
                return None
        except OSError:
            return None
        try:
            if not buffer.value or returned.value < ctypes.sizeof(_WtsInfoEx):
                return None
            info = _WtsInfoEx.from_address(buffer.value)
            if info.Level != 1:
                return None
            flags = int(info.Data.SessionFlags)
            return flags if flags in (WTS_SESSIONSTATE_LOCK, WTS_SESSIONSTATE_UNLOCK) else None
        finally:
            if buffer.value:
                wts.WTSFreeMemory(buffer)
