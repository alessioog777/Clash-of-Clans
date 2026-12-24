from contextlib import nullcontext

import cv2
import enemy_frames as ef
import pytest
from frames import shipped_classifier
from war_game import WarGame, map_frame, results_frame, village

from cocbot import cli, war_cli
from cocbot.config import load_config
from cocbot.enemy_map import EnemyMap
from cocbot.war_base import WarBase, WarBuilding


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
    for argv in (
        (),
        ("--look", "--dry-run"),
        ("--read", "a.png", "--base", "a.png"),
        ("--attack",),
    ):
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


def test_base_judges_saved_scout_pictures_without_a_device(tmp_path, capsys):
    paths = []
    for name in ("w04", "v12"):
        paths.append(str(tmp_path / f"{name}.png"))
        cv2.imwrite(paths[-1], ef.scenery_frame(name))
    assert cli.main(["war", "--base", *paths]) == 0
    first, second = capsys.readouterr().out.split("== v12.png")
    # Only the edge of the map is drawn: a war base of which nothing is known.
    assert "war base: town hall unknown" in first and "air defenses: unknown" in first
    assert "chance: unknown - Rathaus nicht erkannt" in first
    assert "war base: none" in second and "chance: unknown" in second


def test_a_base_is_printed_as_found_of_expected_or_unknown():
    seen = tuple(WarBuilding("air_defense", 5.5 + 5 * n, 5.5, 0.9) for n in range(3))
    lines = war_cli.describe_base(WarBase(EnemyMap(1, 600, 29), seen, 14, 14.0, 0))
    assert lines == [
        "war base: town hall 14",
        "  air defenses: found 3 of 4 expected",
        "  infernos: unknown",
        "  air sweepers: unknown",
        "  clan castle: unknown",
        "  chance: unknown - Rathaus 14, aber nur 3 von 4 Luftabwehren erkannt",
    ]
