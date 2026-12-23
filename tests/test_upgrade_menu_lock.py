"""The builder menu under a locked Windows session: the call ends without a confirm sent
while locked, the menu is not stopped for the run, the lock counts toward no limit, and
the menu runs again after the unlock (live: "the menu did not open (the screen is
village)" stopped the menu for the run while Windows was locked)."""

from dataclasses import replace

import menu_game as mg
import pytest
from supervisor_rig import Rig as SupervisorRig
from supervisor_rig import events
from test_hud_zoom import NO_DARK, READABLE, WHEEL, bench, classifier, layout  # noqa: F401
from test_upgrade_menu_flow import captures, flow, king_config, menu_config, swipes
from test_upgrade_menu_run import DONE, NOTHING
from test_upgrade_menu_run import Rig as MenuRig

from cocbot.errors import SessionLocked
from cocbot.supervisor import HandlerRegistry
from cocbot.upgrade_layout import CONFIRM_POINT
from cocbot.upgrade_menu_points import OPEN_POINT
from cocbot.upgrade_menu_run import run_menu
from cocbot.upgrade_result import MenuLocked, MenuResult, UpgradeStatus


def locked_error() -> SessionLocked:
    return SessionLocked("the Windows session is locked (input desktop is 'Winlogon')")


class Session:
    """``game`` behind a Windows session as ``WindowDevice`` sees it: once locked (from
    the start, or when ``lock_on(kind)`` says so before an input) every tap, swipe and
    wheel turn is refused with ``SessionLocked`` before it reaches the game."""

    def __init__(self, game: mg.MenuGame, *, locked=False, lock_on=None) -> None:
        self.game = game
        self.size = game.size
        self.locked = locked
        self._lock_on = lock_on or (lambda kind: False)
        self.refused: list[tuple] = []

    def screenshot(self):
        return self.game.screenshot()

    def session_locked(self) -> bool:
        return self.locked

    def _input(self, kind: str, *args) -> None:
        if not self.locked and self._lock_on(kind):
            self.locked = True
        if self.locked:
            self.refused.append((kind, *args))
            raise locked_error()
        getattr(self.game, kind)(*args)

    def tap(self, point) -> None:
        self._input("tap", point)

    def swipe(self, start, end, duration_ms=300) -> None:
        self._input("swipe", start, end, duration_ms)

    def wheel(self, point, notches) -> None:
        self._input("wheel", point, notches)


def call(config, game, session, **kwargs):
    return run_menu(flow(config, game, device=session, **kwargs), session)


# -- the call ----------------------------------------------------------------------------


def test_a_session_locked_before_the_menu_opens_sends_nothing(window_config):
    game = mg.MenuGame()
    session = Session(game, locked=True)
    with pytest.raises(MenuLocked) as caught:
        call(king_config(window_config), game, session)
    assert not caught.value.confirmed and caught.value.result.taps == ()
    assert session.refused == [("tap", OPEN_POINT)]
    assert game.inputs == [] and game.state == "home"


def test_a_lock_while_the_list_is_read_ends_the_call_without_a_confirm(window_config):
    game = mg.MenuGame()
    # The second swipe down meets the lock.
    session = Session(game, lock_on=lambda kind: kind == "swipe" and len(swipes(game)) == 1)
    with pytest.raises(MenuLocked) as caught:
        call(king_config(window_config), game, session)
    assert caught.value.result.taps == ("menu_open", "menu_page")
    assert not caught.value.confirmed and caught.value.result.status is UpgradeStatus.ABORTED
    assert [kind for kind, *_ in session.refused] == ["swipe"]
    assert CONFIRM_POINT not in game.taps and game.state == "menu"


def test_a_lock_on_the_dialog_never_lets_the_confirm_out(window_config):
    game = mg.MenuGame()
    session = Session(game, lock_on=lambda kind: game.state == "dialog")
    with pytest.raises(MenuLocked) as caught:
        call(king_config(window_config), game, session)
    # The confirm was the first input on the dialog: refused, nothing was paid.
    assert session.refused == [("tap", CONFIRM_POINT)]
    assert CONFIRM_POINT not in game.taps
    assert not caught.value.confirmed and "menu_confirm" not in caught.value.result.taps
    assert (game.dark, game.free, game.state) == (mg.DARK, 5, "dialog")
    assert caught.value.result.item == "barbarian_king"


def test_a_lock_after_the_confirm_reports_the_confirm(window_config):
    game = mg.MenuGame()
    # Paid (one builder fewer): the closing taps meet the lock.
    session = Session(game, lock_on=lambda kind: game.free == 4)
    with pytest.raises(MenuLocked) as caught:
        call(king_config(window_config), game, session)
    assert caught.value.confirmed and game.taps.count(CONFIRM_POINT) == 1
    assert game.dark == mg.DARK - 29_000 and session.refused


def test_a_tap_the_locked_game_swallowed_is_the_lock_not_a_failure(window_config):
    # The live incident: the open tap went out as the session locked, the game ignored
    # it and the menu "did not open (the screen is village)".
    game = mg.MenuGame()
    session = Session(game)

    def swallowed(point):
        game.actions.append(("tap", point))
        session.locked = True

    game.tap = swallowed
    with pytest.raises(MenuLocked) as caught:
        call(menu_config(window_config), game, session)
    assert caught.value.result.status is UpgradeStatus.ABORTED
    assert "did not open (the screen is village)" in caught.value.result.reason
    assert "did not open" in str(caught.value) and not caught.value.confirmed


def test_the_same_failure_without_a_lock_stays_a_failure(window_config):
    game = mg.MenuGame()
    game.tap = lambda point: game.actions.append(("tap", point))
    result = call(menu_config(window_config), game, Session(game))
    assert result.status is UpgradeStatus.ABORTED and "did not open" in result.reason


class Probed:
    """The game with inputs passing through, while the probe reports a locked session."""

    def __init__(self, game) -> None:
        self.game = game

    def __getattr__(self, name):
        return getattr(self.game, name)

    def session_locked(self) -> bool:
        return True


def test_a_failed_payment_stands_whatever_the_lock_says(window_config):
    game = mg.MenuGame(after="unknown", unknown_looks=16)
    result = call(king_config(window_config), game, Probed(game))
    assert result.status is UpgradeStatus.STOP_SUPERVISED
    assert captures(game) == ["menu_after_confirm"]


# -- the scheduler and the wall path -----------------------------------------------------


def interrupted(**result) -> MenuLocked:
    taps = ("menu_open", "menu_page")
    partial = MenuResult(UpgradeStatus.ABORTED, taps=taps, **result)
    return MenuLocked("the Windows session is locked", partial)


@pytest.mark.parametrize("error", [interrupted(), locked_error()], ids=["menu", "plain"])
def test_a_locked_call_does_not_stop_the_menu_and_runs_again_after_the_unlock(window_config, error):
    rig = MenuRig(window_config, error, DONE, menu_max_total=1, menu_max_per_hour=1)
    with pytest.raises(SessionLocked):
        rig.tick(100.0)
    menu = rig.scheduler
    assert (menu.stopped, rig.upgrader.stopped) == (None, None)
    # Neither a purchase nor a start: no limit and no interval holds the next call.
    assert (menu.purchases, menu.started) == ([], [])
    # After the unlock (the supervisor settles the village again).
    rig.tick(130.0)
    assert len(rig.menu_calls.devices) == 2 and menu.purchases == [130.0]


def test_a_confirm_sent_before_the_lock_counts_toward_the_limits(window_config):
    error = interrupted(kind="wall", item="wall")
    error.result = replace(error.result, taps=(*error.result.taps, "menu_confirm"))
    rig = MenuRig(window_config, error, NOTHING, menu_walls=True, walls_max_per_hour=1)
    with pytest.raises(MenuLocked):
        rig.tick(100.0)
    menu = rig.scheduler
    assert menu.wall_buys == [100.0] and menu.stopped is None
    # The wall counts toward the menu's wall limits only; the counters are stale.
    assert menu.purchases == [] and rig.upgrader.upgraded == []
    assert rig.state.resources.gold is None
    rig.refill()
    rig.tick(200.0)
    # The wall hour limit is reached: the next call may buy no wall.
    assert rig.menu_calls.walls == [1, 0]


def test_a_ring_used_before_the_lock_counts_toward_the_wall_limits(window_config):
    # A ring spends no resource and sends no confirm: its wall still counts.
    error = interrupted(kind="wall", item="wall", walls=1, rings=1)
    error.result = replace(
        error.result,
        taps=(*error.result.taps, "menu_entry", "menu_wall_ring", "menu_ring_confirm",
              "menu_ring_use"),
    )  # fmt: skip
    assert error.confirmed
    rig = MenuRig(window_config, error, NOTHING, menu_walls=True, walls_max_per_hour=1)
    with pytest.raises(MenuLocked):
        rig.tick(100.0)
    menu = rig.scheduler
    assert menu.wall_buys == [100.0] and menu.started == [100.0] and menu.purchases == []
    rig.refill()
    rig.tick(200.0)
    assert rig.menu_calls.walls == [1, 0]


@pytest.mark.parametrize("confirmed", [True, False], ids=["confirmed", "not-confirmed"])
def test_a_locked_call_hands_its_free_builders_only_after_a_confirm(window_config, confirmed):
    # The merge of the lock handling and the free-builders hint: the hint of a call the
    # lock ended is kept exactly when its confirm went out, as for an unlocked call.
    error = interrupted(builders=1)
    if confirmed:
        error.result = replace(error.result, taps=(*error.result.taps, "menu_confirm"))
    rig = MenuRig(window_config, error, NOTHING)
    with pytest.raises(MenuLocked):
        rig.tick(100.0)
    assert rig.upgrader.take_free_builders() == (1 if confirmed else None)
    assert rig.upgrader.take_free_builders() is None


def test_an_unconfirmed_call_leaves_no_free_builders_hint(window_config):
    rig = MenuRig(window_config, replace(NOTHING, builders=2))
    rig.tick(100.0)
    assert rig.upgrader.free_builders is None


def test_the_supervisor_pauses_on_a_locked_menu_call(fast, clock, supervisor_logs):
    def handler(ctx):
        raise interrupted()

    rig = SupervisorRig(fast, clock, registry=HandlerRegistry(default=handler))
    rig.supervisor.startup()
    rig.tick()
    assert len(events(supervisor_logs, "routine_interrupted")) == 1
    assert events(supervisor_logs, "handler_error") == []


# -- the HUD zoom ------------------------------------------------------------------------


def test_a_refused_hud_zoom_is_due_again_after_the_unlock(bench):  # noqa: F811
    b = bench(device_frames=[NO_DARK, READABLE])
    turned = b.fake.wheel

    def refused(point, notches):
        raise locked_error()

    b.fake.wheel = refused
    with pytest.raises(SessionLocked):
        b.run(NO_DARK, 10.0)
    assert b.wheels == []
    # Unlocked a moment later: the turn does not wait for the interval.
    b.fake.wheel = turned
    b.run(NO_DARK, 12.0)
    assert b.wheels == [WHEEL]
