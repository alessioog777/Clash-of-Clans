from dataclasses import replace

import pytest
from fakes import REAL_LIST2_LINE, FakeClock, list2_line

from cocbot.device import AdbDevice
from cocbot.emulator import EmulatorSession, build_session
from cocbot.errors import (
    CommandFailed,
    CommandTimeout,
    DeviceNotFound,
    DeviceOffline,
    DeviceUnauthorized,
    EmulatorBootTimeout,
    EmulatorError,
    InstanceNotFound,
    InstanceNotRunning,
    WrongResolutionError,
)
from cocbot.geometry import Size

DEVICES_HEADER = b"List of devices attached\r\n"
STOPPED = REAL_LIST2_LINE + list2_line(1, "CocBot")
STARTING = REAL_LIST2_LINE + list2_line(1, "CocBot", running=True)
BOOTED = REAL_LIST2_LINE + list2_line(1, "CocBot", booted=True)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def ld(config) -> str:
    return str(config.emulator.ldconsole_path)


@pytest.fixture
def adb(config) -> str:
    return str(config.emulator.adb_path)


@pytest.fixture
def session(config, runner, clock) -> EmulatorSession:
    return build_session(config, runner, sleep=clock.sleep, clock=clock)


def devices(*entries: tuple[str, str]) -> bytes:
    return DEVICES_HEADER + b"".join(f"{s}\t{state}\r\n".encode() for s, state in entries)


def mutating_calls(runner, ld: str) -> list[tuple[str, ...]]:
    return [call for call in runner.calls if call[0] == ld and call[1] != "list2"]


def script_ready_device(runner, adb: str, serial: str, wm: bytes = b"Physical size: 1280x720\r\n"):
    runner.script([adb, "-s", serial, "shell", "getprop", "sys.boot_completed"], stdout=b"1\r\n")
    runner.script([adb, "-s", serial, "shell", "wm", "size"], stdout=wm)


def test_connect_resolves_the_emulator_serial_from_the_index(session, runner, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "device")))
    script_ready_device(runner, adb, "emulator-5556")
    device = session.connect()
    assert isinstance(device, AdbDevice)
    assert device.serial == "emulator-5556"
    assert device.size == Size(1280, 720)
    assert session.serial == "emulator-5556"
    assert mutating_calls(runner, ld) == []
    assert runner.count(adb, "connect") == 0


def test_connect_ignores_the_serial_of_the_other_instance(session, runner, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED)
    listing = devices(("emulator-5554", "device"), ("127.0.0.1:5557", "device"))
    runner.script([adb, "devices"], stdout=listing)
    script_ready_device(runner, adb, "127.0.0.1:5557")
    assert session.connect().serial == "127.0.0.1:5557"


def test_connect_falls_back_to_adb_connect(session, runner, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=devices(("emulator-5554", "device")))
    runner.script([adb, "connect", "127.0.0.1:5557"], stdout=b"connected to 127.0.0.1:5557\r\n")
    runner.script([adb, "devices"], stdout=devices(("127.0.0.1:5557", "device")))
    script_ready_device(runner, adb, "127.0.0.1:5557")
    assert session.connect().serial == "127.0.0.1:5557"
    assert runner.calls[:4] == [
        (ld, "list2"),
        (adb, "devices"),
        (adb, "connect", "127.0.0.1:5557"),
        (adb, "devices"),
    ]


def test_connect_reports_what_adb_listed_when_nothing_matches(session, runner, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=devices(("emulator-5554", "device")), repeat=True)
    runner.script([adb, "connect", "127.0.0.1:5557"], stdout=b"connected to 127.0.0.1:5557\r\n")
    with pytest.raises(DeviceNotFound, match=r"emulator-5554 \(device\)"):
        session.connect()


REFUSED = b"cannot connect to 127.0.0.1:5557: connection refused (10061)\r\n"


@pytest.mark.parametrize(
    ("state", "error"), [("offline", DeviceOffline), ("unauthorized", DeviceUnauthorized)]
)
@pytest.mark.parametrize("connect_output", [REFUSED, b"connected to 127.0.0.1:5557\r\n"])
def test_candidate_still_in_a_bad_state_after_adb_connect_raises_the_matching_error(
    session, runner, ld, adb, state, error, connect_output
):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", state)), repeat=True)
    runner.script([adb, "connect", "127.0.0.1:5557"], stdout=connect_output)
    with pytest.raises(error, match=f"emulator-5556 is {state}") as info:
        session.connect()
    assert ("10061" in str(info.value)) is (connect_output is REFUSED)
    assert runner.count(adb, "connect") == 1
    assert runner.count(adb, "devices") == 2


@pytest.mark.parametrize("state", ["offline", "unauthorized"])
def test_bad_emulator_entry_falls_back_to_the_tcp_serial(session, runner, ld, adb, state):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", state)))
    runner.script([adb, "connect", "127.0.0.1:5557"], stdout=b"connected to 127.0.0.1:5557\r\n")
    listing = devices(("emulator-5556", state), ("127.0.0.1:5557", "device"))
    runner.script([adb, "devices"], stdout=listing)
    script_ready_device(runner, adb, "127.0.0.1:5557")
    assert session.connect().serial == "127.0.0.1:5557"


def test_emulator_serial_that_comes_online_during_adb_connect_is_used(session, runner, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "offline")))
    runner.script([adb, "connect", "127.0.0.1:5557"], stdout=REFUSED)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "device")))
    script_ready_device(runner, adb, "emulator-5556")
    assert session.connect().serial == "emulator-5556"


def test_refused_adb_connect_is_part_of_the_not_found_message(session, runner, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=DEVICES_HEADER, repeat=True)
    runner.script([adb, "connect", "127.0.0.1:5557"], stdout=REFUSED)
    with pytest.raises(DeviceNotFound, match="lists: nothing.*10061"):
        session.connect()


def test_config_serial_overrides_the_lookup(config, runner, clock, ld, adb):
    config = replace(config, emulator=replace(config.emulator, adb_serial="127.0.0.1:5999"))
    session = build_session(config, runner, sleep=clock.sleep, clock=clock)
    runner.script([ld, "list2"], stdout=BOOTED)
    script_ready_device(runner, adb, "127.0.0.1:5999")
    assert session.connect().serial == "127.0.0.1:5999"
    assert runner.count(adb, "devices") == 0


@pytest.mark.parametrize("listing", [STOPPED, STARTING])
def test_connect_never_launches_a_stopped_instance(session, runner, ld, listing):
    runner.script([ld, "list2"], stdout=listing)
    with pytest.raises(InstanceNotRunning, match="cocbot start"):
        session.connect()
    assert runner.calls == [(ld, "list2")]


def test_connect_requires_boot_completed(session, runner, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "device")))
    runner.script(
        [adb, "-s", "emulator-5556", "shell", "getprop", "sys.boot_completed"], stdout=b"\r\n"
    )
    with pytest.raises(InstanceNotRunning):
        session.connect()


def test_connect_rejects_a_device_with_another_screen_size(session, runner, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "device")))
    script_ready_device(runner, adb, "emulator-5556", wm=b"Physical size: 1080x2272\r\n")
    with pytest.raises(WrongResolutionError) as info:
        session.connect()
    assert info.value.expected == Size(1280, 720)
    assert info.value.actual == Size(1080, 2272)


def test_connect_accepts_the_size_in_either_orientation(session, runner, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "device")))
    script_ready_device(runner, adb, "emulator-5556", wm=b"Physical size: 720x1280\r\n")
    assert session.connect().size == Size(1280, 720)


WRONG_DPI = REAL_LIST2_LINE + list2_line(1, "CocBot", booted=True, dpi=320)


@pytest.mark.parametrize(
    ("method", "listing", "error"),
    [
        ("connect", REAL_LIST2_LINE, InstanceNotFound),
        ("start", REAL_LIST2_LINE, InstanceNotFound),
        ("stop", REAL_LIST2_LINE, InstanceNotFound),
        ("connect", WRONG_DPI, WrongResolutionError),
        ("start", WRONG_DPI, WrongResolutionError),
    ],
)
def test_missing_or_misconfigured_instance_is_never_touched(
    session, runner, ld, listing, error, method
):
    runner.script([ld, "list2"], stdout=listing, repeat=True)
    with pytest.raises(error):
        getattr(session, method)()
    assert runner.calls == [(ld, "list2")]


def test_stop_works_when_the_running_instance_has_the_wrong_resolution(session, runner, clock, ld):
    wrong = REAL_LIST2_LINE + list2_line(1, "CocBot", booted=True, width=1920, height=1080)
    runner.script([ld, "list2"], stdout=wrong)
    runner.script([ld, "quit", "--name", "CocBot"])
    runner.script([ld, "list2"], stdout=REAL_LIST2_LINE + list2_line(1, "CocBot", width=1920))
    session.stop()
    assert mutating_calls(runner, ld) == [(ld, "quit", "--name", "CocBot")]


def test_start_launches_once_and_waits_for_boot(session, runner, clock, ld, adb):
    runner.script([ld, "list2"], stdout=STOPPED)  # start(): initial check
    runner.script([ld, "list2"], stdout=STOPPED)  # launch(): guard on a fresh list
    runner.script([ld, "launch", "--name", "CocBot"])
    runner.script([ld, "list2"], stdout=STOPPED)
    runner.script([ld, "list2"], stdout=STARTING)
    runner.script([ld, "list2"], stdout=BOOTED, repeat=True)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "device")), repeat=True)
    getprop = [adb, "-s", "emulator-5556", "shell", "getprop", "sys.boot_completed"]
    runner.script(getprop, stdout=b"\r\n")
    runner.script(getprop, stdout=b"1\r\n")

    inst = session.start()

    assert inst.name == "CocBot"
    assert inst.is_booted
    assert session.serial == "emulator-5556"
    assert mutating_calls(runner, ld) == [(ld, "launch", "--name", "CocBot")]
    assert runner.calls[:3] == [(ld, "list2"), (ld, "list2"), (ld, "launch", "--name", "CocBot")]
    assert runner.count(*getprop) == 2
    assert clock.sleeps == [2, 2, 2]


def test_start_keeps_polling_through_adb_errors(session, runner, clock, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED, repeat=True)
    runner.script([adb, "devices"], returncode=1, stderr=b"cannot connect to daemon")
    # Second poll: offline before and after a refused 'adb connect'.
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "offline")))
    runner.script([adb, "connect", "127.0.0.1:5557"], stdout=REFUSED)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "offline")))
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "device")))
    runner.script(
        [adb, "-s", "emulator-5556", "shell", "getprop", "sys.boot_completed"], stdout=b"1\n"
    )
    session.start()
    assert clock.sleeps == [2, 2]
    assert runner.count(adb, "connect") == 1
    assert mutating_calls(runner, ld) == []


GETPROP_ARGS = ("shell", "getprop", "sys.boot_completed")


@pytest.mark.parametrize(
    "stderr", [b"error: device still authorizing\r\n", b"", b"error: device offline\r\n"]
)
def test_start_keeps_polling_through_any_failed_adb_command(
    session, runner, clock, ld, adb, stderr
):
    runner.script([ld, "list2"], stdout=BOOTED, repeat=True)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "device")), repeat=True)
    getprop = [adb, "-s", "emulator-5556", *GETPROP_ARGS]
    runner.script(getprop, returncode=1, stderr=stderr)
    runner.script(getprop, stdout=b"1\r\n")
    session.start()
    assert clock.sleeps == [2]
    assert session.serial == "emulator-5556"


@pytest.mark.parametrize("hanging", ["devices", "getprop"])
def test_start_keeps_polling_through_adb_timeouts(session, runner, clock, ld, adb, hanging):
    getprop = [adb, "-s", "emulator-5556", *GETPROP_ARGS]
    argv = [adb, "devices"] if hanging == "devices" else getprop
    runner.script([ld, "list2"], stdout=BOOTED, repeat=True)
    runner.script(argv, raises=CommandTimeout(argv, 15))
    if hanging == "getprop":
        runner.script([adb, "devices"], stdout=devices(("emulator-5556", "device")))
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "device")))
    runner.script(getprop, stdout=b"1\r\n")
    session.start()
    assert clock.sleeps == [2]


def test_start_keeps_polling_through_a_slow_list2(session, runner, clock, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED)  # initial check
    runner.script([ld, "list2"], raises=CommandTimeout([ld, "list2"], 15))
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "device")))
    runner.script([adb, "-s", "emulator-5556", *GETPROP_ARGS], stdout=b"1\r\n")
    session.start()
    assert clock.sleeps == [2]


def test_start_does_not_retry_a_failed_list2(session, runner, clock, ld):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([ld, "list2"], returncode=1, stderr=b"boom")
    with pytest.raises(CommandFailed, match="boom"):
        session.start()
    assert clock.sleeps == []


def test_boot_timeout_names_the_adb_problem_when_android_is_up(session, runner, clock, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED, repeat=True)
    runner.script([adb, "devices"], stdout=DEVICES_HEADER, repeat=True)
    runner.script([adb, "connect", "127.0.0.1:5557"], stdout=REFUSED, repeat=True)
    with pytest.raises(EmulatorBootTimeout) as info:
        session.start()
    message = str(info.value)
    assert "within 180 s" in message
    assert "10061" in message
    assert "ADB debugging" in message
    assert clock.now == 180


def test_boot_timeout_names_a_list2_that_kept_timing_out(session, runner, clock, ld):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([ld, "list2"], raises=CommandTimeout([ld, "list2"], 15), repeat=True)
    with pytest.raises(EmulatorBootTimeout, match="last error: command timed out"):
        session.start()


def test_start_on_a_booted_instance_does_not_launch(session, runner, clock, ld, adb):
    runner.script([ld, "list2"], stdout=BOOTED, repeat=True)
    runner.script([adb, "devices"], stdout=devices(("emulator-5556", "device")))
    runner.script(
        [adb, "-s", "emulator-5556", "shell", "getprop", "sys.boot_completed"], stdout=b"1\r\n"
    )
    session.start()
    assert mutating_calls(runner, ld) == []
    assert clock.sleeps == []


def test_start_times_out_when_the_instance_never_boots(session, runner, clock, ld):
    runner.script([ld, "list2"], stdout=STOPPED)
    runner.script([ld, "list2"], stdout=STOPPED)
    runner.script([ld, "launch", "--name", "CocBot"])
    runner.script([ld, "list2"], stdout=STARTING, repeat=True)
    with pytest.raises(EmulatorBootTimeout, match="180") as info:
        session.start()
    assert "ADB debugging" not in str(info.value)  # Android itself never came up
    assert mutating_calls(runner, ld) == [(ld, "launch", "--name", "CocBot")]
    assert clock.now == 180
    assert set(clock.sleeps) == {2}


def test_stop_quits_and_polls_until_the_process_is_gone(session, runner, clock, ld):
    runner.script([ld, "list2"], stdout=BOOTED)  # quit(): guard on a fresh list
    runner.script([ld, "quit", "--name", "CocBot"])
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([ld, "list2"], stdout=STARTING)
    runner.script([ld, "list2"], stdout=STOPPED)
    session.stop()
    assert mutating_calls(runner, ld) == [(ld, "quit", "--name", "CocBot")]
    assert runner.calls[:2] == [(ld, "list2"), (ld, "quit", "--name", "CocBot")]
    assert runner.count(ld, "list2") == 4
    assert clock.sleeps == [2, 2]
    assert session.serial is None


def test_stop_gives_up_after_sixty_seconds(session, runner, clock, ld):
    runner.script([ld, "list2"], stdout=BOOTED, repeat=True)
    runner.script([ld, "quit", "--name", "CocBot"])
    with pytest.raises(EmulatorError, match="still running"):
        session.stop()
    assert clock.now == 60
    assert mutating_calls(runner, ld) == [(ld, "quit", "--name", "CocBot")]
