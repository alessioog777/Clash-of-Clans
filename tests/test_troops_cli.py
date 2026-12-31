"""The troop bar layout file (config/attack.toml) and the command ``cocbot troops``."""

import logging
import shutil
from pathlib import Path

import frames
import numpy as np
import pytest
from conftest import ATTACK_TOML, DEFAULT_TOML, SCOUT_TOML, SCREENS_TOML, VILLAGE_TOML
from fakes import FakeClock, FakeWindow, FakeWindowApi, png_bytes

from cocbot import cli
from cocbot.config import parse_config
from cocbot.errors import VisionError
from cocbot.geometry import Point, Region, Size
from cocbot.troop_bar import SlotKind, load_troop_bar_layout
from cocbot.troop_bar_layout import EVENT_UNITS
from cocbot.vision import TEMPLATES_DIR

ARMY_LINES = [
    "slot 1: troop archer x5 state=ready at 118,641",
    "slot 2: troop pekka x11 state=ready at 203,641",
    "slot 3: siege wall_wrecker state=ready at 302,641",
    "slot 4: hero barbarian_king state=ready at 390,641",
    "slot 5: hero archer_queen state=ready at 474,641",
    "slot 6: hero grand_warden state=ready at 558,641",
    "slot 7: spell overgrowth_spell x5 state=ready at 652,641",
    "slot 8: spell rage_spell x1 state=ready at 745,641",
]


@pytest.fixture(scope="module")
def text() -> str:
    return ATTACK_TOML.read_text(encoding="utf-8")


def load_text(tmp_path: Path, text: str, size: Size = frames.SIZE):
    path = tmp_path / "attack.toml"
    path.write_text(text, encoding="utf-8")
    return load_troop_bar_layout(path, TEMPLATES_DIR, size)


# --- the layout file ---------------------------------------------------------------------


def test_the_default_config_points_to_the_shipped_layout(default_data):
    attack = parse_config(default_data, frames.REPO_ROOT).attack
    assert attack.layout_file == ATTACK_TOML
    assert attack.layout_file.is_file()


def test_the_shipped_layout():
    layout = frames.shipped_troop_bar_layout()
    assert layout.size == frames.SIZE
    assert (layout.band, layout.card_width) == (Region(100, 641, 1000, 103), 77)
    assert (layout.rim_row, layout.rim_inset, layout.rim_length) == (98, 6, (48, 68))
    assert layout.rim_colors == {
        SlotKind.TROOP: ((190, 141, 98), (141, 100, 74), (144, 98, 66)),
        SlotKind.SPELL: ((197, 110, 109), (170, 87, 92), (159, 74, 80)),
        SlotKind.SIEGE: ((155, 133, 66), (144, 122, 60), (148, 125, 62)),
        SlotKind.HERO: ((182, 81, 88), (136, 60, 64), (153, 62, 66)),
    }
    assert layout.kind_tolerance == 10
    # No kind is within the tolerance of another, however much darker or lighter the
    # frame is: at every brightness some rim row is more than 15 off (19 at the least).
    colors = {kind: np.array(rows, float) for kind, rows in layout.rim_colors.items()}
    for kind, rows in colors.items():
        for other, others in colors.items():
            for percent in range(30, 301):
                scaled = np.clip(rows * percent / 100, 0, 255)
                assert kind is other or np.abs(scaled - others).max() > 15, (kind, other, percent)
    assert (layout.count_strip, layout.count_right_slack) == (Region(26, 2, 49, 20), 7)
    assert (layout.min_score, layout.min_margin) == (0.80, 0.05)
    assert (layout.min_icon_score, layout.max_icon_diff, layout.icon_slack) == (0.90, 14.0, 2)
    assert sorted(layout.digits) == list("0123456789")
    # The P.E.K.K.A army (8), the six new cards of the dragon army, the Stone Slammer, the
    # Battle Blimp and the banner of the clan castle, and the card of an event.
    assert len(layout.icons) == 27
    # A hero's picture is only the part of the card without equipment and level.
    assert all(
        icon.offset == Point(8, 23)
        for icon in layout.icons
        if icon.kind == "troop" and icon.unit not in EVENT_UNITS
    )


def test_the_layout_of_another_frame_size_is_not_used(tmp_path, text, caplog):
    with caplog.at_level(logging.WARNING, logger="cocbot.troop_bar"):
        assert load_text(tmp_path, text, Size(1280, 720)) is None
    assert "is for 1200x750 frames, not 1280x720" in caplog.text


def test_a_missing_or_broken_file_is_a_vision_error(tmp_path):
    with pytest.raises(VisionError, match="cannot read attack layout"):
        load_troop_bar_layout(tmp_path / "none.toml", TEMPLATES_DIR, frames.SIZE)
    with pytest.raises(VisionError, match="invalid TOML"):
        load_text(tmp_path, "frame_size = [")
    with pytest.raises(VisionError, match="missing key 'troop_bar'"):
        load_text(tmp_path, "frame_size = [1200, 750]")


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("frame_size = [1200, 750]", "frame_size = [1200, 750]\ntap = [1, 1]", "unknown key 'tap'"),
        ("band = [100, 641, 1000, 103]", "band = [100, 641, 1200, 103]", "band: .*outside"),
        ("band = [100, 641, 1000, 103]", "band = [100, 641, 1000]", "band: must be four"),
        ("card_width = 77", "card_width = 0", "card_width"),
        ("card_width = 77", "card_width = 1001", "card_width"),
        ("rim_row = 98", "rim_row = 99", "rim_row"),
        ("rim_inset = 6", "rim_inset = 77", "rim_inset"),
        ("rim_length = [48, 68]", "rim_length = [68, 48]", "rim_length"),
        ("rim_length = [48, 68]", "rim_length = [15, 68]", "rim_length"),
        ("rim_length = [48, 68]", "rim_length = [48, 72]", "rim_length"),
        ("rim_length = [48, 68]", "rim_length = [48]", "rim_length"),
        ("kind_tolerance = 10", "kind_tolerance = 65", "kind_tolerance"),
        ("kind_tolerance = 10", "", "missing key 'kind_tolerance'"),
        ("count_strip = [26, 2, 49, 20]", "count_strip = [26, 2, 52, 20]", "count_strip: .*card"),
        ("count_strip = [26, 2, 49, 20]", "count_strip = [26, 2, 49]", "count_strip: must be"),
        ("count_right_slack = 7", "count_right_slack = 49", "count_right_slack"),
        ("count_right_slack = 7", "count_right_slack = -1", "count_right_slack"),
        ("count_right_slack = 7", "", "missing key 'count_right_slack'"),
        ('digits_dir = "digits"', 'digits_dir = "village"', "cannot read digit template"),
        ('digits_dir = "digits"', 'digits_dir = "../digits"', "leaves the templates directory"),
        ("troop_bar/times.png", "troop_bar/none.png", "cannot read multiplier template"),
        ("troop_bar/times.png", "troop_bar/archer.png", "multiplier template .* 16x18"),
        ("min_score = 0.80", "min_score = 0", "min_score"),
        ("min_margin = 0.05", "min_margin = 1.5", "min_margin"),
        ("min_icon_score = 0.90", "min_icon_score = 2", "min_icon_score"),
        ("max_icon_diff = 14", "max_icon_diff = 0", "max_icon_diff"),
        ("max_icon_diff = 14", 'max_icon_diff = "14"', "max_icon_diff"),
        ("max_icon_diff = 14", "max_icon_diff = 255.5", "max_icon_diff"),
        ("icon_slack = 2", "icon_slack = 5", "icon_slack"),
        ('name = "troop"', 'name = "clan_castle"', "kind: name must be one of troop, spell"),
        ('name = "spell"', 'name = "troop"', "duplicate kind 'troop'"),
        ("[141, 100, 74], [144, 98, 66]]", "[141, 100, 256], [144, 98, 66]]", "'troop' rim_colors"),
        ("[141, 100, 74], [144, 98, 66]]", "[141, 100, 74]]", "'troop' rim_colors: must be 3"),
        ("rim_colors = [[190, 141, 98], [141, 100, 74]", "x = [[1], [2]", "unknown key 'x'"),
        ('name = "pekka"', 'name = "archer"', "duplicate unit 'archer'"),
        ('name = "pekka"', 'name = "p.e.k.k.a"', "letters, digits and underscores"),
        ('name = "pekka"\n  kind = "troop"', 'name = "pekka"\n  kind = "pet"', "'pekka': kind"),
        ("troop_bar/pekka.png", "troop_bar/none.png", "cannot read template"),
        ("troop_bar/pekka.png", "../troop_bar/pekka.png", "leaves the templates directory"),
        ("offset = [48, 23]", "offset = [54, 23]", "'wall_wrecker': .*does not fit the card"),
        ("offset = [48, 23]", "offset = [48, 62]", "'wall_wrecker': .*does not fit the card"),
        ("offset = [48, 23]", "offset = [48]", "offset must be two integers"),
        ("offset = [48, 23]", "offset = [48, 23]\n  tap = [1, 1]", "unknown key 'tap'"),
    ],
)
def test_an_invalid_layout_is_rejected(tmp_path, text, old, new, message):
    assert old in text
    with pytest.raises(VisionError, match=message):
        load_text(tmp_path, text.replace(old, new, 1))


# --- the command -------------------------------------------------------------------------


@pytest.fixture
def project(tmp_path, monkeypatch) -> Path:
    """A throw-away project root for the window backend that is also the working directory."""
    root = tmp_path / "project"
    (root / "config").mkdir(parents=True)
    (root / "tools").mkdir()
    (root / "tools" / "Bootstrapper.exe").write_bytes(b"")
    for source in (DEFAULT_TOML, SCREENS_TOML, VILLAGE_TOML, SCOUT_TOML, ATTACK_TOML):
        shutil.copyfile(source, root / "config" / source.name)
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


def run(argv, runner, api) -> int:
    clock = FakeClock()
    return cli.main(argv, runner=runner, window_api=api, sleep=clock.sleep, clock=clock)


def test_the_parser_knows_the_command():
    parser = cli.build_parser()
    assert parser.parse_args(["troops"]).image is None
    assert parser.parse_args(["troops", "--image", "a.png"]).image == Path("a.png")


def test_troops_from_an_image(project, runner, capsys):
    path = project / "frame.png"
    path.write_bytes(png_bytes(frames.bar_frame(1)))
    assert cli.main(["troops", "--image", str(path)], runner=runner) == 0
    assert capsys.readouterr().out.splitlines() == ARMY_LINES
    assert runner.calls == []


def test_troops_live_takes_one_frame_and_sends_no_input(project, runner, capsys):
    api = FakeWindowApi([FakeWindow()])
    api.frames = [frames.bar_frame(1, [("pekka", 400), ("grand_warden", 520)], battle=True)]
    assert run(["troops"], runner, api) == 0
    assert capsys.readouterr().out.splitlines() == [
        "slot 1: troop pekka x11 state=ready at 400,641",
        "slot 2: hero grand_warden state=ready at 520,641",
    ]
    assert api.count("capture_client") == 1
    assert api.posted() == []
    assert runner.calls == []


@pytest.mark.parametrize(
    "frame", [frames.village_frame(1), frames.enemy_frame(1), frames.clouds_frame(1)]
)
def test_troops_without_a_bar(project, runner, capsys, frame):
    api = FakeWindowApi([FakeWindow()])
    api.frames = [frame]
    assert run(["troops"], runner, api) == 0
    assert capsys.readouterr().out.splitlines() == ["no troop bar"]
    assert api.posted() == []


def test_troops_needs_a_layout_for_the_frame_size(project, runner, capsys):
    path = project / "config" / "attack.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("frame_size = [1200, 750]", "frame_size = [1280, 720]"), "utf-8")
    api = FakeWindowApi([FakeWindow()])
    api.frames = [frames.bar_frame(1)]
    assert run(["troops"], runner, api) == 1
    assert "does not fit 1200x750 frames" in capsys.readouterr().err
    assert api.posted() == []


def test_troops_does_not_start_the_game(project, runner, capsys):
    api = FakeWindowApi([])
    assert run(["troops"], runner, api) == 3
    assert "cocbot start" in capsys.readouterr().err
    assert runner.calls == []
