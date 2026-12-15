"""Starting, stopping and connecting to the dedicated emulator instance."""

import logging
import time
from collections.abc import Callable, Sequence

from cocbot.adb import ADB_DEBUG_HINT, Adb, AdbDeviceEntry
from cocbot.config import Config
from cocbot.device import AdbDevice
from cocbot.errors import (
    AdbError,
    BotError,
    CommandFailed,
    CommandTimeout,
    DeviceNotFound,
    DeviceOffline,
    DeviceUnauthorized,
    EmulatorBootTimeout,
    EmulatorError,
    InstanceNotRunning,
    WrongResolutionError,
)
from cocbot.geometry import Size
from cocbot.ldconsole import Instance, LdConsole, serial_candidates
from cocbot.proc import Runner, run_command

log = logging.getLogger(__name__)

STOP_TIMEOUT_S = 60.0
START_HINT = "run: cocbot start"


def _ready_serial(entries: Sequence[AdbDeviceEntry], candidates: Sequence[str]) -> str | None:
    """Return the first candidate that adb lists as ``device``."""
    states = {entry.serial: entry.state for entry in entries}
    for serial in candidates:
        if states.get(serial) == "device":
            return serial
    return None


class EmulatorSession:
    def __init__(
        self,
        config: Config,
        ldconsole: LdConsole,
        adb: Adb,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._ld = ldconsole
        self._adb = adb
        self._sleep = sleep
        self._clock = clock
        # adb serial found by the last successful start() or connect().
        self.serial: str | None = None

    def resolve_serial(self, inst: Instance) -> str:
        """Find the adb serial of ``inst``. A serial set in the configuration wins."""
        configured = self._config.emulator.adb_serial
        if configured:
            return configured
        emulator_serial, tcp_serial = serial_candidates(inst.index)
        candidates = (emulator_serial, tcp_serial)
        found = _ready_serial(self._adb.devices(), candidates)
        if found is not None:
            return found
        # An "emulator-<port>" entry that is offline or missing is common with LDPlayer
        # (boot, stale entry after a restart); the TCP connection is the way out of it.
        refused = ""
        try:
            self._adb.connect(tcp_serial)
        except DeviceNotFound as exc:
            refused = f"; {exc}"
        entries = self._adb.devices()
        found = _ready_serial(entries, candidates)
        if found is not None:
            return found
        states = {entry.serial: entry.state for entry in entries}
        for state, error in (("unauthorized", DeviceUnauthorized), ("offline", DeviceOffline)):
            for serial in candidates:
                if states.get(serial) == state:
                    raise error(f"adb device {serial} is {state}{refused}")
        listed = ", ".join(f"{e.serial} ({e.state})" for e in entries) or "nothing"
        raise DeviceNotFound(
            f"neither {emulator_serial} nor {tcp_serial} is ready; "
            f"adb devices lists: {listed}{refused}"
        )

    def _booted_serial(self, inst: Instance) -> str | None:
        serial = self.resolve_serial(inst)
        if self._adb.with_serial(serial).getprop("sys.boot_completed") == "1":
            return serial
        return None

    def start(self) -> Instance:
        """Launch the dedicated instance if it is stopped and wait until Android is up.

        Everything that can be a "not ready yet" symptom is polled until the deadline: a
        slow ``list2`` and any adb failure or timeout. Only a missing, ambiguous, protected
        or wrongly sized instance and a missing tool end the wait at once.
        """
        timeouts = self._config.timeouts
        inst = self._ld.find_own()
        self._ld.check_resolution(inst)
        if not inst.is_running:
            self._ld.launch()
        name = inst.name
        deadline = self._clock() + timeouts.boot_s
        while True:
            list_error: BotError | None = None
            adb_error: BotError | None = None
            try:
                inst = self._ld.find_own()
            except CommandTimeout as exc:
                list_error = exc
                log.debug("ldconsole list2 was too slow: %s", exc)
            else:
                if inst.is_booted:
                    try:
                        serial = self._booted_serial(inst)
                    except (AdbError, CommandFailed, CommandTimeout) as exc:
                        adb_error = exc
                        log.debug("instance not reachable over adb yet: %s", exc)
                    else:
                        if serial is not None:
                            self.serial = serial
                            return inst
            if self._clock() >= deadline:
                message = f"instance {name!r} did not finish booting within {timeouts.boot_s:g} s"
                if adb_error is not None:
                    message += (
                        f"; LDPlayer reports Android as started but adb cannot use it: "
                        f"{adb_error}; {ADB_DEBUG_HINT}"
                    )
                elif list_error is not None:
                    message += f"; last error: {list_error}"
                raise EmulatorBootTimeout(message)
            self._sleep(timeouts.poll_interval_s)

    def stop(self) -> None:
        """Quit the dedicated instance and wait until its process is gone."""
        self._ld.quit()
        deadline = self._clock() + STOP_TIMEOUT_S
        while True:
            inst = self._ld.find_own()
            if not inst.is_running:
                self.serial = None
                return
            if self._clock() >= deadline:
                raise EmulatorError(
                    f"instance {inst.name!r} is still running {STOP_TIMEOUT_S:g} s after quit"
                )
            self._sleep(self._config.timeouts.poll_interval_s)

    def connect(self) -> AdbDevice:
        """Return a ready device for the running instance. Never launches anything."""
        config = self._config
        inst = self._ld.find_own()
        self._ld.check_resolution(inst)
        if not inst.is_booted:
            raise InstanceNotRunning(f"instance {inst.name!r} is not running; {START_HINT}")
        serial = self.resolve_serial(inst)
        adb = self._adb.with_serial(serial)
        if adb.getprop("sys.boot_completed") != "1":
            raise InstanceNotRunning(f"instance {inst.name!r} has not finished booting")
        expected = config.size
        actual = adb.wm_size()
        # The device may report its panel in portrait; a different instance has another size.
        if actual not in (expected, Size(expected.height, expected.width)):
            raise WrongResolutionError(
                expected, actual, f"'wm size' of {serial}; is this the right instance?"
            )
        self.serial = serial
        return AdbDevice(
            adb,
            expected,
            screenshot_timeout_s=config.timeouts.screenshot_s,
            screenshot_retries=config.capture.screenshot_retries,
            retry_backoff_s=config.capture.retry_backoff_s,
            sleep=self._sleep,
        )


def build_session(
    config: Config,
    runner: Runner = run_command,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> EmulatorSession:
    timeout_s = config.timeouts.command_s
    return EmulatorSession(
        config,
        LdConsole(config.emulator, runner, timeout_s),
        Adb(config.emulator.adb_path, runner, timeout_s),
        sleep=sleep,
        clock=clock,
    )
