from contextlib import nullcontext

import cv2
import pytest
from frames import DATA_DIR, data
from night_game import NightGame, patch_counters
from obstacles_game import CLASSIFIER

from cocbot import cli, night_cli
from cocbot.config import load_config
from cocbot.errors import InputError
from cocbot.night_config import NightConfig
from cocbot.night_flow import Part
from cocbot.night_result import NightResult, NightStatus
from cocbot.night_state import NightLog


def parse(*argv):
    return cli.build_parser().parse_args(["night", *argv])


def call(monkeypatch, game, *argv):
    """(exit code, the locks taken) of ``cocbot night`` on the offline game."""
    patch_counters(monkeypatch, game)
    monkeypatch.setattr(night_cli, "night_config", lambda path: NightConfig())
    monkeypatch.setattr(night_cli, "night_log", lambda _dir: NightLog(None))
    locks = []
    code = night_cli.cmd_night(
        parse(*argv),
        load_config(),
        CLASSIFIER,
        lambda: game,
        lambda what: locks.append(what) or nullcontext(),
        game.clock.sleep,
        game.clock,
    )
    return code, locks


def test_only_one_option_at_a_time():
    with pytest.raises(SystemExit):
        parse("--collect", "--upgrade")
    for wrong in ("0", "7", "x", "-1"):
        with pytest.raises(SystemExit):
            parse("--attack", wrong)


def test_what_each_option_does():
    cfg = NightConfig(attack=False)
    assert cfg.dry_run
    night, parts, battles = night_cli.plan(parse(), cfg)
    assert night.dry_run and Part.BATTLE not in parts and Part.COLLECT in parts
    night, parts, _ = night_cli.plan(parse("--collect"), cfg)
    assert not night.dry_run and parts == {Part.COLLECT, Part.CART, Part.CLOCK}
    night, parts, _ = night_cli.plan(parse("--upgrade"), cfg)
    assert not night.dry_run and parts == {Part.UPGRADE, Part.LAB}
    night, parts, battles = night_cli.plan(parse("--attack", "2"), cfg)
    assert not night.dry_run and (parts, battles) == ({Part.BATTLE}, 2)
    assert night_cli.plan(parse("--dry-run"), NightConfig(dry_run=False))[0].dry_run


def test_as_shipped_it_sends_nothing(monkeypatch, capsys):
    game = NightGame()
    code, locks = call(monkeypatch, game)
    assert (code, locks, game.actions) == (0, ["Nachtwelt"], [])
    assert "night: dry_run" in capsys.readouterr().out


def test_collect_really_collects(monkeypatch, capsys):
    game = NightGame(outpost_bubble=False)
    code, _ = call(monkeypatch, game, "--collect")
    out = capsys.readouterr().out
    assert code == 0 and "night: done collected=elixir,gold,gem" in out
    assert game.place == "home" and game.bought == []


def test_a_trip_that_is_stuck_is_an_error(monkeypatch, capsys):
    code, _ = call(monkeypatch, NightGame(fault="no_return"), "--upgrade")
    assert code == 1 and "night: stuck" in capsys.readouterr().out


def test_look_sends_nothing_and_takes_no_lock(monkeypatch, capsys):
    game = NightGame()
    assert call(monkeypatch, game, "--look") == (0, [])
    assert "boat: True" in capsys.readouterr().out
    assert call(monkeypatch, NightGame(place="menu"), "--look")[0] == 0
    out = capsys.readouterr().out
    assert "star_laboratory x1 level=7 2000000 elixir too expensive" in out
    assert "botos_shack x1 level=? 1000 gem affordable new" in out
    assert game.actions == []


def test_battles_are_refused_until_there_are_some(monkeypatch):
    game = NightGame()
    monkeypatch.setattr(night_cli, "BATTLES", None)
    with pytest.raises(InputError, match="not available"):
        call(monkeypatch, game, "--attack", "1")
    assert game.actions == []


def test_read_describes_saved_frames(capsys, tmp_path):
    village = tmp_path / "village.png"
    cv2.imwrite(str(village), data("night/village.jpg"))
    names = ("dialog.png", "menu_lab.png")
    paths = [str(village), *(str(DATA_DIR / "night" / name) for name in names)]
    assert cli.main(["night", "--read", *paths]) == 0
    out = capsys.readouterr().out
    assert "builders=2/2 lab=1/1" in out and "elixir@" in out
    assert "upgrade: star_laboratory 7 for 2000000 elixir" in out
    assert "cannon_cart x1 level=13 no price - locked" in out


def test_the_summary_names_what_was_left():
    result = NightResult(NightStatus.DONE, upgrades=["cannon 6 for 1 gold"], notes=["wall: x"])
    text = night_cli.summary(result)
    assert "started: cannon 6 for 1 gold" in text and "left: wall: x" in text
