"""Whatever plays at home sails home when it finds the game in the night village."""

from datetime import datetime
from types import SimpleNamespace

import pytest
from conftest import REPO_ROOT
from fakes import FakeClock, FakeGame
from night_game import NightGame, close_to
from obstacles_game import CLASSIFIER
from supervisor_rig import Rig as SupervisorRig
from test_night_run import FakeFlow
from war_game import WAR_BUTTON, WarGame, inside
from wide_game import WideGame, wide_picture

from cocbot import cli, night_home, night_run, run_cli
from cocbot.account_run import detect_account
from cocbot.app_events import activity, news
from cocbot.config import load_config
from cocbot.control import RunControl
from cocbot.errors import CommandTimeout, SessionLocked
from cocbot.handlers import DryRunDevice
from cocbot.night_run import MAX_RETURNS, RETURN_PAUSE_S, NightReturn
from cocbot.night_view import find_boat, night_view
from cocbot.panel_log import LogEvent
from cocbot.screen_groups import NIGHT_SCREENS
from cocbot.state import GameState, Screen
from cocbot.supervisor import TickContext
from cocbot.vision import Classification
from cocbot.war_hand import WarHand, WarStatus, make_war_hand
from cocbot.war_list import TeamHand

HOME_RUNS = [
    ["--attack"],
    ["--attack", "--once"],
    ["--upgrade"],
    [],
    ["--ranked"],
    ["--ranked", "--once"],
]


def shipped_config():
    return load_config(REPO_ROOT / "config" / "default.toml")


def registry(tmp_path, clock, *argv):
    args = cli.build_parser().parse_args(["run", *argv])
    control = RunControl(tmp_path)
    return run_cli._run_registry(args, shipped_config(), CLASSIFIER, control, clock.sleep, clock)


def tick(handler, device, screen=Screen.NIGHT_VILLAGE, now=10.0, state=None):
    shown = Classification(screen, 1.0, ())
    handler(TickContext(device, FakeGame(), state or GameState(), None, shown, now))


# -- the runs --------------------------------------------------------------------------------


@pytest.mark.parametrize("argv", HOME_RUNS, ids=" ".join)
def test_every_run_at_home_has_the_way_home(tmp_path, clock, argv):
    found = registry(tmp_path, clock, *argv)
    handlers = [found.get(screen) for screen in NIGHT_SCREENS]
    assert all(isinstance(h.__self__, NightReturn) for h in handlers)
    assert len({id(h.__self__) for h in handlers}) == 1


@pytest.mark.parametrize("place", ["night", "bonus", "menu", "result"])
def test_a_farm_started_in_the_night_village_comes_home(tmp_path, place):
    game = NightGame(place=place)
    handler = registry(tmp_path, game.clock, "--attack").get(Screen.NIGHT_VILLAGE)
    tick(handler, game)
    assert game.place == "home" and handler.__self__.failed == 0
    # Nothing was collected or bought on the way.
    assert (game.gold, game.elixir, game.bought) == (1000, 1000, [])


def test_the_main_loop_brings_a_ranked_run_home(config, tmp_path):
    game = NightGame(place="bonus")
    rig = SupervisorRig(
        config, game.clock, classifier=CLASSIFIER, connects=[game],
        registry=registry(tmp_path, game.clock, "--ranked"),
    )  # fmt: skip
    rig.supervisor.startup()
    rig.tick()
    assert game.place == "home" and rig.supervisor.watchdog.game_restarts == 0


def test_a_dry_run_sends_nothing(tmp_path):
    game = NightGame(place="night")
    handler = registry(tmp_path, game.clock, "--attack").get(Screen.NIGHT_VILLAGE)
    tick(handler, DryRunDevice(game))
    assert game.actions == [] and handler.__self__.failed == 1


def test_the_night_run_keeps_its_own_way_home(tmp_path, clock, monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("a second way home was built")

    monkeypatch.setattr(run_cli, "add_way_home", refuse)
    cfg = night_home.NightConfig(enabled=True, dry_run=False)
    monkeypatch.setattr(night_run, "night_config", lambda path: cfg)
    found = registry(tmp_path, clock, "--night", "--night-farm")
    assert isinstance(found.get(Screen.NIGHT_VILLAGE).__self__, NightReturn)


def test_the_look_at_the_account_starts_at_home_too():
    game, seen = NightGame(place="night"), []

    def make_supervisor(found, _until):
        def run():
            seen.append(1)
            tick(found.get(Screen.NIGHT_VILLAGE), game)

        return SimpleNamespace(run=run)

    config = shipped_config()
    control = SimpleNamespace(step=lambda now, idle=False: None, holds=lambda s: False)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("cocbot.account_run.save_account", lambda *_: None)
        detect_account(
            config, CLASSIFIER, control, make_supervisor,
            sleep=game.clock.sleep, clock=game.clock, farms=True,
        )  # fmt: skip
    assert seen == [1] and game.place == "home"


def test_another_frame_size_has_no_way_home(config, clock):
    extra: dict = {}
    night_home.add_way_home(config, CLASSIFIER, extra, clock.sleep, clock)
    assert extra == {}


# -- the tries -------------------------------------------------------------------------------


def test_pauses_between_the_tries_and_a_clear_word_at_the_end(caplog):
    flow = FakeFlow(home=(False,))
    home, state = NightReturn(lambda _: flow), GameState()
    now, tries = 10.0, []
    for _ in range(100):
        before = flow.tidied
        tick(home.handle, None, now=now, state=state)
        if flow.tidied > before:
            tries.append(now)
        now += 2.0
    assert len(tries) == MAX_RETURNS
    assert all(b - a >= RETURN_PAUSE_S for a, b in zip(tries, tries[1:], strict=False))
    said = [r.getMessage() for r in caplog.records if "night_return_off" in r.getMessage()]
    assert len(said) == 1 and "take the boat home yourself" in said[0]
    # The watchdog has restarted the game: the tries begin again.
    state.total_game_restarts = 1
    tick(home.handle, None, now=now, state=state)
    assert flow.tidied == MAX_RETURNS + 1


def test_an_error_of_the_device_counts_but_a_locked_session_does_not():
    home, state = NightReturn(lambda _: FakeFlow(raises=SessionLocked("locked"))), GameState()
    for _ in range(MAX_RETURNS + 1):
        with pytest.raises(SessionLocked):
            tick(home.handle, None, state=state)
    assert home.failed == 0
    home = NightReturn(lambda _: FakeFlow(raises=CommandTimeout(["x"], 1.0)))
    with pytest.raises(CommandTimeout):
        tick(home.handle, None, state=state)
    tick(home.handle, None, state=state)  # the pause
    assert home.failed == 1


def test_the_window_says_what_to_do():
    event = LogEvent(datetime(2026, 12, 27), "WARNING", "night_return_off", {})
    assert "home village" in activity(event)
    assert news(event).group == "problem" and "home village" in news(event).text


# -- the clan war ----------------------------------------------------------------------------


class BothGames:
    """The night village first; once its boat has sailed, the game with the clan war."""

    def __init__(self, fault: str = "", place: str = "night") -> None:
        self.night = NightGame(place=place, fault=fault)
        self.war = WarGame(clock=self.night.clock)
        self.size = self.war.size

    @property
    def now(self):
        return self.war if self.night.place == "home" else self.night

    def __getattr__(self, name):
        return getattr(self.now, name)


def war_hand(game, kind=WarHand, dry_run=False, **more):
    clock = game.night.clock
    return make_war_hand(
        shipped_config(), CLASSIFIER, game, dry_run=dry_run, kind=kind,
        save=lambda _frame, _label: None, sleep=clock.sleep, clock=clock, **more,
    )  # fmt: skip


@pytest.mark.parametrize("place", ["night", "bonus"])
def test_a_war_job_sails_home_first(place):
    game = BothGames(place=place)
    assert war_hand(game).run().status is WarStatus.DONE
    assert inside(game.war.taps[0], WAR_BUTTON) and game.war.place == "village"


def test_a_war_job_that_does_not_get_home_says_so():
    game = BothGames(fault="no_return")
    result = war_hand(game, TeamHand).run()
    # The window: "The bot did not find the way home. Go back to your village ...".
    assert result.status is WarStatus.STUCK and "night village" in result.reason
    assert game.war.taps == [] and game.night.clock() < 600


def test_a_stop_ends_the_tries_of_a_war_job():
    game, asked = BothGames(fault="no_return"), []

    def halt():
        asked.append(1)
        return len(asked) > 1  # not yet when the job begins

    result = war_hand(game, halt=halt).run()
    assert result.status is WarStatus.STUCK and len(asked) == 2


def test_a_dry_war_job_sends_nothing():
    game = BothGames()
    assert war_hand(game, dry_run=True).run().status is WarStatus.DRY
    assert game.night.actions == [] and game.war.taps == []


# -- 16:9 ------------------------------------------------------------------------------------


class WideNight:
    """The real device on a 16:9 screen: the boat of the night village, then the village."""

    def __init__(self, config) -> None:
        self.game = WideGame(config, wide_picture("night_boat"))
        self.clock: FakeClock = self.game.clock
        self.taps = []

    def __getattr__(self, name):
        return getattr(self.game.device, name)

    def tap(self, point):
        self.taps.append(point)
        frame = self.game.device.screenshot()
        assert close_to(point, find_boat(frame, night_view(frame)), 6)
        assert self.game.tapped(point) is not None, "the tap did not arrive"
        self.game.show(wide_picture("back"))


@pytest.mark.parametrize("argv", [["--attack"], ["--ranked"]], ids=" ".join)
def test_the_boat_is_taken_on_a_wide_screen(window_config, tmp_path, argv):
    wide = WideNight(window_config)
    handler = registry(tmp_path, wide.clock, *argv).get(Screen.NIGHT_VILLAGE)
    tick(handler, wide)
    assert handler.__self__.failed == 0 and len(wide.taps) == 1
