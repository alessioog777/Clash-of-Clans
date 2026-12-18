"""``cocbot upgrade --menu [--decide-only]``: one call of the builder-menu routine."""

from dataclasses import replace

import frames
import menu_game as mg
import pytest
import upgrade_rig as ur
from fakes import FakeClock
from test_upgrade_cli import Lock, args

from cocbot import cli
from cocbot.errors import InputError
from cocbot.upgrade_cli import cmd_upgrade
from cocbot.upgrade_layout import CONFIRM_POINT
from cocbot.upgrade_menu_points import OPEN_POINT

PRIORITY = frames.REPO_ROOT / "config" / "upgrade_priority.toml"


@pytest.fixture
def stamps(monkeypatch):
    # The game writes its counters and builders into the frame; the routine reads them.
    monkeypatch.setattr(
        "cocbot.upgrade_menu_run.read_hud",
        lambda frame, counters, screen: mg.read_hud(frame, screen),
    )
    monkeypatch.setattr("cocbot.upgrade_menu_run.read_builders", mg.read_builders)


def config(window_config, **menu):
    base = ur.upgrade_config(window_config)
    settings = {"priority_file": PRIORITY, **menu}
    return replace(base, upgrade=replace(base.upgrade, menu=replace(base.upgrade.menu, **settings)))


def run(cfg, game, capsys, **values):
    clock = FakeClock()
    lock = Lock()
    namespace = args(**{"menu": True, "decide_only": False, **values})
    code = cmd_upgrade(
        namespace, cfg, frames.shipped_classifier(), lambda: game, lock, clock.sleep, clock
    )
    return code, capsys.readouterr().out, lock


def test_the_parser_knows_menu_and_decide_only():
    parsed = cli.build_parser().parse_args(["upgrade", "--menu", "--decide-only"])
    assert (parsed.menu, parsed.decide_only) == (True, True)
    parsed = cli.build_parser().parse_args(["upgrade"])
    assert (parsed.menu, parsed.decide_only) == (False, False)


@pytest.mark.parametrize(
    "values",
    [{"decide_only": True}, {"menu": True, "wall": "w1"}, {"menu": True, "resource": "gold"}],
)
def test_wrong_combinations_are_refused(window_config, values):
    namespace = args(**{"menu": False, "decide_only": False, **values})
    clock = FakeClock()
    with pytest.raises(InputError):
        cmd_upgrade(
            namespace,
            config(window_config),
            frames.shipped_classifier(),
            lambda: None,
            Lock(),
            clock.sleep,
            clock,
        )


def test_a_menu_that_is_not_enabled_only_decides(window_config, capsys, stamps):
    game = mg.MenuGame()
    code, out, lock = run(config(window_config, enabled=False, decide_only=False), game, capsys)
    assert code == 0 and out.startswith("skipped: item=cannon kind=building")
    assert "decide_only" in out and CONFIRM_POINT not in game.taps
    assert (game.state, lock.held) == ("home", ["upgrading"])


def test_menu_buys_when_enabled_and_decide_only_forces_a_decision(window_config, capsys, stamps):
    # A second busy hero allowed: the king (the game's hero dialog, e05) comes first.
    cfg = config(window_config, enabled=True, decide_only=False, heroes_max_busy=2)
    game = mg.MenuGame()
    code, out, _ = run(cfg, game, capsys, decide_only=True)
    assert code == 0 and out.startswith("skipped:") and CONFIRM_POINT not in game.taps
    game = mg.MenuGame()
    code, out, _ = run(cfg, game, capsys)
    assert code == 0 and out.startswith("done: item=barbarian_king kind=hero price=29000")
    assert game.taps.count(CONFIRM_POINT) == 1 and game.state == "home"


def test_menu_exit_code_and_dry_run(window_config, capsys, stamps):
    cfg = config(window_config, enabled=True, decide_only=False, heroes_max_busy=2)
    code, out, _ = run(cfg, mg.MenuGame(after="unpaid"), capsys)
    assert code == 3 and out.startswith("unverified:")
    game = mg.MenuGame()
    code, out, _ = run(cfg, game, capsys, dry_run=True)
    assert code == 0 and out.startswith("dry_run:") and game.inputs == []
    assert ("screenshot",) in game.actions and OPEN_POINT not in game.taps
