from dataclasses import replace

import pytest
from fakes import REAL_LIST2_LINE, list2_line

from cocbot.errors import (
    CommandFailed,
    EmulatorError,
    InstanceNotFound,
    MalformedToolOutput,
    ProtectedInstanceError,
    WrongResolutionError,
)
from cocbot.ldconsole import Instance, LdConsole, parse_list2, serial_candidates

USAGE_TEXT = (
    b"dnplayer Command Line Management Interface\r\n"
    b"Usage:\r\n"
    b"  ldconsole <command> [--name mnq_name | --index mnq_idx]\r\n"
)


@pytest.fixture
def ld(config, runner):
    return LdConsole(config.emulator, runner, 15)


@pytest.fixture
def exe(config):
    return str(config.emulator.ldconsole_path)


def test_real_line_parses():
    assert parse_list2(REAL_LIST2_LINE) == [
        Instance(
            index=0,
            name="LDPlayer",
            top_hwnd=0,
            bind_hwnd=0,
            android_started=False,
            pid=-1,
            vbox_pid=-1,
            width=1080,
            height=2272,
            dpi=420,
        )
    ]


def test_two_instances_with_one_running():
    raw = REAL_LIST2_LINE + b"1,CocBot,330156,1050128,1,9120,4484,1280,720,240\r\n"
    stopped, running = parse_list2(raw)
    assert (stopped.is_running, stopped.is_booted) == (False, False)
    assert running.index == 1
    assert running.name == "CocBot"
    assert (running.top_hwnd, running.bind_hwnd) == (330156, 1050128)
    assert (running.pid, running.vbox_pid) == (9120, 4484)
    assert (running.is_running, running.is_booted) == (True, True)


def test_running_but_android_not_started_is_not_booted():
    (inst,) = parse_list2(b"1,CocBot,330156,1050128,0,9120,4484,1280,720,240\n")
    assert inst.is_running is True
    assert inst.is_booted is False


def test_name_containing_commas():
    (inst,) = parse_list2(b"3,My,odd,name,0,0,0,-1,-1,1280,720,240\r\n")
    assert inst.name == "My,odd,name"
    assert (inst.index, inst.width, inst.height, inst.dpi) == (3, 1280, 720, 240)


def test_blank_lines_and_crlf_are_tolerated():
    raw = b"\r\n" + REAL_LIST2_LINE + b"\r\n   \r\n" + list2_line(1, "CocBot") + b"\n\n"
    assert [inst.name for inst in parse_list2(raw)] == ["LDPlayer", "CocBot"]


def test_empty_output_is_an_empty_list():
    assert parse_list2(b"") == []
    assert parse_list2(b"\r\n") == []


def test_non_utf8_name_falls_back_to_the_locale_encoding():
    (inst,) = parse_list2(b"2,Caf\xe9\xff,0,0,0,-1,-1,1280,720,240\r\n")
    assert inst.index == 2
    assert inst.name.startswith("Caf")


@pytest.mark.parametrize(
    "raw",
    [
        b"0,LDPlayer,0,0,0,-1,-1,1080,2272\r\n",
        b"0,LDPlayer,0,0,0,-1,-1,1080,tall,420\r\n",
        b"zero,LDPlayer,0,0,0,-1,-1,1080,2272,420\r\n",
        b"-1,LDPlayer,0,0,0,-1,-1,1080,2272,420\r\n",
        USAGE_TEXT,
    ],
)
def test_malformed_output_is_rejected_and_quoted(raw):
    with pytest.raises(MalformedToolOutput) as info:
        parse_list2(raw)
    first_line = raw.decode().splitlines()[0]
    assert first_line in str(info.value)


def test_serial_candidates():
    assert serial_candidates(0) == ("emulator-5554", "127.0.0.1:5555")
    assert serial_candidates(1) == ("emulator-5556", "127.0.0.1:5557")
    with pytest.raises(ValueError):
        serial_candidates(-1)
    with pytest.raises(ValueError):
        serial_candidates(True)


def test_list_instances_runs_list2(ld, runner, exe):
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE)
    assert [inst.name for inst in ld.list_instances()] == ["LDPlayer"]
    assert runner.calls == [(exe, "list2")]
    assert runner.timeouts == [15]


def test_list_instances_non_zero_exit(ld, runner, exe):
    runner.script([exe, "list2"], returncode=1, stderr=b"boom")
    with pytest.raises(CommandFailed, match="boom"):
        ld.list_instances()


def test_find_own_returns_the_dedicated_instance(ld, runner, exe):
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE + list2_line(1, "CocBot"))
    assert ld.find_own().index == 1


def test_find_own_missing_hints_at_the_creation_script(ld, runner, exe):
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE)
    with pytest.raises(InstanceNotFound, match=r"python scripts/create_instance\.py --yes"):
        ld.find_own()


def test_find_own_duplicate_name(ld, runner, exe):
    runner.script([exe, "list2"], stdout=list2_line(1, "CocBot") + list2_line(2, "CocBot"))
    with pytest.raises(EmulatorError, match="not unique") as info:
        ld.find_own()
    assert not isinstance(info.value, InstanceNotFound)


def test_find_own_is_case_sensitive_about_the_name(ld, runner, exe):
    runner.script([exe, "list2"], stdout=list2_line(1, "cocbot"))
    with pytest.raises(InstanceNotFound):
        ld.find_own()


def test_find_own_refuses_a_protected_name(config, runner):
    # The configuration loader rejects this already; LdConsole is the second guard.
    cfg = replace(config.emulator, instance_name="LDPlayer")
    with pytest.raises(ProtectedInstanceError):
        LdConsole(cfg, runner).find_own()
    cfg = replace(config.emulator, protected_instances=("LDPlayer", "COCBOT"))
    with pytest.raises(ProtectedInstanceError):
        LdConsole(cfg, runner).find_own()
    assert runner.calls == []


def test_check_resolution_accepts_the_configured_size(ld):
    (inst,) = parse_list2(list2_line(1, "CocBot"))
    ld.check_resolution(inst)


def test_check_resolution_rejects_other_sizes(ld):
    (inst,) = parse_list2(list2_line(1, "CocBot", width=1080, height=2272, dpi=420))
    with pytest.raises(WrongResolutionError) as info:
        ld.check_resolution(inst)
    message = str(info.value)
    assert "ldconsole modify --name CocBot --resolution 1280,720,240" in message
    assert info.value.expected == "1280,720,240"
    assert info.value.actual == "1080,2272,420"
    assert info.value.transient is False


def test_check_resolution_rejects_a_wrong_dpi_alone(ld):
    (inst,) = parse_list2(list2_line(1, "CocBot", dpi=320))
    with pytest.raises(WrongResolutionError):
        ld.check_resolution(inst)


@pytest.mark.parametrize("action", ["launch", "quit"])
def test_launch_and_quit_issue_exactly_one_named_command(ld, runner, exe, action):
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE + list2_line(1, "CocBot"))
    runner.script([exe, action, "--name", "CocBot"])
    getattr(ld, action)()
    assert runner.calls == [(exe, "list2"), (exe, action, "--name", "CocBot")]


@pytest.mark.parametrize("action", ["launch", "quit"])
@pytest.mark.parametrize(
    ("listing", "error"),
    [
        (REAL_LIST2_LINE, InstanceNotFound),
        (list2_line(1, "CocBot") + list2_line(2, "CocBot"), EmulatorError),
        (b"garbage\r\n", MalformedToolOutput),
    ],
)
def test_no_mutating_command_without_a_valid_own_instance(ld, runner, exe, action, listing, error):
    runner.script([exe, "list2"], stdout=listing)
    with pytest.raises(error):
        getattr(ld, action)()
    assert runner.calls == [(exe, "list2")]


def test_launch_refuses_an_instance_with_the_wrong_resolution(ld, runner, exe):
    runner.script([exe, "list2"], stdout=list2_line(1, "CocBot", width=1080, height=2272, dpi=420))
    with pytest.raises(WrongResolutionError):
        ld.launch()
    assert runner.calls == [(exe, "list2")]


def test_quit_works_for_an_instance_with_the_wrong_resolution(ld, runner, exe):
    # The resolution can only be fixed while the instance is stopped, so quit must not check it.
    listing = list2_line(1, "CocBot", booted=True, width=1920, height=1080)
    runner.script([exe, "list2"], stdout=listing)
    runner.script([exe, "quit", "--name", "CocBot"])
    ld.quit()
    assert runner.calls == [(exe, "list2"), (exe, "quit", "--name", "CocBot")]


@pytest.mark.parametrize(
    ("line", "running", "booted"),
    [
        (b"1,CocBot,0,0,0,-1,-1,1280,720,240", False, False),
        (b"1,CocBot,0,0,1,-1,-1,1280,720,240", False, False),  # stale androidStarted flag
        (b"1,CocBot,0,0,1,0,0,1280,720,240", False, False),
        (b"1,CocBot,100,200,0,4242,4343,1280,720,240", True, False),
        (b"1,CocBot,100,200,1,4242,4343,1280,720,240", True, True),
    ],
)
def test_running_and_booted_need_a_live_process(line, running, booted):
    (inst,) = parse_list2(line)
    assert inst.is_running is running
    assert inst.is_booted is booted


@pytest.mark.parametrize("action", ["launch", "quit"])
def test_protected_instance_is_never_launched_or_quit(config, runner, action):
    cfg = replace(config.emulator, instance_name="LDPlayer")
    with pytest.raises(ProtectedInstanceError):
        getattr(LdConsole(cfg, runner), action)()
    assert runner.calls == []
