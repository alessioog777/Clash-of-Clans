"""Thin wrapper around one pinned adb binary.

Device commands are always addressed with ``-s <serial>``. The adb server is never
stopped or restarted from here.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from cocbot.errors import (
    AdbError,
    AdbServerError,
    BotError,
    CommandFailed,
    DeviceNotFound,
    DeviceOffline,
    DeviceUnauthorized,
)
from cocbot.geometry import Size
from cocbot.proc import CommandResult, Runner, run_command

_WM_SIZE_RE = re.compile(r"(Override|Physical) size:\s*(\d+)x(\d+)")
_SERIAL_RE = re.compile(r"emulator-\d{4,5}|127\.0\.0\.1:\d{4,5}")
_ADDRESS_RE = re.compile(r"127\.0\.0\.1:\d{4,5}")
_PROP_RE = re.compile(r"[A-Za-z0-9_.-]+")
ADB_DEBUG_HINT = (
    "check that ADB debugging is enabled in the instance "
    "(LDPlayer Settings > Other settings > ADB debugging: Open local connection)"
)
_DEVICES_HEADER = "List of devices attached"
_SERVER_FAILURES = (
    "cannot connect to daemon",
    "daemon not running",
    "failed to start daemon",
    "protocol fault",
    "connection reset",
)


@dataclass(frozen=True)
class AdbDeviceEntry:
    serial: str
    state: str


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace").replace("\r\n", "\n")


def parse_devices(raw: bytes) -> list[AdbDeviceEntry]:
    """Parse ``adb devices``. Daemon start-up noise and blank lines are ignored."""
    entries: list[AdbDeviceEntry] = []
    for line in _decode(raw).splitlines():
        line = line.strip()
        if not line or line.startswith("*") or line.startswith(_DEVICES_HEADER):
            continue
        parts = line.split()
        if len(parts) == 2:
            entries.append(AdbDeviceEntry(serial=parts[0], state=parts[1]))
    return entries


def parse_wm_size(text: str) -> Size:
    """Parse ``wm size`` output; an override size wins over the physical size."""
    found = {kind: (int(w), int(h)) for kind, w, h in _WM_SIZE_RE.findall(text)}
    for kind in ("Override", "Physical"):
        if kind in found:
            return Size(*found[kind])
    raise AdbError(f"unexpected 'wm size' output: {text.strip()[:200]!r}")


def classify_failure(result: CommandResult) -> BotError:
    """Turn a failed adb command into the most specific error class."""
    text = (result.stderr + b"\n" + result.stdout).decode("utf-8", errors="replace").lower()
    detail = " ".join(text.split())[:300]
    if "unauthorized" in text:
        return DeviceUnauthorized(f"adb device is unauthorized: {detail}")
    if "device offline" in text or "error: closed" in text:
        return DeviceOffline(f"adb device is offline: {detail}")
    if ("not found" in text and "device" in text) or "no devices/emulators found" in text:
        return DeviceNotFound(f"adb device not found: {detail}")
    if any(marker in text for marker in _SERVER_FAILURES):
        return AdbServerError(f"adb server problem: {detail}")
    return CommandFailed(result.argv, result.returncode, result.stderr or result.stdout)


class Adb:
    def __init__(
        self,
        exe: Path,
        runner: Runner = run_command,
        timeout_s: float = 15,
        serial: str | None = None,
    ) -> None:
        if serial is not None and not _SERIAL_RE.fullmatch(serial):
            raise ValueError(f"invalid adb serial: {serial!r}")
        self._exe = str(exe)
        self._runner = runner
        self._timeout_s = timeout_s
        self.serial = serial

    def with_serial(self, serial: str) -> "Adb":
        """Return a copy of this client that is bound to ``serial``."""
        return Adb(Path(self._exe), self._runner, self._timeout_s, serial)

    def _run(self, args: list[str], timeout_s: float | None = None) -> CommandResult:
        timeout = self._timeout_s if timeout_s is None else timeout_s
        result = self._runner([self._exe, *args], timeout)
        if result.returncode != 0:
            raise classify_failure(result)
        return result

    def _device_args(self, *args: str) -> list[str]:
        if self.serial is None:
            raise ValueError("this adb client is not bound to a serial; use with_serial()")
        return ["-s", self.serial, *args]

    def version(self) -> str:
        """Return the first line of ``adb version``."""
        lines = _decode(self._run(["version"]).stdout).strip().splitlines()
        if not lines:
            raise AdbError("'adb version' printed nothing")
        return lines[0].strip()

    def devices(self) -> list[AdbDeviceEntry]:
        return parse_devices(self._run(["devices"]).stdout)

    def connect(self, address: str) -> None:
        """Run ``adb connect`` for a local emulator port. Judged by the printed text."""
        if not _ADDRESS_RE.fullmatch(address):
            raise ValueError(f"invalid adb connect address: {address!r}")
        result = self._runner([self._exe, "connect", address], self._timeout_s)
        text = _decode(result.stdout + b"\n" + result.stderr).strip()
        if "connected to" in text:  # also covers "already connected to"
            return
        if result.returncode != 0:
            error = classify_failure(result)
            if isinstance(error, AdbError):
                raise error
        raise DeviceNotFound(f"adb connect {address} failed: {' '.join(text.split())[:300]}")

    def shell(self, *args: str, timeout_s: float | None = None) -> str:
        """Run a shell command on the device and return its text output."""
        return _decode(self._run(self._device_args("shell", *args), timeout_s).stdout)

    def shell_streams(self, *args: str, timeout_s: float | None = None) -> tuple[str, str]:
        """Like ``shell`` but return ``(stdout, stderr)``.

        Some Android tools (``am start``) report errors on stderr with exit code 0.
        """
        result = self._run(self._device_args("shell", *args), timeout_s)
        return _decode(result.stdout), _decode(result.stderr)

    def exec_out(self, *args: str, timeout_s: float | None = None) -> bytes:
        """Run a command on the device and return its raw, untouched stdout bytes."""
        return self._run(self._device_args("exec-out", *args), timeout_s).stdout

    def getprop(self, key: str) -> str:
        if not _PROP_RE.fullmatch(key):
            raise ValueError(f"invalid property name: {key!r}")
        return self.shell("getprop", key).strip()

    def wm_size(self) -> Size:
        return parse_wm_size(self.shell("wm", "size"))
