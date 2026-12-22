"""The command ``cocbot upgrade``: its options, exit codes and ``--read``."""

import argparse
import contextlib
from dataclasses import replace

import cv2
import frames
import menu_rig
import pytest
import upgrade_rig as rig
from fakes import FakeClock

from cocbot import cli
from cocbot.errors import ConfigError, InputError
from cocbot.upgrade import UpgradeResult, UpgradeStatus
from cocbot.upgrade_cli import EXIT_UPGRADE_FAILED, cmd_upgrade, describe
from cocbot.upgrade_run import load_upgrade_files


def args(**values) -> argparse.Namespace:
    return argparse.Namespace(
        **{
            "dry_run": False,
            "wall": None,
            "read": None,
            "read_menu": None,
            "resource": None,
            **values,
        }
    )


class Lock:
    def __init__(self) -> None:
        self.held: list[str] = []

    def __call__(self, what: str):
        self.held.append(what)
        return contextlib.nullcontext()


def call(cfg, namespace, game=None, lock=None):
    clock = FakeClock()
    connected: list[object] = []

    def connect():
        connected.append(game)
        return game

    code = cmd_upgrade(
        namespace,
        cfg,
        frames.shipped_classifier(),
        connect,
        lock or Lock(),
        clock.sleep,
        clock,
    )
    return code, connected


@pytest.fixture
def cfg(window_config, monkeypatch):
    # The command reads gold with the village counter reader; the rig writes it elsewhere.
    monkeypatch.setattr(
        "cocbot.upgrade_run.read_resources", lambda frame, counters: {"gold": rig.read_gold(frame)}
    )
    return rig.upgrade_config(window_config)


def test_the_parser_knows_the_upgrade_command():
    parsed = cli.build_parser().parse_args(["upgrade", "--dry-run", "--wall", "w1"])
    assert (parsed.command, parsed.dry_run, parsed.wall, parsed.read) == (
        "upgrade",
        True,
        "w1",
        None,
    )
    parsed = cli.build_parser().parse_args(["upgrade"])
    assert (parsed.dry_run, parsed.wall) == (False, None)


def test_a_done_call_exits_0_and_holds_the_input_lock(cfg, capsys):
    game = rig.Game()
    lock = Lock()
    code, connected = call(cfg, args(), game, lock)
    assert code == 0
    assert lock.held == ["upgrading"]
    assert connected == [game]
    assert capsys.readouterr().out.startswith("done: price=250000 spent=250000 wall=w1")


def test_a_dry_run_exits_0_and_sends_nothing(cfg, capsys):
    game = rig.Game()
    code, _ = call(cfg, args(dry_run=True), game)
    assert code == 0
    assert game.taps == []
    assert capsys.readouterr().out.startswith("dry_run:")


def test_a_skipped_call_exits_0(cfg):
    game = rig.Game(gold=rig.CAPACITY // 2)
    code, _ = call(cfg, args(), game)
    assert code == 0
    assert game.taps == []


@pytest.mark.parametrize(
    "status",
    [UpgradeStatus.ABORTED, UpgradeStatus.STUCK, UpgradeStatus.UNVERIFIED, UpgradeStatus.NOT_HOME],
)
def test_a_call_that_did_not_go_to_plan_exits_3(cfg, monkeypatch, status, capsys):
    monkeypatch.setattr(
        "cocbot.upgrade.Upgrade.run", lambda self: UpgradeResult(status, reason="why")
    )
    code, _ = call(cfg, args(), rig.Game())
    assert code == EXIT_UPGRADE_FAILED == 3
    assert "why" in capsys.readouterr().err


def test_an_unset_town_hall_is_a_configuration_error_before_the_lock(cfg):
    cfg = replace(cfg, upgrade=replace(cfg.upgrade, town_hall_level=0))
    lock = Lock()
    with pytest.raises(ConfigError, match="upgrade.town_hall_level") as raised:
        call(cfg, args(), rig.Game(), lock)
    assert raised.value.exit_code == 2
    assert lock.held == []


def test_an_unknown_wall_is_refused_before_connecting(cfg):
    with pytest.raises(InputError, match="--wall"):
        call(cfg, args(wall="nope"), rig.Game())


def test_read_prints_the_checks_of_a_saved_frame_without_a_device(cfg, tmp_path, capsys):
    path = tmp_path / "frame.png"
    cv2.imwrite(str(path), rig.selected())
    code, connected = call(cfg, args(read=path))
    assert code == 0
    assert connected == []
    out = capsys.readouterr().out
    assert "screen: village" in out
    assert "wall banner: yes" in out
    assert "builders: 5/5" in out
    assert "bar choice gold: 652,603" in out


def test_read_shows_the_view_found_and_where_the_walls_are_on_it(cfg):
    lines = describe(rig.home(view="zr"), cfg, frames.shipped_classifier(), load_upgrade_files(cfg))
    assert lines[1] == "view_ok: yes (scale 1.045, offset +0.3,+27.0, score 0.863)"
    assert "wall w1 on this view: 766,248" in lines
    lines = describe(
        rig.home(view="zin1"), cfg, frames.shipped_classifier(), load_upgrade_files(cfg)
    )
    assert lines[1] == "view_ok: no (the view is not the zoomed-out village)"
    assert not any(line.startswith("wall w1") for line in lines)


def test_read_of_a_dialog_shows_the_verdict(cfg):
    lines = describe(rig.dialog(), cfg, frames.shipped_classifier(), load_upgrade_files(cfg))
    assert lines[0] == "screen: upgrade_dialog"
    assert lines[-1] == "dialog gold: ok price=250000 cost_cap=1500000"


def test_read_without_a_town_hall_does_not_judge_the_dialog(cfg):
    cfg = replace(cfg, upgrade=replace(cfg.upgrade, town_hall_level=0))
    lines = describe(rig.dialog(), cfg, frames.shipped_classifier(), load_upgrade_files(cfg))
    assert "not checked" in lines[-1]


def test_read_of_a_missing_file_is_an_input_error(cfg, tmp_path):
    with pytest.raises(InputError, match="cannot read image"):
        call(cfg, args(read=tmp_path / "missing.png"))


def test_read_menu_prints_the_rows_and_the_union_without_a_device(cfg, tmp_path, capsys):
    paths = []
    for name in ("menu_e01_p1", "menu_e01_p2", "menu_e01_p3", "menu_e01_p5", "menu_e01_p6"):
        paths.append(tmp_path / f"{name}.png")
        cv2.imwrite(str(paths[-1]), menu_rig.panel(name))
    code, connected = call(cfg, args(read_menu=paths))
    assert (code, connected) == (0, [])
    out = capsys.readouterr().out.splitlines()
    assert out[:5] == [
        "== menu_e01_p1.png",
        "screen: builder_menu",
        "builders: 4/5",
        " 55- 62 cut",
        " 65- 98 hero archer_queen count=1 badge=- price=- unknown "
        "sale=no busy=True locked=- gem=no",
    ]
    assert (
        "134-191 hero barbarian_king count=1 badge=41 price=29000 dark "
        "sale=yes busy=False locked=False gem=no"
    ) in out
    assert (
        "265-322 new crafting_station count=1 badge=- price=- free sale=no "
        "busy=False locked=False gem=no"
    ) in out
    union = out.index("== union of 5 pages: complete")
    assert len(out) - union - 1 == 20
    assert out[-1].endswith(
        "town_hall town_hall count=1 badge=- price=4500000 coin "
        "sale=yes busy=False locked=False gem=no th_level=13"
    )


def test_read_menu_of_a_village_says_the_menu_is_not_open(cfg, tmp_path, capsys):
    path = tmp_path / "village.png"
    cv2.imwrite(str(path), rig.selected())
    assert call(cfg, args(read_menu=[path]))[0] == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "== village.png",
        "screen: village",
        "builder menu: not open (or dimmed or covered)",
    ]


def test_the_parser_takes_several_menu_frames():
    parsed = cli.build_parser().parse_args(["upgrade", "--read-menu", "a.png", "b.png"])
    assert [path.name for path in parsed.read_menu] == ["a.png", "b.png"]
