"""Read-only health checks for the whole chain from config to screenshot.

Emulator backend, commands issued: ``ldconsole list2``, ``adb version``, ``adb devices``
and, for the dedicated instance only, ``wm size``, ``pm list packages`` and ``screencap``.

Window backend, Win32 calls issued: enumerating windows, reading the state and the sizes
of the game window, capturing its client area with ``PrintWindow`` and asking whether the
Windows session is locked. The window is never restored, resized, sent input or launched
here.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from cocbot.adb import ADB_DEBUG_HINT, Adb
from cocbot.config import Config
from cocbot.device import AdbDevice
from cocbot.errors import BotError, ToolNotFoundError, WrongResolutionError
from cocbot.geometry import Size
from cocbot.ldconsole import (
    CREATE_HINT,
    Instance,
    LdConsole,
    require_resolution,
    resolution_hint,
    select_own,
    serial_candidates,
)
from cocbot.proc import Runner, run_command
from cocbot.scout_layout import load_scout_layout
from cocbot.village import load_village_layout
from cocbot.vision import TEMPLATES_DIR, load_screens, read_frame_size, read_layout_toml
from cocbot.win32 import Win32Api, WindowApi
from cocbot.window import CLASS_PREFIX, GameWindow
from cocbot.window_fit import Fit, readable, same_shape

Status = Literal["ok", "warn", "fail", "skip"]
START_HINT = "cocbot start"
UNLOCK_HINT = "unlock the Windows session; the game ignores input while it is locked"
LOCAL_CONFIG_HINT = "set the path in config/local.toml"
# 'cocbot start' also runs 'adb connect', which doctor (read-only) never does.
ADB_DEVICE_HINT = f"{START_HINT}; if that times out: {ADB_DEBUG_HINT}"


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: Status
    detail: str
    hint: str = ""


def _skip(name: str, reason: str) -> CheckResult:
    return CheckResult(name, "skip", f"skipped: {reason}")


def _fail(name: str, exc: BotError, hint: str = "") -> CheckResult:
    if not hint and isinstance(exc, ToolNotFoundError):
        hint = LOCAL_CONFIG_HINT
    return CheckResult(name, "fail", " ".join(str(exc).split()), hint)


def _check_exe(name: str, path: Path) -> CheckResult:
    if path.is_file():
        return CheckResult(name, "ok", str(path))
    return CheckResult(name, "fail", f"not found: {path}", LOCAL_CONFIG_HINT)


def _check_serial(config: Config, adb: Adb, inst: Instance) -> tuple[CheckResult, str | None]:
    name = "adb device"
    configured = config.emulator.adb_serial
    candidates = (configured,) if configured else serial_candidates(inst.index)
    try:
        states = {entry.serial: entry.state for entry in adb.devices()}
    except BotError as exc:
        return _fail(name, exc), None
    for serial in candidates:
        if states.get(serial) == "device":
            return CheckResult(name, "ok", serial), serial
    seen = ", ".join(f"{s} ({states[s]})" for s in candidates if s in states) or "not listed"
    detail = f"{' / '.join(candidates)}: {seen}"
    return CheckResult(name, "fail", detail, ADB_DEVICE_HINT), None


def _check_wm_size(adb: Adb, expected: Size) -> CheckResult:
    name = "device screen size"
    try:
        actual = adb.wm_size()
    except BotError as exc:
        return _fail(name, exc)
    if actual in (expected, Size(expected.height, expected.width)):
        return CheckResult(name, "ok", f"wm size {actual}")
    error = WrongResolutionError(expected, actual, "wm size")
    return _fail(name, error, "check emulator.adb_serial: this may be a different instance")


def _check_package(device: AdbDevice, package: str) -> CheckResult:
    name = "game installed"
    try:
        installed = device.is_package_installed(package)
    except BotError as exc:
        return _fail(name, exc)
    if installed:
        return CheckResult(name, "ok", package)
    hint = "install the game in the dedicated instance"
    return CheckResult(name, "warn", f"{package} is not installed", hint)


def _check_screenshot(device: AdbDevice) -> CheckResult:
    name = "screenshot"
    try:
        frame = device.screenshot()
    except BotError as exc:
        return _fail(name, exc)
    return CheckResult(name, "ok", f"{frame.shape[1]}x{frame.shape[0]} frame decoded")


def _check_screens(config: Config, templates_dir: Path) -> CheckResult:
    name = "screen definitions"
    path = config.vision.screens_file
    try:
        definitions = load_screens(path, templates_dir, config.vision, config.size)
    except BotError as exc:
        return _fail(name, exc)
    if definitions:
        return CheckResult(name, "ok", f"{len(definitions)} screens defined")
    other = _other_frame_size(path, "screens file", config.size)
    if other is not None:
        detail = (
            f"{path.name} is for {other} frames, this backend has {config.size}: "
            "0 screens defined; every frame is 'unknown'"
        )
        return CheckResult(name, "warn", detail, _other_file_hint("vision.screens_file", other))
    hint = f"add definitions to {path}"
    return CheckResult(name, "warn", "0 screens defined; every frame is 'unknown'", hint)


def _other_frame_size(path: Path, what: str, size: Size) -> Size | None:
    """The frame size a layout file is written for, if it is not ``size``."""
    data = read_layout_toml(path, what)
    if "frame_size" not in data:
        return None
    frame_size = read_frame_size(data, path)
    return None if frame_size == size else frame_size


def _other_file_hint(key: str, other: Size) -> str:
    return (
        f"a layout file holds one frame size: write a file for this backend and set {key} "
        f"to it in config/local.toml; do not add to the {other} file"
    )


def _check_village(config: Config, templates_dir: Path) -> CheckResult:
    name = "village layout"
    path = config.village.layout_file
    try:
        layout = load_village_layout(path, templates_dir, config.size)
        if layout is not None:
            detail = (
                f"{len(layout.collect.kinds)} bubble kinds, {len(layout.counters.specs)} counters"
            )
            return CheckResult(name, "ok", detail)
        other = _other_frame_size(path, "village layout", config.size)
    except BotError as exc:
        return _fail(name, exc)
    detail = (
        f"{path.name} is for {other} frames, this backend has {config.size}: "
        "no village routine (nothing is collected, no counter is read)"
    )
    return CheckResult(name, "warn", detail, _other_file_hint("village.layout_file", other))


def _check_scout(config: Config, templates_dir: Path) -> CheckResult:
    name = "scout layout"
    path = config.scout.layout_file
    try:
        layout = load_scout_layout(path, templates_dir, config.size)
        if layout is not None:
            detail = f"{len(layout.buttons)} buttons, {len(layout.loot.rows)} loot rows"
            return CheckResult(name, "ok", detail)
        other = _other_frame_size(path, "scout layout", config.size)
    except BotError as exc:
        return _fail(name, exc)
    detail = (
        f"{path.name} is for {other} frames, this backend has {config.size}: "
        "no scout routine (cocbot scout and cocbot loot do not work)"
    )
    return CheckResult(name, "warn", detail, _other_file_hint("scout.layout_file", other))


WINDOW_RESTORE_HINT = f"{START_HINT} restores it without taking focus"
SURFACE_HINT = (
    "Google Play Games takes the shape of the picture from the screen when the game starts; "
    "the bot needs the shape of window.width/height"
)


# Whether Google Play Games renders exactly the configured size shows only once the window
# has it, and doctor never resizes the window.
SIZE_UNVERIFIED_HINT = (
    f"the size is verified only once the window has it: {START_HINT}, then run doctor again"
)


def _check_window_state(api: WindowApi, hwnd: int) -> CheckResult:
    """State of the very window the bot uses (its handle is shown to compare by hand)."""
    name = "game window"
    handle = f"hwnd 0x{hwnd:X}"
    try:
        if api.is_minimized(hwnd):
            # PrintWindow may go on returning normal frames, but every input is ignored.
            detail = f"minimized ({handle}): the game ignores input, frames may still arrive"
            return CheckResult(name, "fail", detail, WINDOW_RESTORE_HINT)
        if api.is_maximized(hwnd):
            detail = f"maximized ({handle}): the bot un-maximizes it when it runs"
            return CheckResult(name, "warn", detail)
    except BotError as exc:
        return _fail(name, exc)
    return CheckResult(name, "ok", f"normal ({handle})")


def _check_window_size(api: WindowApi, hwnd: int, expected: Size) -> CheckResult:
    name = "window size"
    try:
        client = api.client_size(hwnd)
        surface = api.surface_size(hwnd)
    except BotError as exc:
        return _fail(name, exc)
    if surface is not None and not readable(surface, expected):
        if client != expected:
            detail = (
                f"configured size {expected} does not have the aspect ratio of the game "
                f"surface ({surface})"
            )
            return CheckResult(name, "fail", detail, SURFACE_HINT)
        detail = f"game surface is {surface} inside a {client} client area"
        return CheckResult(name, "fail", detail, SURFACE_HINT)
    if surface and not same_shape(surface, expected):
        # Every size of a 16:9 picture is scaled; a small one only when the screen is small.
        if api.is_maximized(hwnd):
            return CheckResult(name, "warn", f"{surface}: the bot sizes it when it runs")
        return CheckResult(name, "ok", f"{surface} (16:9), read as {expected}")
    if surface and surface.width > expected.width and not api.is_maximized(hwnd):
        return CheckResult(name, "ok", f"{surface}, scaled to {expected}")
    if client != expected or surface not in (None, expected):
        detail = f"client area is {client}; the bot resizes it to {expected} when it runs"
        return CheckResult(name, "warn", detail, SIZE_UNVERIFIED_HINT)
    return CheckResult(name, "ok", str(expected))


def _check_window_screenshot(api: WindowApi, hwnd: int, expected: Size) -> CheckResult:
    name = "screenshot"
    try:
        client = api.client_size(hwnd)
        frame = api.capture_client(hwnd)
    except BotError as exc:
        return _fail(name, exc)
    if client != expected and frame.shape == (client.height, client.width, 3):
        frame = Fit(expected, client, api.surface_size(hwnd) or client).frame(frame)
    if frame.shape != (expected.height, expected.width, 3):
        actual = "x".join(str(n) for n in frame.shape[1::-1])
        return _fail(name, WrongResolutionError(expected, actual, "frame size"))
    if int(frame.max()) == 0:
        return CheckResult(name, "fail", "blank frame (all pixels are black)")
    return CheckResult(name, "ok", f"{expected} frame captured")


def _run_window_checks(
    config: Config, templates_dir: Path, window_api: WindowApi | None
) -> list[CheckResult]:
    """Checks of the window backend. Read-only: the window is left exactly as it is."""
    cfg = config.window
    results = [_check_exe("launcher executable", cfg.launcher_path)]

    # 2. game running: the window exists. The title beyond the prefix is never read.
    api = window_api
    hwnd: int | None = None
    name = "game running"
    try:
        if api is None:
            api = Win32Api()
        hwnd = GameWindow(api, cfg).find()
    except BotError as exc:
        results.append(_fail(name, exc))
    else:
        if hwnd is None:
            results.append(CheckResult(name, "fail", "not found", START_HINT))
        else:
            detail = f"window found (class {CLASS_PREFIX}*, title prefix {cfg.title_prefix!r})"
            results.append(CheckResult(name, "ok", detail))

    # 3. window state
    state: CheckResult | None = None
    if api is None or hwnd is None:
        results.append(_skip("game window", "game not running"))
    else:
        state = _check_window_state(api, hwnd)
        results.append(state)

    # 4. client and surface size
    size: CheckResult | None = None
    if api is None or hwnd is None or state is None or state.status not in ("ok", "warn"):
        results.append(_skip("window size", "no usable game window"))
    else:
        size = _check_window_size(api, hwnd, config.size)
        results.append(size)

    # 5. screenshot
    if api is None or hwnd is None or size is None or size.status != "ok":
        results.append(_skip("screenshot", "window is not in the configured size"))
    else:
        results.append(_check_window_screenshot(api, hwnd, config.size))

    # 6. screen definitions and 7. village layout
    results.append(_check_screens(config, templates_dir))
    results.append(_check_village(config, templates_dir))
    results.append(_check_scout(config, templates_dir))

    # 8. the Windows session: while it is locked the game ignores every posted input.
    if api is None:
        results.append(_skip("session", "no Win32 API"))
    else:
        state = api.lock_state()
        if state.locked:
            results.append(CheckResult("session", "fail", f"locked: {state.detail}", UNLOCK_HINT))
        else:
            results.append(CheckResult("session", "ok", f"unlocked: {state.detail}"))
    return results


def run_checks(
    config: Config,
    runner: Runner = run_command,
    *,
    templates_dir: Path = TEMPLATES_DIR,
    window_api: WindowApi | None = None,
) -> list[CheckResult]:
    """Run all checks in order. Errors become ``fail`` rows; dependents become ``skip``."""
    if config.bot.backend == "window":
        return _run_window_checks(config, templates_dir, window_api)
    emu = config.emulator
    timeout_s = config.timeouts.command_s
    results: list[CheckResult] = []

    # 1. ldconsole executable
    ld_exe = _check_exe("ldconsole executable", emu.ldconsole_path)
    results.append(ld_exe)

    # 2. adb executable and version
    adb = Adb(emu.adb_path, runner, timeout_s)
    adb_exe = _check_exe("adb executable", emu.adb_path)
    if adb_exe.status == "ok":
        try:
            adb_exe = CheckResult(adb_exe.name, "ok", f"{emu.adb_path} ({adb.version()})")
        except BotError as exc:
            adb_exe = _fail(adb_exe.name, exc)
    results.append(adb_exe)

    # 3. ldconsole list2 parses
    instances: list[Instance] | None = None
    name = "instance list"
    if ld_exe.status != "ok":
        results.append(_skip(name, "ldconsole not available"))
    else:
        try:
            instances = LdConsole(emu, runner, timeout_s).list_instances()
            results.append(CheckResult(name, "ok", f"{len(instances)} instance(s) found"))
        except BotError as exc:
            results.append(_fail(name, exc))

    # 4. own instance exists, is unique and not protected
    own: Instance | None = None
    name = "dedicated instance"
    if instances is None:
        results.append(_skip(name, "instance list not available"))
    else:
        try:
            own = select_own(instances, emu)
            results.append(CheckResult(name, "ok", f"{own.name!r} (index {own.index})"))
        except BotError as exc:
            results.append(_fail(name, exc, CREATE_HINT))

    # 5. resolution and 6. booted
    booted = False
    if own is None:
        results.append(_skip("instance resolution", "no dedicated instance"))
        results.append(_skip("instance booted", "no dedicated instance"))
    else:
        try:
            require_resolution(own, emu)
            detail = f"{own.width}x{own.height} @ {own.dpi} dpi"
            results.append(CheckResult("instance resolution", "ok", detail))
        except BotError as exc:
            hint = f"{resolution_hint(emu)} (while the instance is stopped)"
            results.append(_fail("instance resolution", exc, hint))
        booted = own.is_booted
        if booted:
            results.append(CheckResult("instance booted", "ok", f"pid {own.pid}"))
        else:
            state = "starting" if own.is_running else "stopped"
            results.append(
                CheckResult("instance booted", "fail", f"instance is {state}", START_HINT)
            )

    # 7. adb serial (no 'adb connect' here: doctor changes nothing)
    serial: str | None = None
    if own is None or not booted:
        results.append(_skip("adb device", "instance not booted"))
    elif adb_exe.status != "ok":
        results.append(_skip("adb device", "adb not available"))
    else:
        row, serial = _check_serial(config, adb, own)
        results.append(row)

    # 8. wm size, 9. game package, 10. screenshot
    if serial is None:
        for name in ("device screen size", "game installed", "screenshot"):
            results.append(_skip(name, "no adb device"))
    else:
        bound = adb.with_serial(serial)
        device = AdbDevice(
            bound,
            config.size,
            screenshot_timeout_s=config.timeouts.screenshot_s,
            screenshot_retries=0,
            retry_backoff_s=0,
        )
        results.append(_check_wm_size(bound, config.size))
        results.append(_check_package(device, config.game.package))
        results.append(_check_screenshot(device))

    # 11. screen definitions and 12. village layout
    results.append(_check_screens(config, templates_dir))
    results.append(_check_village(config, templates_dir))
    results.append(_check_scout(config, templates_dir))
    return results


def format_results(results: list[CheckResult]) -> str:
    """Render the check table as plain text, one row per check plus optional hint lines."""
    width = max((len(result.name) for result in results), default=0)
    lines: list[str] = []
    for result in results:
        lines.append(f"[{result.status.upper():<4}] {result.name:<{width}}  {result.detail}")
        if result.hint and result.status in ("fail", "warn"):
            lines.append(f"{'':<7}{'':<{width}}  hint: {result.hint}")
    return "\n".join(lines)
