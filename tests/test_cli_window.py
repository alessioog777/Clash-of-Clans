"""The command line interface with the window backend, on top of a fake window API."""

import logging
import shutil
from pathlib import Path

import frames
import pytest
from conftest import DEFAULT_TOML, SCOUT_TOML, SCREENS_TOML, VILLAGE_TOML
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
    shutil.copyfile(VILLAGE_TOML, root / "config" / "village.toml")
    shutil.copyfile(SCOUT_TOML, root / "config" / "scout.toml")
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


@pytest.fixture
def stand_ins(monkeypatch) -> None:
    """The command's classifier also knows the stand-in "disconnected" screen (German
    title, tests/data/stand_in): no English capture of the inactivity dialog exists yet."""
    monkeypatch.setattr(cli, "_build_classifier", frames.classifier_with_stand_ins)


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


# --- stage 2b: screens, resources, bubbles, dry run -----------------------------------------

GOLD_AT = Point(450, 260)
ON_COUNTERS = Point(980, 150)


def mouse_downs(api) -> list[Point]:
    return [call[2] for call in api.posted() if call[0] == "mouse_down"]


def write_image(window_project, frame) -> str:
    path = window_project / "frame.png"
    path.write_bytes(png_bytes(frame))
    return str(path)


def test_screen_recognises_the_inactivity_dialog(window_project, runner, api, capsys, stand_ins):
    api.frames = [frames.dialog_frame(1)]
    assert run(["screen"], runner, api) == 0
    out = capsys.readouterr().out
    assert "screen: disconnected" in out
    assert "  village: 1.000 (matched)" in out
    assert "    title: 1.000" in out
    assert api.posted() == []


def test_the_shipped_files_leave_the_inactivity_dialog_alone(window_project, runner, api, capsys):
    # No English capture of it yet: a plain dialog, never tapped, and its frame is kept
    # in captures/unknown to cut the English title from.
    api.frames = [frames.dialog_frame(seed) for seed in range(3)]
    clock = FakeClock()
    assert run(["run", "--max-ticks", "3"], runner, api, sleep=clock.sleep, clock=clock) == 0
    assert mouse_downs(api) == []
    err = capsys.readouterr().err
    assert "event=screen screen=system_dialog" in err
    assert "dialog_tap" not in err
    (saved,) = (window_project / "captures" / "unknown").glob("*_unknown_system_dialog.png")
    assert decode_frame(saved.read_bytes(), SIZE).shape == (750, 1200, 3)


def test_resources_from_an_image(window_project, runner, capsys):
    image = write_image(window_project, frames.village_frame(1, counters={"gems": None}))
    assert cli.main(["resources", "--image", image], runner=runner) == 0
    assert capsys.readouterr().out.splitlines() == [
        "gold: 5374895",
        "elixir: 7967749",
        "dark_elixir: 183900",
        "gems: unknown",
    ]
    assert runner.calls == []


def test_resources_live_takes_one_frame_and_taps_nothing(window_project, runner, api, capsys):
    api.frames = [frames.village_frame(1)]
    assert run(["resources"], runner, api) == 0
    assert capsys.readouterr().out.splitlines()[0] == "gold: 5374895"
    assert api.count("capture_client") == 1
    assert api.posted() == []


def test_bubbles_lists_candidates_and_never_taps(window_project, runner, api, capsys):
    placed = [("pos_gold_a", GOLD_AT), ("pos_elixir_b", ON_COUNTERS)]
    api.frames = [frames.village_frame(1, bubbles=placed)]
    assert run(["bubbles"], runner, api) == 0
    assert capsys.readouterr().out.splitlines() == [
        "gold box=450,260,38,36 score=1.000 tap",
        "elixir box=980,150,38,36 score=0.937 skip (inside an excluded area)",
        "2 bubble(s) found, a pass would tap 1:",
        "  1. gold at 469,277",
    ]
    assert api.posted() == []
    assert not (window_project / "captures").exists()


def test_bubbles_annotate_writes_into_the_capture_directory(window_project, runner, capsys):
    frame = frames.village_frame(1, bubbles=[("pos_gold_a", GOLD_AT)])
    image = write_image(window_project, frame)
    assert cli.main(["bubbles", "--image", image, "--annotate"], runner=runner) == 0
    lines = capsys.readouterr().out.splitlines()
    (saved,) = (window_project / "captures").glob("*_bubbles.png")
    assert lines[-1] == str(saved)
    annotated = decode_frame(saved.read_bytes(), SIZE)
    assert tuple(annotated[GOLD_AT.y - 1, GOLD_AT.x + 10]) == (0, 200, 0)
    assert tuple(annotated[115, 600]) == (0, 0, 255)


def test_bubbles_on_a_frame_without_bubbles(window_project, runner, capsys):
    image = write_image(window_project, frames.village_frame(2))
    assert cli.main(["bubbles", "--image", image], runner=runner) == 0
    assert capsys.readouterr().out.splitlines() == ["0 bubble(s) found, a pass would tap 0:"]


def test_run_taps_the_reload_button_of_the_inactivity_dialog(
    window_project, runner, api, capsys, stand_ins
):
    api.frames = [frames.dialog_frame(1), frames.loading_frame(1), frames.village_frame(1)]
    clock = FakeClock()
    assert run(["run", "--max-ticks", "3"], runner, api, sleep=clock.sleep, clock=clock) == 0
    assert mouse_downs(api) == [frames.DIALOG_TAP]
    err = capsys.readouterr().err
    assert "event=screen screen=disconnected" in err
    assert "event=dialog_tap screen=disconnected x=400 y=427" in err
    assert "event=screen screen=loading" in err
    assert "event=screen screen=village" in err
    assert "unknown_check_disabled" not in err


def test_run_dry_run_logs_the_taps_and_sends_none(window_project, runner, api, capsys, stand_ins):
    bubble = frames.village_frame(1, bubbles=[("pos_gold_a", GOLD_AT)])
    api.frames = [frames.dialog_frame(1), bubble, bubble, bubble]
    clock = FakeClock()
    argv = ["run", "--dry-run", "--max-ticks", "4"]
    assert run(argv, runner, api, sleep=clock.sleep, clock=clock) == 0
    assert api.posted() == []
    err = capsys.readouterr().err
    assert "event=dry_tap x=400 y=427" in err
    assert "event=dry_tap x=469 y=277" in err
    assert "event=collect_would_tap kind=gold x=469 y=277" in err
    # Records of sent taps and conclusions drawn from them have no place in a dry run.
    for sent in ("event=dialog_tap", "event=collect_tap", "event=collect_no_effect"):
        assert sent not in err
    assert "event=resources gold=5374895 elixir=7967749 dark_elixir=183900 gems=2524" in err


def test_a_long_dry_run_on_the_inactivity_dialog_never_restarts_the_game(
    window_project, runner, api, capsys, stand_ins
):
    # The dry tap cannot dismiss the dialog: after watchdog.stuck_screen_s (120 s) a real
    # run restarts the game. A dry run must only say so.
    api.frames = [frames.dialog_frame(seed) for seed in range(3)]
    clock = FakeClock()
    argv = ["run", "--dry-run", "--max-ticks", "70"]
    assert run(argv, runner, api, sleep=clock.sleep, clock=clock) == 0
    assert api.posted() == []
    assert api.count("close") == 0
    assert runner.calls == []  # the launcher was never run
    err = capsys.readouterr().err
    assert "event=escalation symptom=stuck_screen duration_s=120.0 action=restart_game" in err
    assert "event=dry_recovery action=restart_game" in err
    assert "event=recovered" not in err
    assert err.count("event=dry_tap x=400 y=427") == 7  # t = 0, 20, .. 120


def test_run_closes_a_news_popup(window_project, runner, api, capsys):
    api.frames = [frames.popup_frame(1), frames.village_frame(1)]
    clock = FakeClock()
    assert run(["run", "--max-ticks", "2"], runner, api, sleep=clock.sleep, clock=clock) == 0
    assert mouse_downs(api) == [frames.popup_tap_point()]
    err = capsys.readouterr().err
    assert "event=screen screen=popup" in err
    assert "event=dialog_tap screen=popup x=1009 y=126" in err


def test_bubbles_reports_a_covered_village(window_project, runner, capsys):
    frame = frames.dialog_frame(1, bubbles=[("pos_gold_a", Point(900, 500))])
    image = write_image(window_project, frame)
    assert cli.main(["bubbles", "--image", image], runner=runner) == 0
    assert capsys.readouterr().out.splitlines() == [
        "gold box=900,500,38,36 score=1.000 tap",
        "a dialog-like box covers the village: a pass taps nothing",
        "1 bubble(s) found, a pass would tap 0:",
    ]


def test_parser_knows_the_village_commands():
    parser = cli.build_parser()
    for argv in (
        ["run", "--dry-run"],
        ["resources", "--image", "x.png"],
        ["bubbles", "--image", "x.png", "--annotate"],
    ):
        assert parser.parse_args(argv).command == argv[0]
    assert parser.parse_args(["run"]).dry_run is False
    assert parser.parse_args(["bubbles"]).annotate is False
    assert parser.parse_args(["resources"]).image is None


@pytest.mark.parametrize("command", ["resources", "bubbles"])
def test_village_commands_need_a_layout_for_the_frame_size(window_project, runner, capsys, command):
    # Another window size than the one the shipped village layout was measured for.
    with (window_project / "config" / "local.toml").open("a", encoding="utf-8") as handle:
        handle.write("width = 1280\nheight = 800\n")
    image = window_project / "frame.png"
    image.write_bytes(png_bytes(make_frame(Size(1280, 800), seed=3)))
    assert cli.main([command, "--image", str(image)], runner=runner) == 1
    assert runner.calls == []
    errors = [line for line in capsys.readouterr().err.splitlines() if line.startswith("error:")]
    assert len(errors) == 1
    assert "village layout" in errors[0]
    assert "does not fit 1280x800 frames" in errors[0]
