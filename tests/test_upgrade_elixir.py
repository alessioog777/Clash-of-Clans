"""Walls paid with elixir: the choice of the storage, the drop button of the bar and the
elixir dialog, whose confirm needs ``upgrade/confirm_drop.png`` (cut live on 17.12.)."""

import logging
from dataclasses import replace

import frames
import pytest
import upgrade_rig as rig
from fakes import FakeClock

from cocbot import cli
from cocbot.state import GameState, Resources, Screen
from cocbot.supervisor import TickContext
from cocbot.upgrade import UpgradeStatus, WallCursor
from cocbot.upgrade_cli import describe
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_X_POINT
from cocbot.upgrade_run import Upgrader, load_upgrade_files, warn_missing_confirm_icons
from cocbot.upgrade_storage import choose_storage
from cocbot.upgrade_vision import (
    DIALOG_REASONS,
    confirm_icon_exists,
    dialog_verdict,
    eligible_button,
    find_bar_buttons,
)
from cocbot.vision import Classification

FULLER = rig.CAPACITY
LESS_FULL = int(rig.CAPACITY * 0.97)
HALF = rig.CAPACITY // 2


@pytest.fixture
def cfg(window_config):
    return rig.upgrade_config(window_config, resources=("gold", "elixir"))


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot.upgrade")
    return caplog


@pytest.fixture
def drop(tmp_path, monkeypatch):
    """A confirm_drop.png template (cut from the rig's synthetic drop)."""
    monkeypatch.setattr(
        "cocbot.upgrade_vision.TEMPLATES_DIR", rig.drop_template(tmp_path / "templates")
    )
    assert confirm_icon_exists("elixir")


@pytest.fixture
def no_drop(tmp_path, monkeypatch):
    """The shipped templates without confirm_drop.png: the elixir confirm fails safe."""
    directory = rig.drop_template(tmp_path / "templates")
    (directory / "upgrade" / "confirm_drop.png").unlink()
    monkeypatch.setattr("cocbot.upgrade_vision.TEMPLATES_DIR", directory)
    assert not confirm_icon_exists("elixir")


def run(cfg, game, **kwargs):
    upgrade = rig.make(cfg, game, FakeClock(), frames.shipped_classifier(), **kwargs)
    return upgrade, upgrade.run()


def _events(caplog, event):
    return [r.getMessage() for r in caplog.records if f"event={event}" in r.getMessage()]


# -- the storage -------------------------------------------------------------------------


def test_the_fuller_storage_pays_and_a_tie_keeps_the_order_of_the_config(cfg):
    farm, cap = cfg.farm, 1_500_000
    both = ("gold", "elixir")
    assert choose_storage({"gold": LESS_FULL, "elixir": FULLER}, both, farm, cap).resource == (
        "elixir"
    )
    assert choose_storage({"gold": FULLER, "elixir": LESS_FULL}, both, farm, cap).resource == (
        "gold"
    )
    assert choose_storage({"gold": FULLER, "elixir": FULLER}, both, farm, cap).resource == "gold"
    tie = choose_storage({"gold": FULLER, "elixir": FULLER}, ("elixir", "gold"), farm, cap)
    assert (tie.resource, tie.value, tie.capacity) == ("elixir", FULLER, rig.CAPACITY)
    none = choose_storage({"gold": HALF, "elixir": None}, both, farm, cap)
    assert none.resource is None
    assert none.why == f"gold {HALF} is not full; the elixir counter was not read twice alike"


def test_no_input_when_neither_storage_is_full(cfg):
    game = rig.Game(gold=HALF, elixir=HALF)
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.SKIPPED
    assert result.reason == f"gold {HALF} is not full; elixir {HALF} is not full"
    assert result.resource == "-"
    assert (game.taps, game.wheels) == ([], [])


def test_gold_is_spent_when_gold_is_fuller(cfg, logs):
    game = rig.Game(gold=FULLER, elixir=LESS_FULL)
    _, result = run(cfg, game)
    assert (result.status, result.resource, result.spent) == (
        UpgradeStatus.DONE,
        "gold",
        rig.PRICE,
    )
    assert rig.GOLD_BUTTON in game.taps and rig.ELIXIR_BUTTON not in game.taps
    assert (game.gold, game.elixir) == (FULLER - rig.PRICE, LESS_FULL)
    assert "resource=gold" in _events(logs, "upgrade_decision")[0]


# -- the bar -----------------------------------------------------------------------------


def test_on_the_live_bar_the_drop_pays_elixir_and_the_coin_gold():
    frame = rig.put_bar(rig.home(), "bar_live12", frames.Point(280, 515))
    coin, drop, blue = find_bar_buttons(frame)
    assert (coin.eligible_for("gold"), coin.eligible_for("elixir")) == (True, False)
    assert (drop.eligible_for("gold"), drop.eligible_for("elixir")) == (False, True)
    assert not any(blue.eligible_for(name) for name in ("gold", "elixir", "dark_elixir"))
    assert eligible_button(frame, "elixir") == (drop, "")
    assert eligible_button(frame, "gold") == (coin, "")
    assert drop.centre == rig.ELIXIR_BUTTON


def _red(*buttons):
    def bar():
        frame = rig.selected(elixir=FULLER)
        for centre in buttons:
            frame[555:580, centre.x - 52 : centre.x - 12] = (40, 40, 220)
        return frame

    return bar


def test_a_wall_without_an_elixir_button_but_with_a_gold_one_stays_usable(cfg):
    game = rig.Game(gold=LESS_FULL, elixir=FULLER, frames={"selected": _red(rig.ELIXIR_BUTTON)})
    cursor = WallCursor(("w1",))
    _, result = run(cfg, game, cursor=cursor)
    assert (result.status, result.reason) == (
        UpgradeStatus.SKIPPED,
        "wall w1 shows no elixir button",
    )
    assert game.taps == [rig.WALL_POINT, rig.DESELECT_POINT]
    assert cursor.dead == set()


def test_a_wall_without_a_button_of_any_configured_resource_is_dead_the_second_time(cfg):
    red = _red(rig.ELIXIR_BUTTON, rig.GOLD_BUTTON)
    game = rig.Game(gold=LESS_FULL, elixir=FULLER, frames={"selected": red})
    upgrade, result = run(cfg, game, wall="w1")
    assert (result.status, result.reason) == (
        UpgradeStatus.SKIPPED,
        "wall w1 showed no elixir button",
    )
    assert upgrade.cursor.dead == set()
    game = rig.Game(gold=LESS_FULL, elixir=FULLER, frames={"selected": red})
    run(cfg, game, wall="w1", cursor=upgrade.cursor)
    assert upgrade.cursor.dead == {"w1"}


# -- the dialog --------------------------------------------------------------------------


def test_the_elixir_dialog_fails_safe_without_the_drop_template(no_drop):
    assert not confirm_icon_exists("elixir")
    assert "confirm_icon" in DIALOG_REASONS and "confirm_coin" not in DIALOG_REASONS
    verdict = dialog_verdict(rig.elixir_dialog(), "elixir", cost_cap=1_500_000, storage=FULLER)
    assert (verdict.ok, verdict.reason) == (False, "confirm_icon")


def test_without_the_drop_template_the_elixir_dialog_is_closed_and_captured(cfg, logs, no_drop):
    game = rig.Game(gold=LESS_FULL, elixir=FULLER)
    _, result = run(cfg, game)
    assert (result.status, result.reason, result.resource) == (
        UpgradeStatus.ABORTED,
        "dialog check confirm_icon",
        "elixir",
    )
    assert game.taps == [rig.WALL_POINT, rig.ELIXIR_BUTTON, DIALOG_X_POINT, rig.DESELECT_POINT]
    assert CONFIRM_POINT not in game.taps
    assert (game.gold, game.elixir, result.spent) == (LESS_FULL, FULLER, 0)
    assert ("capture", "upgrade_dialog_confirm_icon") in game.actions
    decision = _events(logs, "upgrade_decision")[0]
    assert f"resource=elixir elixir={FULLER} capacity={rig.CAPACITY}" in decision
    assert "resource=elixir" in _events(logs, "upgrade_end")[0]


def test_with_the_drop_template_a_full_elixir_storage_pays_one_wall(cfg, drop, logs):
    game = rig.Game(gold=LESS_FULL, elixir=FULLER)
    _, result = run(cfg, game)
    assert (result.status, result.resource, result.price, result.spent) == (
        UpgradeStatus.DONE,
        "elixir",
        rig.PRICE,
        rig.PRICE,
    )
    assert game.taps == [rig.WALL_POINT, rig.ELIXIR_BUTTON, CONFIRM_POINT, rig.DESELECT_POINT]
    assert (game.gold, game.elixir) == (LESS_FULL, FULLER - rig.PRICE)
    assert ("capture", "upgrade_dialog_confirm_icon") not in game.actions
    paid = _events(logs, "upgrade_paid")
    assert paid == [
        f"event=upgrade_paid resource=elixir price={rig.PRICE} elixir={FULLER - rig.PRICE}"
    ]


def test_a_wrong_elixir_drop_is_unverified(cfg, drop):
    game = rig.Game(gold=LESS_FULL, elixir=FULLER, price=rig.PRICE + 1)
    _, result = run(cfg, game)
    assert result.status is UpgradeStatus.UNVERIFIED
    assert result.reason == f"elixir dropped by {rig.PRICE + 1}, not by the price {rig.PRICE}"
    assert (result.spent, game.taps.count(CONFIRM_POINT)) == (0, 1)


def test_the_gold_dialog_is_never_confirmed_as_an_elixir_one(cfg, drop):
    # The bar's drop button opens a dialog that shows the coin: the icon check refuses it.
    game = rig.Game(gold=LESS_FULL, elixir=FULLER, frames={"dialog": rig.dialog})
    _, result = run(cfg, game)
    assert (result.status, result.reason) == (UpgradeStatus.ABORTED, "dialog check confirm_icon")
    assert CONFIRM_POINT not in game.taps


def test_a_forced_resource_is_used_whatever_the_config_says(window_config, drop):
    cfg = rig.upgrade_config(window_config)
    assert cfg.upgrade.resources == ("gold",)
    game = rig.Game(gold=FULLER, elixir=LESS_FULL)
    _, result = run(cfg, game, resource="elixir")
    assert (result.status, result.resource) == (UpgradeStatus.DONE, "elixir")
    assert game.elixir == LESS_FULL - rig.PRICE


# -- run and command ---------------------------------------------------------------------


def test_a_run_waits_for_any_configured_storage_to_be_full(cfg):
    cfg = replace(cfg, village=replace(cfg.village, settle_s=3.0))
    upgrader = Upgrader(cfg, lambda device: None, None, cost_cap=1_500_000)

    def not_now(**values):
        game_state = GameState(resources=Resources(**values))
        game_state.update_screen(Screen.VILLAGE, 1.0, 0.0)
        ctx = TickContext(
            None, None, game_state, None, Classification(Screen.VILLAGE, 1.0, ()), 100.0
        )
        return upgrader.not_now(ctx)

    assert not_now(gold=HALF, elixir=FULLER) is None
    assert not_now(gold=None, elixir=FULLER) is None
    assert not_now(gold=HALF, elixir=HALF) == "not_full"
    assert not_now(gold=None, elixir=HALF) == "not_full"
    assert not_now() == "resources_unknown"
    assert not_now(gold=HALF, dark_elixir=FULLER) == "not_full"


def test_a_missing_drop_template_is_warned_about_once_at_the_start(logs, no_drop):
    warn_missing_confirm_icons(("gold", "elixir"))
    warnings = _events(logs, "upgrade_confirm_icon_missing")
    assert len(warnings) == 1 and "resource=elixir" in warnings[0]
    warn_missing_confirm_icons(("gold",))
    assert len(_events(logs, "upgrade_confirm_icon_missing")) == 1


def test_read_prints_every_button_and_dialog_per_resource(cfg):
    files = load_upgrade_files(cfg)
    lines = describe(rig.selected(), cfg, frames.shipped_classifier(), files)
    assert "bar button at 652,603: bg=beige icon=coin price=white gold=yes elixir=no" in lines
    assert "bar button at 759,603: bg=beige icon=drop price=white gold=no elixir=yes" in lines
    assert "bar choice gold: 652,603" in lines
    assert "bar choice elixir: 759,603" in lines
    lines = describe(rig.dialog(), cfg, frames.shipped_classifier(), files)
    assert lines[-2:] == [
        "dialog gold: ok price=250000 cost_cap=1500000",
        "dialog elixir: failed (confirm_icon) price=- cost_cap=1500000",
    ]


def test_the_parser_takes_a_forced_resource():
    parsed = cli.build_parser().parse_args(["upgrade", "--resource", "elixir"])
    assert parsed.resource == "elixir"
    assert cli.build_parser().parse_args(["upgrade"]).resource is None
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["upgrade", "--resource", "dark_elixir"])


def test_the_live_elixir_dialog_is_confirmed_for_elixir_only():
    # The price and drop of the live dialog of 17.12. (wall to level 13, 750 000 elixir;
    # the shipped drop was cut from it) on the English dialog e08.
    frame = rig.dialog(lower="dialog_lower_elixir_e08")
    elixir = dialog_verdict(frame, "elixir", cost_cap=1_000_000, storage=rig.CAPACITY)
    assert (elixir.ok, elixir.price) == (True, 750_000)
    assert dialog_verdict(frame, "gold", cost_cap=1_000_000, storage=rig.CAPACITY).reason == (
        "confirm_icon"
    )
    assert not dialog_verdict(rig.dialog(), "elixir", cost_cap=1_000_000, storage=rig.CAPACITY).ok
