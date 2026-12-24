from contextlib import nullcontext

import cv2
import pytest
from frames import shipped_classifier
from war_game import WarGame, map_frame, results_frame, village

from cocbot import cli, war_cli
from cocbot.config import load_config


def parse(*argv):
    return cli.build_parser().parse_args(["war", *argv])


def call(monkeypatch, game, *argv):
    monkeypatch.setattr(war_cli, "dump_saver", lambda _dir: lambda frame, label: None)
    locks = []
    code = war_cli.cmd_war(
        parse(*argv),
        load_config(),
        shipped_classifier(),
        lambda: game,
        lambda what: locks.append(what) or nullcontext(),
        game.clock.sleep,
        game.clock,
    )
    return code, locks


def test_it_needs_exactly_one_option():
    for argv in ((), ("--look", "--dry-run"), ("--attack",)):
        with pytest.raises(SystemExit):
            parse(*argv)


def test_look_prints_the_finding_under_the_input_lock(monkeypatch, capsys):
    game = WarGame()
    code, locks = call(monkeypatch, game, "--look")
    out = capsys.readouterr().out
    assert (code, locks, game.place) == (0, ["looking at the clan war"], "village")
    assert "war: done results_window=True inputs=4" in out
    assert "phase=ended part=not said" in out
    assert "enemy bases (number:stars): 1:3 2:3 3:2 4:3 5:3" in out


def test_dry_run_only_looks(monkeypatch, capsys):
    game = WarGame()
    assert call(monkeypatch, game, "--dry-run")[0] == 0
    out = capsys.readouterr().out
    assert "war button: shown" in out and "war: dry_run" in out
    assert game.taps == []


def test_a_visit_that_is_stuck_is_an_error(monkeypatch, capsys):
    assert call(monkeypatch, WarGame(fault="no_home"), "--look")[0] == 1
    assert "war: stuck" in capsys.readouterr().out
    assert call(monkeypatch, WarGame(fault="popup"), "--look")[0] == 1


def test_read_describes_saved_frames(tmp_path, capsys):
    frames = {
        "enemy": map_frame(True, "preparation"),
        "results": results_frame(),
        "village": village(),
    }
    paths = []
    for name, frame in frames.items():
        paths.append(str(tmp_path / f"{name}.png"))
        cv2.imwrite(paths[-1], frame)
    assert cli.main(["war", "--read", *paths]) == 0
    out = capsys.readouterr().out
    assert "phase=preparation part=spectator" in out and "1:? 2:? 3:? 4:? 5:?" in out
    assert "war screen: results" in out
    assert "war screen: none\nwar button: shown" in out
