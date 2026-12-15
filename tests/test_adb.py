from pathlib import Path

import pytest

from cocbot.adb import Adb, AdbDeviceEntry, classify_failure, parse_devices, parse_wm_size
from cocbot.errors import (
    AdbError,
    AdbServerError,
    CommandFailed,
    DeviceNotFound,
    DeviceOffline,
    DeviceUnauthorized,
)
from cocbot.geometry import Size
from cocbot.proc import CommandResult

EXE = str(Path("C:/fake/adb.exe"))
SERIAL = "emulator-5556"


@pytest.fixture
def adb(runner):
    return Adb(Path(EXE), runner, 15)


@pytest.fixture
def bound(adb):
    return adb.with_serial(SERIAL)


def failed(stderr: bytes = b"", stdout: bytes = b"") -> CommandResult:
    return CommandResult((EXE, "-s", SERIAL, "shell", "true"), 1, stdout, stderr, 0.1)


def test_parse_devices_with_header_noise_and_all_states():
    raw = (
        b"* daemon not running; starting now at tcp:5037\r\n"
        b"* daemon started successfully\r\n"
        b"List of devices attached\r\n"
        b"emulator-5554\tdevice\r\n"
        b"emulator-5556\toffline\r\n"
        b"127.0.0.1:5559\tunauthorized\r\n"
        b"\r\n"
    )
    assert parse_devices(raw) == [
        AdbDeviceEntry("emulator-5554", "device"),
        AdbDeviceEntry("emulator-5556", "offline"),
        AdbDeviceEntry("127.0.0.1:5559", "unauthorized"),
    ]


def test_parse_devices_empty_list():
    assert parse_devices(b"List of devices attached\n\n") == []
    assert parse_devices(b"") == []


def test_parse_wm_size_physical_only():
    assert parse_wm_size("Physical size: 1280x720\n") == Size(1280, 720)


def test_parse_wm_size_prefers_override():
    text = "Physical size: 1080x2272\nOverride size: 1280x720\n"
    assert parse_wm_size(text) == Size(1280, 720)


@pytest.mark.parametrize("text", ["", "garbage", "Physical size: axb", "error: closed"])
def test_parse_wm_size_garbage(text):
    with pytest.raises(AdbError):
        parse_wm_size(text)


@pytest.mark.parametrize(
    ("stderr", "expected"),
    [
        (
            b"error: device unauthorized.\nThis adb server's $ADB_VENDOR_KEYS is not set",
            DeviceUnauthorized,
        ),
        (b"error: device offline", DeviceOffline),
        (b"error: closed", DeviceOffline),
        (b"error: device 'emulator-5556' not found", DeviceNotFound),
        (b"adb.exe: device 'emulator-5556' not found", DeviceNotFound),
        (b"error: no devices/emulators found", DeviceNotFound),
        (b"error: cannot connect to daemon at tcp:5037", AdbServerError),
        (b"* daemon not running; starting now at tcp:5037", AdbServerError),
        (b"* failed to start daemon", AdbServerError),
        (b"error: protocol fault (couldn't read status): connection reset", AdbServerError),
        (b"error: Connection reset by peer", AdbServerError),
        (b"/system/bin/sh: wm: inaccessible or not found", CommandFailed),
        (b"something else entirely", CommandFailed),
        (b"", CommandFailed),
    ],
)
def test_classify_failure(stderr, expected):
    assert type(classify_failure(failed(stderr))) is expected


def test_classify_failure_also_reads_stdout():
    assert type(classify_failure(failed(stdout=b"error: device offline\n"))) is DeviceOffline


def test_classified_errors_carry_the_transient_flag():
    assert classify_failure(failed(b"error: device offline")).transient is True
    assert classify_failure(failed(b"error: no devices/emulators found")).transient is True
    assert classify_failure(failed(b"cannot connect to daemon")).transient is True
    assert classify_failure(failed(b"device unauthorized")).transient is False
    assert classify_failure(failed(b"other")).transient is False


def test_version_returns_the_first_line(adb, runner):
    runner.script(
        [EXE, "version"],
        stdout=b"Android Debug Bridge version 1.0.41\r\nVersion 34.0.4-10411341\r\n",
    )
    assert adb.version() == "Android Debug Bridge version 1.0.41"
    assert runner.calls == [(EXE, "version")]


def test_devices_argv(adb, runner):
    runner.script([EXE, "devices"], stdout=b"List of devices attached\nemulator-5556\tdevice\n")
    assert adb.devices() == [AdbDeviceEntry(SERIAL, "device")]
    assert runner.calls == [(EXE, "devices")]


def test_every_serial_bound_command_starts_with_dash_s_serial(bound, runner):
    prefix = (EXE, "-s", SERIAL)
    runner.script([*prefix, "shell", "input", "tap", "10", "20"])
    runner.script([*prefix, "exec-out", "screencap", "-p"], stdout=b"\x89PNG\r\n")
    runner.script([*prefix, "shell", "getprop", "sys.boot_completed"], stdout=b"1\r\n")
    runner.script([*prefix, "shell", "wm", "size"], stdout=b"Physical size: 1280x720\r\n")
    assert bound.shell("input", "tap", "10", "20") == ""
    assert bound.exec_out("screencap", "-p") == b"\x89PNG\r\n"
    assert bound.getprop("sys.boot_completed") == "1"
    assert bound.wm_size() == Size(1280, 720)
    assert len(runner.calls) == 4
    assert all(call[:3] == prefix for call in runner.calls)


def test_shell_normalises_crlf_and_exec_out_does_not(bound, runner):
    runner.script([EXE, "-s", SERIAL, "shell", "echo"], stdout=b"a\r\nb\r\n")
    runner.script([EXE, "-s", SERIAL, "exec-out", "echo"], stdout=b"a\r\nb\r\n")
    assert bound.shell("echo") == "a\nb\n"
    assert bound.exec_out("echo") == b"a\r\nb\r\n"


def test_shell_streams_returns_both_streams_decoded(bound, runner):
    argv = [EXE, "-s", SERIAL, "shell", "am", "start", "pkg"]
    runner.script(argv, stdout=b"Starting: Intent\r\n", stderr=b"Warning: delivered\r\n")
    assert bound.shell_streams("am", "start", "pkg") == (
        "Starting: Intent\n",
        "Warning: delivered\n",
    )
    assert runner.calls == [tuple(argv)]


def test_shell_streams_raises_on_a_non_zero_exit_code(bound, runner):
    argv = [EXE, "-s", SERIAL, "shell", "monkey"]
    runner.script(argv, stderr=b"/system/bin/sh: monkey: inaccessible or not found", returncode=127)
    with pytest.raises(CommandFailed) as info:
        bound.shell_streams("monkey")
    assert info.value.returncode == 127
    runner.script(argv, stderr=b"adb.exe: device 'emulator-5556' not found", returncode=1)
    with pytest.raises(DeviceNotFound):
        bound.shell_streams("monkey")


def test_arguments_stay_separate_argv_items(bound, runner):
    argv = [EXE, "-s", SERIAL, "shell", "pm", "list", "packages", "a b;c"]
    runner.script(argv)
    bound.shell("pm", "list", "packages", "a b;c")
    assert runner.calls == [tuple(argv)]


def test_timeout_override_is_passed_to_the_runner(bound, runner):
    runner.script([EXE, "-s", SERIAL, "exec-out", "screencap", "-p"], repeat=True)
    bound.exec_out("screencap", "-p")
    bound.exec_out("screencap", "-p", timeout_s=20)
    assert runner.timeouts == [15, 20]


def test_failed_device_command_is_classified(bound, runner):
    runner.script(
        [EXE, "-s", SERIAL, "shell", "wm", "size"], returncode=1, stderr=b"error: device offline"
    )
    with pytest.raises(DeviceOffline):
        bound.wm_size()


@pytest.mark.parametrize(
    "stdout", [b"connected to 127.0.0.1:5557\r\n", b"already connected to 127.0.0.1:5557\r\n"]
)
def test_connect_success(adb, runner, stdout):
    runner.script([EXE, "connect", "127.0.0.1:5557"], stdout=stdout)
    adb.connect("127.0.0.1:5557")
    assert runner.calls == [(EXE, "connect", "127.0.0.1:5557")]


@pytest.mark.parametrize(
    "stdout",
    [
        b"cannot connect to 127.0.0.1:5557: No connection could be made (10061)\r\n",
        b"failed to connect to '127.0.0.1:5557': Connection refused\r\n",
        b"",
    ],
)
def test_connect_failure_is_judged_by_the_text_not_the_exit_code(adb, runner, stdout):
    runner.script([EXE, "connect", "127.0.0.1:5557"], stdout=stdout, returncode=0)
    with pytest.raises(DeviceNotFound):
        adb.connect("127.0.0.1:5557")


@pytest.mark.parametrize("address", ["192.168.1.5:5555", "emulator-5554", "127.0.0.1", ""])
def test_connect_only_accepts_local_emulator_ports(adb, runner, address):
    with pytest.raises(ValueError):
        adb.connect(address)
    assert runner.calls == []


def test_serial_less_client_refuses_device_commands(adb, runner):
    for call in (
        lambda: adb.shell("wm", "size"),
        lambda: adb.exec_out("screencap", "-p"),
        lambda: adb.getprop("sys.boot_completed"),
        adb.wm_size,
    ):
        with pytest.raises(ValueError):
            call()
    assert runner.calls == []


def test_invalid_serial_and_property_names_are_rejected(adb, bound, runner):
    with pytest.raises(ValueError):
        adb.with_serial("emulator-5556 -e")
    with pytest.raises(ValueError):
        bound.getprop("sys.boot;reboot")
    assert runner.calls == []


def test_with_serial_returns_a_new_bound_client(adb):
    bound = adb.with_serial("127.0.0.1:5557")
    assert bound.serial == "127.0.0.1:5557"
    assert adb.serial is None
