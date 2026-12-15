import json
from dataclasses import replace

import pytest
from fakes import REAL_LIST2_LINE, list2_line

from cocbot.errors import EmulatorError, ProtectedInstanceError, WrongResolutionError
from cocbot.provision import (
    create_instance,
    enable_adb_debugging,
    instance_config_path,
    planned_commands,
)

IDENTITY_FLAGS = (
    "--imei",
    "--imsi",
    "--androidid",
    "--mac",
    "--model",
    "--manufacturer",
    "--pnumber",
    "--simserial",
    "--root",
)
FRESH = list2_line(1, "CocBot", width=960, height=540, dpi=160)


@pytest.fixture
def exe(config) -> str:
    return str(config.emulator.ldconsole_path)


@pytest.fixture
def modify(exe) -> tuple[str, ...]:
    return (
        exe,
        "modify",
        "--name",
        "CocBot",
        "--resolution",
        "1280,720,240",
        "--autorotate",
        "0",
        "--lockwindow",
        "1",
    )


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture(autouse=True)
def settings_file(config):
    """The settings file LDPlayer writes for a new instance (ADB debugging absent = off)."""
    path = instance_config_path(config.emulator, 1)
    path.parent.mkdir(parents=True)
    path.write_bytes(b'{\r\n    "advancedSettings.resolutionDpi": 240\r\n}')
    return path


def test_happy_path_runs_exactly_five_commands(config, runner, exe, modify, sleeps):
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE)
    runner.script([exe, "add", "--name", "CocBot"])
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE + FRESH)
    runner.script(modify)
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE + list2_line(1, "CocBot"))

    inst = create_instance(config.emulator, runner, sleep=sleeps.append)

    assert (inst.index, inst.name) == (1, "CocBot")
    assert (inst.width, inst.height, inst.dpi) == (1280, 720, 240)
    assert runner.calls == [
        (exe, "list2"),
        (exe, "add", "--name", "CocBot"),
        (exe, "list2"),
        modify,
        (exe, "list2"),
    ]
    assert runner.timeouts == [30] * 5
    assert sleeps == []
    for call in runner.calls:
        assert not set(call) & set(IDENTITY_FLAGS)
        assert "LDPlayer" not in call


def test_add_exiting_1_after_creating_the_instance_is_not_an_error(
    config, runner, exe, modify, sleeps
):
    # Observed on LDPlayer 9: `ldconsole add` creates the instance and still exits 1.
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE)
    runner.script([exe, "add", "--name", "CocBot"], returncode=1)
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE + FRESH)
    runner.script(modify, returncode=1)
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE + list2_line(1, "CocBot"))

    inst = create_instance(config.emulator, runner, sleep=sleeps.append)

    assert (inst.width, inst.height, inst.dpi) == (1280, 720, 240)


def test_create_instance_turns_on_adb_debugging(config, runner, exe, modify, sleeps, settings_file):
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE)
    runner.script([exe, "add", "--name", "CocBot"])
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE + FRESH)
    runner.script(modify)
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE + list2_line(1, "CocBot"))

    create_instance(config.emulator, runner, sleep=sleeps.append)

    settings = json.loads(settings_file.read_text(encoding="utf-8"))
    assert settings == {"advancedSettings.resolutionDpi": 240, "basicSettings.adbDebug": 1}


def test_enable_adb_debugging_leaves_an_enabled_file_untouched(config, settings_file):
    settings_file.write_text('{"basicSettings.adbDebug": 1}', encoding="utf-8")

    assert enable_adb_debugging(config.emulator, 1) is False
    assert settings_file.read_text(encoding="utf-8") == '{"basicSettings.adbDebug": 1}'


@pytest.mark.parametrize("content", [b"not json", b"[1, 2]"])
def test_enable_adb_debugging_rejects_a_broken_settings_file(config, settings_file, content):
    settings_file.write_bytes(content)

    with pytest.raises(EmulatorError, match="instance settings"):
        enable_adb_debugging(config.emulator, 1)


def test_enable_adb_debugging_reports_a_missing_settings_file(config):
    with pytest.raises(EmulatorError, match="cannot read instance settings"):
        enable_adb_debugging(config.emulator, 7)


def test_waits_for_the_new_instance_to_appear(config, runner, exe, modify, sleeps):
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE)
    runner.script([exe, "add", "--name", "CocBot"])
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE)
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE)
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE + FRESH)
    runner.script(modify)
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE + list2_line(1, "CocBot"))
    assert create_instance(config.emulator, runner, sleep=sleeps.append).index == 1
    assert sleeps == [1.0, 1.0]


def test_existing_name_is_refused_without_add(config, runner, exe):
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE + list2_line(1, "CocBot"))
    with pytest.raises(EmulatorError, match="already exists"):
        create_instance(config.emulator, runner, sleep=lambda _: None)
    assert runner.calls == [(exe, "list2")]


def test_protected_name_is_refused_before_any_command(config, runner):
    cfg = replace(config.emulator, instance_name="LDPlayer")
    with pytest.raises(ProtectedInstanceError):
        create_instance(cfg, runner, sleep=lambda _: None)
    assert runner.calls == []


def test_instance_that_never_appears(config, runner, exe, sleeps):
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE, repeat=True)
    runner.script([exe, "add", "--name", "CocBot"])
    with pytest.raises(EmulatorError, match="did not appear"):
        create_instance(config.emulator, runner, sleep=sleeps.append)
    assert runner.count(exe, "list2") == 11
    assert runner.count(exe, "modify") == 0
    assert sleeps == [1.0] * 9


def test_resolution_is_verified_after_modify(config, runner, exe, modify):
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE)
    runner.script([exe, "add", "--name", "CocBot"])
    runner.script([exe, "list2"], stdout=REAL_LIST2_LINE + FRESH, repeat=True)
    runner.script(modify)
    with pytest.raises(WrongResolutionError):
        create_instance(config.emulator, runner, sleep=lambda _: None)


def test_planned_commands_only_use_the_three_allowed_modify_flags(config, exe, modify):
    add, planned_modify = planned_commands(config.emulator)
    assert tuple(add) == (exe, "add", "--name", "CocBot")
    assert tuple(planned_modify) == modify
    flags = {item for item in planned_modify if item.startswith("--")}
    assert flags == {"--name", "--resolution", "--autorotate", "--lockwindow"}
