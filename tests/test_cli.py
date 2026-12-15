import logging
import shutil
from pathlib import Path

import pytest
from conftest import DEFAULT_TOML, SCREENS_TOML
from fakes import REAL_LIST2_LINE, list2_line, make_frame, png_bytes, solid_frame

from cocbot import cli
from cocbot.geometry import Size
from cocbot.screencap import decode_frame

SIZE = Size(1280, 720)
SERIAL = "emulator-5556"
VERSION = b"Android Debug Bridge version 1.0.41\r\n"
BOOTED = REAL_LIST2_LINE + list2_line(1, "CocBot", booted=True)


@pytest.fixture
def project(tmp_path, monkeypatch) -> Path:
    """A throw-away project root (config + fake tools) that is also the working directory."""
    root = tmp_path / "project"
    (root / "config").mkdir(parents=True)
    (root / "tools").mkdir()
    for name in ("ldconsole.exe", "adb.exe"):
        (root / "tools" / name).write_bytes(b"")
    shutil.copyfile(DEFAULT_TOML, root / "config" / "default.toml")
    shutil.copyfile(SCREENS_TOML, root / "config" / "screens.toml")
    (root / "config" / "local.toml").write_text(
        "[emulator]\n"
        f'ldconsole_path = "{(root / "tools" / "ldconsole.exe").as_posix()}"\n'
        f'adb_path = "{(root / "tools" / "adb.exe").as_posix()}"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(root)
    yield root
    logger = logging.getLogger("cocbot")
    for handler in own_handlers():
        logger.removeHandler(handler)
        handler.close()


@pytest.fixture
def ld(project) -> str:
    return str(project / "tools" / "ldconsole.exe")


@pytest.fixture
def adb(project) -> str:
    return str(project / "tools" / "adb.exe")


def own_handlers() -> list[logging.Handler]:
    """Handlers installed by the bot (the test runner may add its own capture handlers)."""
    logger = logging.getLogger("cocbot")
    return [h for h in logger.handlers if getattr(h, "_cocbot_handler", False)]


def script_connect(runner, ld: str, adb: str) -> None:
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script(
        [adb, "devices"], stdout=f"List of devices attached\r\n{SERIAL}\tdevice\r\n".encode()
    )
    runner.script([adb, "-s", SERIAL, "shell", "getprop", "sys.boot_completed"], stdout=b"1\r\n")
    runner.script([adb, "-s", SERIAL, "shell", "wm", "size"], stdout=b"Physical size: 1280x720\r\n")


def error_lines(capsys) -> list[str]:
    return capsys.readouterr().err.strip().splitlines()


def test_screen_with_offline_image_runs_no_process(project, runner, capsys):
    image = project / "frame.png"
    image.write_bytes(png_bytes(make_frame(SIZE, seed=3)))
    assert cli.main(["screen", "--image", str(image)], runner=runner) == 0
    assert runner.calls == []
    out = capsys.readouterr().out
    assert "screen: unknown" in out
    assert "score: 0.000" in out


def test_screen_with_wrong_sized_image_fails_cleanly(project, runner, capsys):
    image = project / "portrait.png"
    image.write_bytes(png_bytes(solid_frame(Size(720, 1280), (5, 5, 5))))
    assert cli.main(["screen", "--image", str(image)], runner=runner) == 3
    assert runner.calls == []
    (line,) = error_lines(capsys)
    assert line.startswith("error: wrong resolution")


def test_screen_with_missing_image(project, runner, capsys):
    assert cli.main(["screen", "--image", str(project / "nope.png")], runner=runner) == 1
    assert runner.calls == []
    assert len(error_lines(capsys)) == 1


def test_screen_live_takes_one_screenshot(project, runner, ld, adb, capsys):
    script_connect(runner, ld, adb)
    runner.script(
        [adb, "-s", SERIAL, "exec-out", "screencap", "-p"], stdout=png_bytes(make_frame(SIZE, 4))
    )
    assert cli.main(["screen"], runner=runner) == 0
    assert "screen: unknown" in capsys.readouterr().out


def test_tap_outside_the_screen_fails_before_any_process(project, runner, capsys):
    assert cli.main(["tap", "99999", "0"], runner=runner) == 1
    assert runner.calls == []
    (line,) = error_lines(capsys)
    assert line.startswith("error: ")
    assert "99999" in line
    assert "Traceback" not in line


def test_swipe_with_bad_duration_fails_before_any_process(project, runner, capsys):
    argv = ["swipe", "1", "2", "3", "4", "--duration-ms", "7"]
    assert cli.main(argv, runner=runner) == 1
    assert runner.calls == []
    assert len(error_lines(capsys)) == 1


def test_tap_sends_the_exact_coordinates(project, runner, ld, adb, capsys):
    script_connect(runner, ld, adb)
    tap = (adb, "-s", SERIAL, "shell", "input", "tap", "640", "360")
    runner.script(tap)
    assert cli.main(["tap", "640", "360"], runner=runner) == 0
    assert runner.calls[-1] == tap
    assert runner.count(ld, "launch") == 0


def test_swipe_sends_the_exact_coordinates(project, runner, ld, adb):
    script_connect(runner, ld, adb)
    swipe = (adb, "-s", SERIAL, "shell", "input", "swipe", "100", "200", "300", "400", "500")
    runner.script(swipe)
    argv = ["swipe", "100", "200", "300", "400", "--duration-ms", "500"]
    assert cli.main(argv, runner=runner) == 0
    assert runner.calls[-1] == swipe


def test_tap_on_a_stopped_instance_does_not_launch_it(project, runner, ld, capsys):
    runner.script([ld, "list2"], stdout=REAL_LIST2_LINE + list2_line(1, "CocBot"))
    assert cli.main(["tap", "1", "1"], runner=runner) == 3
    assert runner.calls == [(ld, "list2")]
    (line,) = error_lines(capsys)
    assert "cocbot start" in line


def test_doctor_returns_four_when_a_check_fails(project, runner, ld, adb, capsys):
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=REAL_LIST2_LINE)
    assert cli.main(["doctor"], runner=runner) == 4
    out = capsys.readouterr().out
    assert "[FAIL] dedicated instance" in out
    assert "hint: python scripts/create_instance.py --yes" in out
    assert "[SKIP] screenshot" in out
    assert "1 check(s) failed" in out
    assert runner.calls == [(adb, "version"), (ld, "list2")]


def test_doctor_returns_zero_without_failures(project, runner, ld, adb, capsys):
    package = "com.supercell.clashofclans"
    runner.script([adb, "version"], stdout=VERSION)
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([adb, "devices"], stdout=f"List of devices attached\n{SERIAL}\tdevice\n".encode())
    runner.script([adb, "-s", SERIAL, "shell", "wm", "size"], stdout=b"Physical size: 1280x720\n")
    runner.script(
        [adb, "-s", SERIAL, "shell", "pm", "list", "packages", package],
        stdout=f"package:{package}\n".encode(),
    )
    runner.script(
        [adb, "-s", SERIAL, "exec-out", "screencap", "-p"], stdout=png_bytes(make_frame(SIZE, 5))
    )
    assert cli.main(["doctor"], runner=runner) == 0  # the empty screens file is only a warning
    assert "[WARN] screen definitions" in capsys.readouterr().out


def test_screenshot_writes_a_png_and_prints_its_path(project, runner, ld, adb, capsys):
    frame = make_frame(SIZE, seed=6)
    script_connect(runner, ld, adb)
    runner.script([adb, "-s", SERIAL, "exec-out", "screencap", "-p"], stdout=png_bytes(frame))
    assert cli.main(["screenshot", "--label", "village"], runner=runner) == 0
    path = Path(capsys.readouterr().out.strip())
    assert path.parent == project / "captures"
    assert path.name.endswith("_village.png")
    assert (decode_frame(path.read_bytes(), SIZE) == frame).all()


def test_screenshot_out_directory(project, runner, ld, adb, capsys, tmp_path):
    script_connect(runner, ld, adb)
    runner.script(
        [adb, "-s", SERIAL, "exec-out", "screencap", "-p"], stdout=png_bytes(make_frame(SIZE, 7))
    )
    out_dir = tmp_path / "elsewhere"
    assert cli.main(["screenshot", "--out", str(out_dir)], runner=runner) == 0
    assert len(list(out_dir.glob("*_screenshot.png"))) == 1
    assert not (project / "captures").exists()


def test_screenshot_with_unsafe_label_runs_no_process(project, runner, capsys):
    assert cli.main(["screenshot", "--label", "../x"], runner=runner) == 1
    assert runner.calls == []
    assert len(error_lines(capsys)) == 1


def test_start_prints_the_serial(project, runner, ld, adb, capsys):
    runner.script([ld, "list2"], stdout=BOOTED, repeat=True)
    runner.script([adb, "devices"], stdout=f"List of devices attached\n{SERIAL}\tdevice\n".encode())
    runner.script([adb, "-s", SERIAL, "shell", "getprop", "sys.boot_completed"], stdout=b"1\n")
    assert cli.main(["start"], runner=runner, sleep=lambda _: None) == 0
    assert SERIAL in capsys.readouterr().out
    assert runner.count(ld, "launch") == 0


def test_stop_quits_the_own_instance(project, runner, ld, capsys):
    runner.script([ld, "list2"], stdout=BOOTED)
    runner.script([ld, "quit", "--name", "CocBot"])
    runner.script([ld, "list2"], stdout=REAL_LIST2_LINE + list2_line(1, "CocBot"))
    assert cli.main(["stop"], runner=runner, sleep=lambda _: None) == 0
    assert runner.calls[1] == (ld, "quit", "--name", "CocBot")
    assert "stopped" in capsys.readouterr().out


def test_config_error_returns_two(project, runner, capsys):
    bad = project / "bad.toml"
    bad.write_text("[emulator]\nwidth = 100\n", encoding="utf-8")
    assert cli.main(["--config", str(bad), "doctor"], runner=runner) == 2
    assert runner.calls == []
    (line,) = error_lines(capsys)
    assert "emulator.width" in line


def test_tool_errors_return_three(project, runner, ld, capsys):
    runner.script([ld, "list2"], stdout=b"not csv\r\n")
    assert cli.main(["stop"], runner=runner) == 3
    assert len(error_lines(capsys)) == 1


def test_traceback_goes_to_the_log_file_only(project, runner, capsys):
    assert cli.main(["tap", "99999", "0"], runner=runner) == 1
    assert "Traceback" not in capsys.readouterr().err
    for handler in own_handlers():
        handler.flush()
    log_text = (project / "logs" / "cocbot.log").read_text(encoding="utf-8")
    assert "Traceback" in log_text
    assert "InputError" in log_text


def test_main_twice_does_not_duplicate_log_handlers(project, runner):
    image = project / "frame.png"
    image.write_bytes(png_bytes(make_frame(SIZE, seed=8)))
    for _ in range(3):
        assert cli.main(["screen", "--image", str(image)], runner=runner) == 0
        assert len(own_handlers()) == 2
    assert cli.main(["-v", "screen", "--image", str(image)], runner=runner) == 0
    kinds = sorted(type(handler).__name__ for handler in own_handlers())
    assert kinds == ["RotatingFileHandler", "StreamHandler"]


def test_verbose_puts_debug_output_on_the_console(project, runner, capsys):
    image = project / "frame.png"
    image.write_bytes(png_bytes(make_frame(SIZE, seed=9)))
    cli.main(["screen", "--image", str(image)], runner=runner)
    assert "DEBUG" not in capsys.readouterr().err
    cli.main(["-v", "screen", "--image", str(image)], runner=runner)
    assert "DEBUG" in capsys.readouterr().err


def test_parser_knows_all_commands():
    parser = cli.build_parser()
    for argv in (
        ["doctor"],
        ["start"],
        ["stop"],
        ["screenshot", "--label", "a", "--out", "d"],
        ["tap", "1", "2"],
        ["swipe", "1", "2", "3", "4", "--duration-ms", "100"],
        ["screen", "--image", "x.png"],
    ):
        assert parser.parse_args(argv).command == argv[0]
    with pytest.raises(SystemExit):
        parser.parse_args(["attack"])
