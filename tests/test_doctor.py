from dataclasses import replace
from pathlib import Path

import pytest
from fakes import REAL_LIST2_LINE, list2_line, png_bytes, solid_frame, textured_patch

from cocbot.doctor import CheckResult, format_results, run_checks
from cocbot.errors import CommandTimeout, ToolNotFoundError
from cocbot.geometry import Size

SERIAL = "emulator-5556"
PACKAGE = "com.supercell.clashofclans"
VERSION = b"Android Debug Bridge version 1.0.41\r\nVersion 34.0.4-10411341\r\n"
BOOTED = REAL_LIST2_LINE + list2_line(1, "CocBot", booted=True)
NAMES = [
    "ldconsole executable",
    "adb executable",
    "instance list",
    "dedicated instance",
    "instance resolution",
    "instance booted",
    "adb device",
    "device screen size",
    "game installed",
    "screenshot",
    "screen definitions",
]
ONE_SCREEN = """
[[screen]]
id = "village"
  [[screen.anchor]]
  name = "attack_button"
  template = "attack_button.png"
  region = [20, 590, 150, 120]
"""


@pytest.fixture
def ld(config) -> str:
    return str(config.emulator.ldconsole_path)


@pytest.fixture
def adb(config) -> str:
    return str(config.emulator.adb_path)


@pytest.fixture
def templates(tmp_path) -> Path:
    base = tmp_path / "templates"
    base.mkdir()
    (base / "attack_button.png").write_bytes(png_bytes(textured_patch(60, 40, seed=1)))
    return base


INSTALLED = f"package:{PACKAGE}\r\n".encode()


def script_device(runner, adb, *, package_output=INSTALLED):
    runner.script(
        [adb, "devices"], stdout=f"List of devices attached\r\n{SERIAL}\tdevice\r\n".encode()
    )
    runner.script([adb, "-s", SERIAL, "shell", "wm", "size"], stdout=b"Physical size: 1280x720\r\n")
    runner.script(
        [adb, "-s", SERIAL, "shell", "pm", "list", "packages", PACKAGE], stdout=package_output
    )
    runner.script(
        [adb, "-s", SERIAL, "exec-out", "screencap", "-p"],
        stdout=png_bytes(solid_frame(Size(1280, 720), (30, 60, 90))),
    )


def statuses(results: list[CheckResult]) -> list[str]:
    return [result.status for result in results]


def allowed_commands(ld: str, adb: str) -> set[tuple[str, ...]]:
    return {
        (ld, "list2"),
        (adb, "version"),
        (adb, "devices"),
        (adb, "-s", SERIAL, "shell", "wm", "size"),
        (adb, "-s", SERIAL, "shell", "pm", "list", "packages", PACKAGE),
        (adb, "-s", SERIAL, "exec-out", "screencap", "-p"),
    }


def test_all_green(config, runner, ld, adb, templates):
    config.vision.screens_file.write_text(ONE_SCREEN, encoding="utf-8")
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=BOOTED)
    script_device(runner, adb)

    results = run_checks(config, runner, templates_dir=templates)

    assert [result.name for result in results] == NAMES
    assert statuses(results) == ["ok"] * 11
    assert "Android Debug Bridge version 1.0.41" in results[1].detail
    assert results[6].detail == SERIAL
    assert set(runner.calls) == allowed_commands(ld, adb)
    assert len(runner.calls) == 6  # each allowed command exactly once


def test_shipped_screens_file_without_definitions_is_a_warning(config, runner, ld, adb):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=BOOTED)
    script_device(runner, adb)
    results = run_checks(config, runner)
    assert statuses(results) == ["ok"] * 10 + ["warn"]
    assert "0 screens" in results[10].detail


def test_missing_instance_fails_check_four_and_skips_the_rest(config, runner, ld, adb):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=REAL_LIST2_LINE)
    results = run_checks(config, runner)
    assert statuses(results) == ["ok", "ok", "ok", "fail"] + ["skip"] * 6 + ["warn"]
    assert results[3].hint == "python scripts/create_instance.py --yes"
    assert "CocBot" in results[3].detail
    assert runner.calls == [(adb, "version"), (ld, "list2")]


def test_duplicate_instance_name_fails_check_four(config, runner, ld, adb):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=list2_line(1, "CocBot") + list2_line(2, "CocBot"))
    results = run_checks(config, runner)
    assert results[3].status == "fail"
    assert "not unique" in results[3].detail


def test_protected_instance_fails_check_four(config, runner, ld, adb):
    config = replace(config, emulator=replace(config.emulator, instance_name="LDPlayer"))
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=REAL_LIST2_LINE)
    results = run_checks(config, runner)
    assert results[3].status == "fail"
    assert "protected" in results[3].detail
    assert statuses(results)[4:10] == ["skip"] * 6
    assert runner.calls == [(adb, "version"), (ld, "list2")]


def test_wrong_resolution_hint_names_the_modify_command(config, runner, ld, adb):
    listing = REAL_LIST2_LINE + list2_line(1, "CocBot", width=1080, height=2272, dpi=420)
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=listing)
    results = run_checks(config, runner)
    assert results[4].status == "fail"
    assert "ldconsole modify --name CocBot --resolution 1280,720,240" in results[4].hint
    assert all(call[1] != "modify" for call in runner.calls)


def test_stopped_instance_skips_the_adb_checks(config, runner, ld, adb):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=REAL_LIST2_LINE + list2_line(1, "CocBot"))
    results = run_checks(config, runner)
    assert statuses(results) == ["ok"] * 5 + ["fail"] + ["skip"] * 4 + ["warn"]
    assert results[5].hint == "cocbot start"
    assert "stopped" in results[5].detail
    assert runner.calls == [(adb, "version"), (ld, "list2")]


def test_device_not_listed_fails_without_adb_connect(config, runner, ld, adb):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=b"List of devices attached\r\nemulator-5554\tdevice\r\n")
    results = run_checks(config, runner)
    assert results[6].status == "fail"
    assert "emulator-5556" in results[6].detail
    assert "cocbot start" in results[6].hint
    assert "ADB debugging" in results[6].hint
    assert statuses(results)[7:10] == ["skip"] * 3
    assert runner.count(adb, "connect") == 0


def test_missing_game_is_a_warning(config, runner, ld, adb):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=BOOTED)
    script_device(runner, adb, package_output=b"")
    results = run_checks(config, runner)
    assert results[8].status == "warn"
    assert "install" in results[8].hint
    assert results[9].status == "ok"
    assert "fail" not in statuses(results)


def test_wrong_device_size_and_broken_screenshot_become_fail_rows(config, runner, ld, adb):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=f"List of devices attached\n{SERIAL}\tdevice\n".encode())
    runner.script([adb, "-s", SERIAL, "shell", "wm", "size"], stdout=b"Physical size: 1080x2272\n")
    pm = [adb, "-s", SERIAL, "shell", "pm", "list", "packages", PACKAGE]
    runner.script(pm, raises=CommandTimeout(pm, 15))
    runner.script([adb, "-s", SERIAL, "exec-out", "screencap", "-p"], stdout=b"error: closed")
    results = run_checks(config, runner)
    assert statuses(results)[7:10] == ["fail", "fail", "fail"]
    assert "1080x2272" in results[7].detail
    assert "timed out" in results[8].detail
    assert runner.count(adb, "-s", SERIAL, "exec-out") == 1  # doctor does not retry


def test_missing_executables_are_reported_without_any_process(config, runner, tmp_path):
    emulator = replace(
        config.emulator,
        ldconsole_path=tmp_path / "missing" / "ldconsole.exe",
        adb_path=tmp_path / "missing" / "adb.exe",
    )
    results = run_checks(replace(config, emulator=emulator), runner)
    assert statuses(results) == ["fail", "fail"] + ["skip"] * 8 + ["warn"]
    assert runner.calls == []


def test_tools_that_cannot_be_executed_become_fail_rows_with_the_config_hint(
    config, runner, ld, adb
):
    # The files exist (check by path passes) but the operating system refuses to run them.
    runner.script([adb, "version"], raises=ToolNotFoundError(f"cannot execute {adb}"))
    runner.script([ld, "list2"], raises=ToolNotFoundError(f"cannot execute {ld}"))
    results = run_checks(config, runner)
    assert statuses(results)[:3] == ["ok", "fail", "fail"]
    assert "cannot execute" in results[1].detail
    assert results[1].hint == results[2].hint == "set the path in config/local.toml"
    assert statuses(results)[3:10] == ["skip"] * 7


def test_unparsable_list2_becomes_a_fail_row(config, runner, ld, adb):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=b"Usage: ldconsole <command>\r\n")
    results = run_checks(config, runner)
    assert results[2].status == "fail"
    assert statuses(results)[3:10] == ["skip"] * 7


def test_broken_screens_file_is_a_fail_row(config, runner, ld, adb):
    config.vision.screens_file.write_text('[[screen]]\nid = "castle"\n', encoding="utf-8")
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=REAL_LIST2_LINE)
    assert run_checks(config, runner)[10].status == "fail"


def test_configured_serial_is_the_only_candidate(config, runner, ld, adb):
    config = replace(config, emulator=replace(config.emulator, adb_serial="127.0.0.1:5999"))
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=f"List of devices attached\n{SERIAL}\tdevice\n".encode())
    results = run_checks(config, runner)
    assert results[6].status == "fail"
    assert "127.0.0.1:5999" in results[6].detail


def test_format_results_shows_status_detail_and_hint():
    text = format_results(
        [
            CheckResult("first", "ok", "fine"),
            CheckResult("second check", "fail", "broken", "fix it"),
            CheckResult("third", "skip", "skipped: no device", "never shown"),
        ]
    )
    lines = text.splitlines()
    assert lines[0].startswith("[OK  ] first")
    assert lines[1].startswith("[FAIL] second check")
    assert lines[2].strip() == "hint: fix it"
    assert lines[3].startswith("[SKIP] third")
    assert "never shown" not in text
