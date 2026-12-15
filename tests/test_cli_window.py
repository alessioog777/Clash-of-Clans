"""The command line interface with the window backend, on top of a fake window API."""

import logging
import shutil
from pathlib import Path

import pytest
from conftest import DEFAULT_TOML, SCREENS_TOML
from fakes import (
    CLOSED_TITLE,
    FakeClock,
    FakeWindow,
    FakeWindowApi,
    make_frame,
    png_bytes,
)

from cocbot import cli
from cocbot.geometry import Point, Size
from cocbot.screencap import decode_frame

SIZE = Size(1200, 750)
HWND = 0x5A0
URI = "googleplaygames://launch/?id=com.supercell.clashofclans&lid=1&pid=1"


@pytest.fixture
def window_project(tmp_path, monkeypatch) -> Path:
    """A throw-away project root for the window backend that is also the working directory."""
    root = tmp_path / "project"
    (root / "config").mkdir(parents=True)
    (root / "tools").mkdir()
    (root / "tools" / "Bootstrapper.exe").write_bytes(b"")
    shutil.copyfile(DEFAULT_TOML, root / "config" / "default.toml")
    shutil.copyfile(SCREENS_TOML, root / "config" / "screens.toml")
    (root / "config" / "local.toml").write_text(
        '[bot]\nbackend = "window"\n\n'
        "[window]\n"
        f'launcher_path = "{(root / "tools" / "Bootstrapper.exe").as_posix()}"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(root)
    yield root
    logger = logging.getLogger("cocbot")
    for handler in list(logger.handlers):
        if getattr(handler, "_cocbot_handler", False):
            logger.removeHandler(handler)
            handler.close()


@pytest.fixture
def launcher(window_project) -> str:
    return str(window_project / "tools" / "Bootstrapper.exe")


@pytest.fixture
def api() -> FakeWindowApi:
    return FakeWindowApi([FakeWindow()])


def run(argv, runner, api, **kwargs) -> int:
    kwargs.setdefault("sleep", lambda _: None)
    return cli.main(argv, runner=runner, window_api=api, **kwargs)


def test_screenshot_saves_the_window_frame(window_project, runner, api, capsys):
    frame = make_frame(SIZE, seed=11)
    api.frames = [frame]
    assert run(["screenshot", "--label", "village"], runner, api) == 0
    path = Path(capsys.readouterr().out.strip())
    assert path.parent == window_project / "captures"
    assert (decode_frame(path.read_bytes(), SIZE) == frame).all()
    assert runner.calls == []


def test_tap_posts_to_the_window(window_project, runner, api, capsys):
    assert run(["tap", "1199", "749"], runner, api) == 0
    point = Point(1199, 749)
    assert api.posted() == [
        ("mouse_move", HWND, point, False),
        ("mouse_down", HWND, point),
        ("mouse_up", HWND, point),
    ]
    assert capsys.readouterr().out.strip() == "tapped 1199,749"
    assert runner.calls == []


def test_tap_outside_the_window_frame_is_rejected(window_project, runner, api, capsys):
    # 1250 is a valid x for the 1280x720 emulator frame, not for the 1200x750 window.
    assert run(["tap", "1250", "0"], runner, api) == 1
    assert api.calls == []
    assert "outside the 1200x750 screen" in capsys.readouterr().err


def test_tap_without_a_window_returns_three_with_the_start_hint(window_project, runner, capsys):
    api = FakeWindowApi()
    assert run(["tap", "10", "10"], runner, api) == 3
    err = capsys.readouterr().err
    assert err.startswith("error: no game window")
    assert "cocbot start" in err
    assert api.posted() == []
    assert runner.calls == []


def test_swipe_posts_a_drag(window_project, runner, api, capsys):
    argv = ["swipe", "600", "400", "700", "340", "--duration-ms", "100"]
    assert run(argv, runner, api) == 0
    posted = api.posted()
    assert posted[1] == ("mouse_down", HWND, Point(600, 400))
    assert posted[-1] == ("mouse_up", HWND, Point(700, 340))
    assert len(posted) == 8
    assert "swiped 600,400 -> 700,340 in 100 ms" in capsys.readouterr().out


def test_start_launches_the_game_and_applies_the_size(window_project, runner, launcher, capsys):
    api = FakeWindowApi([FakeWindow(title=CLOSED_TITLE, client=Size(1000, 625))])
    api.appear_after(2)
    runner.script([launcher, URI])
    assert run(["start"], runner, api) == 0
    assert runner.calls == [(launcher, URI)]
    assert api.windows[0].client == SIZE
    assert capsys.readouterr().out.strip() == "game window is ready"


def test_start_with_an_open_window_runs_no_command(window_project, runner, capsys):
    api = FakeWindowApi([FakeWindow(minimized=True)])
    assert run(["start"], runner, api) == 0
    assert runner.calls == []
    assert api.windows[0].minimized is False
    assert capsys.readouterr().out.strip() == "game window is ready"


def test_stop_closes_the_window(window_project, runner, api, capsys):
    assert run(["stop"], runner, api) == 0
    assert api.posted() == [("close", HWND)]
    assert capsys.readouterr().out.strip() == "game window is closed"
    assert runner.calls == []


def test_doctor_reports_the_window_checks(window_project, runner, api, capsys):
    assert run(["doctor"], runner, api) == 0
    out = capsys.readouterr().out
    assert "[OK  ] game running" in out
    assert "[OK  ] screenshot" in out
    assert "1200x750 frame captured" in out
    assert "no failed checks" in out
    assert "Sample Player" not in out
    assert "ldconsole" not in out


def test_doctor_returns_four_without_a_window(window_project, runner, capsys):
    assert run(["doctor"], runner, FakeWindowApi()) == 4
    out = capsys.readouterr().out
    assert "[FAIL] game running" in out
    assert "hint: cocbot start" in out


def test_run_for_one_tick(window_project, runner, api, capsys):
    clock = FakeClock()
    argv = ["run", "--max-ticks", "1"]
    assert run(argv, runner, api, sleep=clock.sleep, clock=clock) == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == "stopped after 1 tick(s)"
    assert "event=start package=com.supercell.clashofclans" in captured.err
    assert "event=stop reason=max_ticks ticks=1" in captured.err
    assert api.count("capture_client") == 1
    assert api.posted() == []
    assert runner.calls == []
    assert clock.sleeps == [2]


def test_run_starts_the_game_when_no_window_exists(window_project, runner, launcher, capsys):
    api = FakeWindowApi([FakeWindow(title=CLOSED_TITLE)])
    api.appear_after(1)
    runner.script([launcher, URI])
    assert run(["run", "--max-ticks", "2"], runner, api) == 0
    assert runner.calls == [(launcher, URI)]
    assert api.count("capture_client") == 2


def test_screen_with_an_image_needs_no_window(window_project, runner, capsys):
    image = window_project / "frame.png"
    image.write_bytes(png_bytes(make_frame(SIZE, seed=3)))
    # No window API is passed: creating the real one would fail the test (see conftest).
    assert cli.main(["screen", "--image", str(image)], runner=runner) == 0
    assert "screen: unknown" in capsys.readouterr().out
    assert runner.calls == []


def test_screen_live_classifies_the_window_frame(window_project, runner, api, capsys):
    assert run(["screen"], runner, api) == 0
    assert "screen: unknown" in capsys.readouterr().out
    assert api.count("capture_client") == 1
