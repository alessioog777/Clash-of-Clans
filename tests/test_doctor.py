from dataclasses import replace
from pathlib import Path

import pytest
from fakes import (
    REAL_LIST2_LINE,
    FakeRunner,
    FakeWindow,
    FakeWindowApi,
    list2_line,
    png_bytes,
    solid_frame,
    textured_patch,
)

from cocbot.doctor import CheckResult, format_results, run_checks
from cocbot.errors import CommandTimeout, ScreenshotError, ToolNotFoundError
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
    "village layout",
    "scout layout",
]
ONE_SCREEN = """
frame_size = [1280, 720]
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
    # The shipped village layout is for the window backend: a warning for the emulator.
    assert statuses(results) == ["ok"] * 11 + ["warn", "warn"]
    assert "Android Debug Bridge version 1.0.41" in results[1].detail
    assert results[6].detail == SERIAL
    assert set(runner.calls) == allowed_commands(ld, adb)
    assert len(runner.calls) == 6  # each allowed command exactly once


def test_shipped_screens_file_without_definitions_is_a_warning(config, runner, ld, adb):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=BOOTED)
    script_device(runner, adb)
    results = run_checks(config, runner)
    assert statuses(results) == ["ok"] * 10 + ["warn"] * 3
    assert "0 screens" in results[10].detail
    # The file is not empty: adding 1280x720 definitions to it would not help.
    assert results[10].detail.startswith("screens.toml is for 1200x750 frames, this backend has")
    assert "1280x720" in results[10].detail
    assert "vision.screens_file" in results[10].hint
    assert "add definitions" not in results[10].hint
    assert results[11].name == "village layout"
    assert results[11].detail.startswith("village.toml is for 1200x750 frames")
    assert "no village routine" in results[11].detail
    assert "village.layout_file" in results[11].hint


def test_an_empty_screens_file_gets_the_add_definitions_hint(config, runner, ld, adb):
    config.vision.screens_file.write_text("", encoding="utf-8")
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=REAL_LIST2_LINE)
    row = run_checks(config, runner)[10]
    assert (row.status, row.detail) == ("warn", "0 screens defined; every frame is 'unknown'")
    assert row.hint == f"add definitions to {config.vision.screens_file}"


def test_broken_village_layout_is_a_fail_row(window_config, runner):
    window_config.village.layout_file.write_text("frame_size = [1200, 750]", encoding="utf-8")
    results = run_checks(window_config, runner, window_api=FakeWindowApi([FakeWindow()]))
    assert (results[6].name, results[6].status) == ("village layout", "fail")
    assert "missing key" in results[6].detail


def test_the_scout_layout_is_checked(window_config, runner):
    api = FakeWindowApi([FakeWindow()])
    row = run_checks(window_config, runner, window_api=api)[7]
    assert (row.name, row.status, row.detail) == ("scout layout", "ok", "5 buttons, 3 loot rows")
    window_config.scout.layout_file.write_text("frame_size = [1200, 750]", encoding="utf-8")
    row = run_checks(window_config, runner, window_api=api)[7]
    assert (row.name, row.status) == ("scout layout", "fail")
    assert "missing key 'button'" in row.detail
    window_config.scout.layout_file.unlink()
    row = run_checks(window_config, runner, window_api=api)[7]
    assert row.status == "fail" and "cannot read scout layout" in row.detail


def test_the_scout_layout_of_another_frame_size_is_a_warning(config, runner, ld, adb):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=BOOTED)
    script_device(runner, adb)
    row = run_checks(config, runner)[12]
    assert (row.name, row.status) == ("scout layout", "warn")
    assert row.detail.startswith("scout.toml is for 1200x750 frames")
    assert "scout.layout_file" in row.hint


def test_missing_instance_fails_check_four_and_skips_the_rest(config, runner, ld, adb):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=REAL_LIST2_LINE)
    results = run_checks(config, runner)
    assert statuses(results) == ["ok", "ok", "ok", "fail"] + ["skip"] * 6 + ["warn"] * 3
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
    assert statuses(results) == ["ok"] * 5 + ["fail"] + ["skip"] * 4 + ["warn"] * 3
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
    assert statuses(results) == ["fail", "fail"] + ["skip"] * 8 + ["warn"] * 3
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


WINDOW_NAMES = [
    "launcher executable",
    "game running",
    "game window",
    "window size",
    "screenshot",
    "screen definitions",
    "village layout",
    "scout layout",
    "session",
]
WINDOW_SIZE = Size(1200, 750)


def window_checks(window_config, *windows, **attributes):
    api = FakeWindowApi(windows)
    for name, value in attributes.items():
        setattr(api, name, value)
    return api, run_checks(window_config, FakeRunner(), window_api=api)


def test_window_backend_all_ok_and_read_only(window_config):
    api, results = window_checks(window_config, FakeWindow())
    assert [result.name for result in results] == WINDOW_NAMES
    assert statuses(results) == ["ok"] * 9
    assert results[5].detail == "38 screens defined"
    assert results[6].detail == "3 bubble kinds, 4 counters"
    assert results[1].detail == "window found (class CROSVM*, title prefix 'Clash of Clans')"
    assert results[2].detail == "normal (hwnd 0x5A0)"
    assert results[3].detail == "1200x750"
    assert results[4].detail == "1200x750 frame captured"
    assert {call[0] for call in api.calls} == {"find_windows", "capture_client"}
    assert all("Sample Player" not in line for line in format_results(results).splitlines())


def test_window_backend_without_a_window(window_config):
    api, results = window_checks(window_config)
    assert statuses(results) == ["ok", "fail", "skip", "skip", "skip", "ok", "ok", "ok", "ok"]
    assert results[1].detail == "not found"
    assert results[1].hint == "cocbot start"
    assert api.count("capture_client") == 0


def test_window_backend_ignores_the_closed_hidden_window(window_config):
    hidden = FakeWindow(visible=False, title="Google Play Games")
    _, results = window_checks(window_config, hidden)
    assert results[1].status == "fail"


def test_window_backend_with_two_matching_windows(window_config):
    _, results = window_checks(window_config, FakeWindow(hwnd=1), FakeWindow(hwnd=2))
    assert statuses(results)[1:5] == ["fail", "skip", "skip", "skip"]
    assert "2 windows match" in results[1].detail


def test_window_backend_minimized_window_is_not_restored(window_config):
    api, results = window_checks(window_config, FakeWindow(minimized=True))
    assert statuses(results) == ["ok", "ok", "fail", "skip", "skip", "ok", "ok", "ok", "ok"]
    assert "minimized" in results[2].detail
    assert "without taking focus" in results[2].hint
    assert api.count("show_no_activate") == 0
    assert api.windows[0].minimized is True


def test_window_backend_maximized_window_is_a_warning(window_config):
    api, results = window_checks(window_config, FakeWindow(maximized=True))
    assert statuses(results) == ["ok", "ok", "warn", "warn", "skip", "ok", "ok", "ok", "ok"]
    assert "maximized" in results[2].detail
    assert results[3].detail == (
        "client area is 1715x1072; the bot resizes it to 1200x750 when it runs"
    )
    assert api.count("show_no_activate") == api.count("resize_client") == 0


def test_window_backend_client_mismatch_skips_the_screenshot(window_config):
    game = FakeWindow(client=Size(1000, 625), surface=Size(943, 589))
    api, results = window_checks(window_config, game)
    assert statuses(results) == ["ok", "ok", "ok", "warn", "skip", "ok", "ok", "ok", "ok"]
    assert "1000x625" in results[3].detail
    assert "verified only once the window has it" in results[3].hint
    assert api.count("resize_client") == 0
    assert api.count("capture_client") == 0


@pytest.mark.parametrize(
    "game",
    [
        FakeWindow(),
        FakeWindow(maximized=True),
        FakeWindow(client=Size(1000, 625), surface=Size(943, 589)),
    ],
    ids=["reference size", "maximized", "smaller step"],
)
def test_window_backend_rejects_a_configured_size_with_another_aspect(window_config, game):
    cfg = replace(window_config.window, width=1280, height=720)
    api, results = window_checks(replace(window_config, window=cfg), game)
    assert results[3].status == "fail"
    assert results[3].detail.startswith("configured size 1280x720 does not have the aspect")
    assert "when the game starts" in results[3].hint
    assert results[4].status == "skip"
    assert api.count("resize_client") == api.count("capture_client") == 0


def test_window_backend_same_aspect_without_a_surface_is_only_a_warning(window_config):
    cfg = replace(window_config.window, width=1280, height=720)
    game = FakeWindow(client=Size(1000, 625), surface=None)
    _, results = window_checks(replace(window_config, window=cfg), game)
    assert results[3].status == "warn"


def test_window_backend_surface_mismatch_fails(window_config):
    cfg = replace(window_config.window, width=1280, height=720)
    game = FakeWindow(client=Size(1280, 720), surface=Size(1200, 750))
    _, results = window_checks(replace(window_config, window=cfg), game)
    assert statuses(results) == ["ok", "ok", "ok", "fail", "skip", "warn", "warn", "warn", "ok"]
    assert results[3].detail == "game surface is 1200x750 inside a 1280x720 client area"
    assert "when the game starts" in results[3].hint


def test_window_backend_accepts_a_larger_step(window_config):
    """The bot chose it, because 1200x750 is no step on this screen."""
    game = FakeWindow(client=Size(1248, 780), surface=Size(1233, 770))
    _, results = window_checks(window_config, game)
    assert statuses(results)[:5] == ["ok"] * 5
    assert results[3].detail == "1233x770, scaled to 1200x750"


def test_window_backend_accepts_a_missing_surface_child(window_config):
    _, results = window_checks(window_config, FakeWindow(surface=None))
    assert statuses(results)[:5] == ["ok"] * 5


def test_window_backend_black_frame_fails(window_config):
    black = solid_frame(WINDOW_SIZE, (0, 0, 0))
    _, results = window_checks(window_config, FakeWindow(), frames=[black])
    assert results[4].status == "fail"
    assert results[4].detail == "blank frame (all pixels are black)"


def test_window_backend_wrong_frame_shape_fails(window_config):
    small = solid_frame(Size(1000, 625), (1, 2, 3))
    _, results = window_checks(window_config, FakeWindow(), frames=[small])
    assert results[4].status == "fail"
    assert "expected 1200x750, got 1000x625" in results[4].detail


def test_window_backend_capture_error_is_a_fail_row(window_config):
    error = ScreenshotError("PrintWindow failed for the game window")
    _, results = window_checks(window_config, FakeWindow(), frames=[error])
    assert results[4].status == "fail"
    assert "PrintWindow failed" in results[4].detail


def test_window_backend_missing_launcher(window_config):
    window_config.window.launcher_path.unlink()
    _, results = window_checks(window_config, FakeWindow())
    assert statuses(results) == ["fail", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok"]
    assert results[0].hint == "set the path in config/local.toml"


def test_window_backend_runs_no_command(window_config, runner):
    run_checks(window_config, runner, window_api=FakeWindowApi([FakeWindow()]))
    assert runner.calls == []


def test_emulator_backend_never_touches_the_window_api(config, runner, ld, adb):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=REAL_LIST2_LINE)
    api = FakeWindowApi([FakeWindow()])
    results = run_checks(config, runner, window_api=api)
    assert [result.name for result in results] == NAMES
    assert api.calls == []
