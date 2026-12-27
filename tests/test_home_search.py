"""The search for an opponent at home that does not end: "Return Home" of the clouds."""

import logging
from dataclasses import dataclass, replace

import cv2
import frames
import numpy as np
import pytest
from frames import REPO_ROOT, data, shipped_classifier
from ranked_rig import RankedRig, RankedSim, wire
from scout_rig import GameSim, shown
from scout_rig import shipped_classifier as cached
from test_farm import Attacks, Harness, farm_cfg, messages
from test_farm_backoff import done, free
from wide_game import SMALL, TAKEN, WideGame, wide_picture

from cocbot import account_run, run_cli, scaled
from cocbot.attack import AttackResult, AttackStatus
from cocbot.config import load_config
from cocbot.farm import NO_OPPONENT_WAITS_S, ONCE_TRIES, ONCE_WAIT_S, Farm
from cocbot.farm_results import no_opponent
from cocbot.geometry import Point, Region, Size
from cocbot.handlers import DryRunDevice
from cocbot.scout import Scout, ScoutResult, ScoutStatus
from cocbot.scout_home import MAX_HOME_WAIT_S, STRAY_S, StrayClouds
from cocbot.scout_layout import contains
from cocbot.scout_tap import LEAVE_PAUSE_S, MAX_LEAVES
from cocbot.search_home import home_button
from cocbot.state import GameState, Screen
from cocbot.supervisor import TickContext
from cocbot.vision import Classification

# By hand, in the 16:10 picture and in the one of 1613x907.
BUTTON = Region(17, 624, 113, 113)
WIDE_BUTTON = Region(21, 755, 136, 135)
WAYS = [cv2.INTER_LINEAR, cv2.INTER_AREA, cv2.INTER_CUBIC]
WAY_IN = ["attack", "find_match", "start_search"]


@pytest.fixture
def page():
    return data("en/clouds_button.webp").copy()


def faded(page, share):
    """The button ``share`` of the way in: mixed with the white of the clouds."""
    part = page[BUTTON.y - 5 :, : BUTTON.x + BUTTON.w + 5]
    part[:] = (part * share + 245 * (1 - share)).astype(np.uint8)
    return page


# -- the button is known --------------------------------------------------------------------------


def test_the_button_is_found_on_the_clouds(page):
    assert shipped_classifier().classify(page).screen is Screen.ATTACK_SEARCH
    assert contains(BUTTON, home_button(page))


@pytest.mark.parametrize("share", [0.0, 0.5, 0.75])
def test_a_button_that_still_fades_in_is_not_lit(page, share):
    assert home_button(faded(page, share)) is None


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("height", [675, 900, 1050])
def test_the_button_is_found_in_a_window_of_another_size(page, height, way):
    other = cv2.resize(page, (height * 8 // 5, height), interpolation=way)
    with scaled.reading_scaled():
        frame = cv2.resize(other, (1200, 750), interpolation=cv2.INTER_AREA)
        assert contains(BUTTON, home_button(frame))


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("size", [TAKEN, Size(1366, 768), SMALL], ids=str)
def test_the_button_is_tapped_in_a_16_9_window(window_config, size, way):
    game = WideGame(window_config, wide_picture("clouds_button", size, way))
    frame = game.device.screenshot()
    assert shipped_classifier().classify(frame).screen is Screen.ATTACK_SEARCH
    at, unit = game.tapped(home_button(frame)), size.height / TAKEN.height
    assert contains(WIDE_BUTTON, Point(round(at.x / unit), round(at.y / unit)))


def test_clouds_without_the_button_and_other_screens_have_none(window_config):
    game = WideGame(window_config, wide_picture("clouds"))
    others = [
        game.device.screenshot(), frames.clouds_frame(1), frames.village_frame(1),
        frames.enemy_frame(1), frames.enemy_frame(1, battle=True), frames.army_window_frame(1),
    ]  # fmt: skip
    assert [home_button(frame) for frame in others] == [None] * len(others)


# -- one search -----------------------------------------------------------------------------------


class CloudGame(GameSim):
    """The game with the button in the clouds of a search, lit after ``lit_s``."""

    def __init__(self, clock, **kwargs) -> None:
        super().__init__(clock, **kwargs)
        self.page = shown(data("en/clouds_button.webp"))
        self.lit_s = 5.0
        # So many taps on "Return Home" do nothing.
        self.deaf = 0
        # The number of searches that find a village; the ones after them find none.
        self.finds = 0
        # The village appears together with the tap.
        self.late = False
        self.leaves: list[float] = []

    def _settle(self) -> None:
        self.search_never_ends = self.gold_spent > 1100 * self.finds
        super()._settle()

    def screenshot(self):
        frame = super().screenshot()
        lit = self.state == "searching" and self.state_age >= self.lit_s
        return self.page if lit else frame

    def tap(self, point) -> None:
        self._settle()
        if self.state != "searching":
            return super().tap(point)
        assert contains(BUTTON, point) and self.state_age >= self.lit_s
        self.leaves.append(self._clock.now)
        if self.late:
            self.enemy_index += 1
            self._enter("scout")
        elif len(self.leaves) > self.deaf:
            self._enter("going_home")


@pytest.fixture
def game(clock):
    return CloudGame(clock)


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def scout(config, game, clock, device=None):
    return Scout(
        config.scout, frames.shipped_scout_layout(), cached(), device or game,
        sleep=game.sleep, clock=clock,
    )  # fmt: skip


def test_an_endless_search_is_left_and_the_village_is_back(config, game, clock):
    result = scout(config, game, clock).run(2)
    assert (result.status, result.home, result.no_enemy) == (ScoutStatus.ABORTED, True, True)
    assert game.pressed == WAY_IN and game.state == "village" and game.map_taps == []
    (left,) = game.leaves
    assert 0 <= left - result.taps[2].at - config.scout.search_timeout_s < 3


def test_a_search_after_next_is_left_too(config, game, clock):
    game.finds = 1
    result = scout(config, game, clock).run(5)
    assert result.no_enemy and result.home and len(result.enemies) == 1
    assert game.pressed == [*WAY_IN, "next"] and len(game.leaves) == 1


def test_a_search_that_ends_in_time_is_left_alone(config, game, clock):
    """Longer than the longest one that was ever seen, with the button lit."""
    game.finds, game.clouds_s = 99, 30.0
    result = scout(config, game, clock).run(1)
    assert result.status is ScoutStatus.DONE and len(result.enemies) == 2
    assert game.leaves == [] and not result.no_enemy


@pytest.fixture
def unknown_villages(game):
    """The classifier knows no enemy village of this game."""
    game.finds, real = 99, game.screenshot

    def screenshot():
        frame = real()
        return np.full_like(frame, 90) if game.state in ("scout", "battle") else frame

    game.screenshot = screenshot


def attacked(result: ScoutResult) -> AttackResult:
    return AttackResult(
        AttackStatus.ABORTED, result.reason, result.home, result.left_on, scout=result
    )


def test_a_village_that_is_not_recognised_is_not_a_search_without_opponent(
    config, game, clock, unknown_villages
):
    result = scout(config, game, clock).run(2)
    assert game.state == "battle" and "no enemy village" in result.reason
    assert not result.no_enemy and result.left_on is Screen.UNKNOWN
    h = harness(attacked(result))
    h.tick(100.0)
    assert h.farm.broken_off == 1 and h.attacked == 1


def test_a_village_not_recognised_at_the_very_end_is_none_either(
    config, game, clock, unknown_villages
):
    """The clouds went away just before the search was given up."""
    game.clouds_s, game.lit_s = config.scout.search_timeout_s - 1.0, 99.0
    result = scout(config, game, clock).run(2)
    assert result.no_enemy and result.left_on is Screen.UNKNOWN
    assert not no_opponent(attacked(result))


def test_a_single_unknown_frame_at_the_end_are_still_the_clouds(config, game, clock):
    real, timeout = game.screenshot, config.scout.search_timeout_s

    def screenshot():
        frame = real()
        hidden = game.state == "searching" and timeout - 1 <= game.state_age <= timeout + 1
        return np.full_like(frame, 90) if hidden else frame

    game.screenshot = screenshot
    result = scout(config, game, clock).run(2)
    assert result.no_enemy and result.home and no_opponent(attacked(result))


def test_a_village_that_appears_with_the_tap_is_left_by_end_battle(config, game, clock):
    game.late = True
    result = scout(config, game, clock).run(2)
    assert result.home and result.no_enemy and len(game.leaves) == 1
    assert game.pressed == [*WAY_IN, "end_battle"] and game.map_taps == []


def test_a_village_between_the_two_looks_gets_no_late_tap(config, game, clock):
    """The button was lit on the first of the two frames only."""
    game.lit_s = 60.0
    real, seen = game.screenshot, []

    def screenshot():
        frame = real()
        if frame is game.page:
            seen.append(frame)
            if len(seen) == 2:  # one look of the way home, then the first of the two
                game.enemy_index += 1
                game._enter("scout")
        return frame

    game.screenshot = screenshot
    result = scout(config, game, clock).run(2)
    assert result.home and game.leaves == [] and game.map_taps == []
    assert game.pressed == [*WAY_IN, "end_battle"]


def test_a_tap_without_effect_is_repeated_after_a_pause(config, game, clock):
    game.deaf = 1
    assert scout(config, game, clock).run(2).home
    first, second = game.leaves
    assert second - first >= LEAVE_PAUSE_S


def test_a_button_that_does_nothing_is_not_tapped_for_ever(config, game, clock, home_wait):
    game.deaf = 99
    result = scout(config, game, clock).run(2)
    assert len(game.leaves) == MAX_LEAVES and not result.home and result.no_enemy
    assert result.left_on is Screen.ATTACK_SEARCH


def test_a_button_that_is_never_lit_is_not_tapped(config, game, clock, home_wait):
    game.page = shown(faded(game.page.copy(), 0.6))
    assert not scout(config, game, clock).run(2).home and game.leaves == []


def test_ctrl_c_in_the_clouds_leaves_them(config, game, clock):
    game.interrupt_sleep_in = "searching"
    with pytest.raises(KeyboardInterrupt):
        scout(config, game, clock).run(2)
    assert game.state == "village" and len(game.leaves) == 1 and clock.now < 20


# -- never in a ranked battle ---------------------------------------------------------------------


@pytest.mark.parametrize("seconds", [100, 700])
def test_the_clouds_of_a_ranked_battle_are_never_left(
    config, clock, tmp_path, monkeypatch, seconds
):
    """The button is lit all the time; the opponent comes late and is fought."""
    sim = RankedSim(clock, clouds_s=seconds)
    wire(monkeypatch, sim)
    page, real, looks = data("en/clouds_button.webp"), sim.screenshot, []

    def screenshot():
        frame = real()
        if sim.state != "searching":
            return frame
        looks.append(clock.now)
        return page

    enter = sim._enter

    def quick_home(state):
        if state == "going_home":
            sim.clouds_s = 1.5
        enter(state)

    sim.screenshot, sim._enter = screenshot, quick_home
    rig = RankedRig(config.scout, sim, clock, tmp_path, once=True)
    assert rig.run() == "done" and sim.fights == 1 and looks[-1] - looks[0] > seconds - 10
    assert [point for state, point in sim.taps if state == "searching"] == []
    rig.clean()


# -- the farm goes on -----------------------------------------------------------------------------


@pytest.fixture
def farm_logs(logs):
    return logs


def nobody(home=True, left_on=None) -> AttackResult:
    search = ScoutResult(reason="no enemy village appeared within 40 s", home=home, no_enemy=True)
    return AttackResult(AttackStatus.ABORTED, search.reason, home, left_on, scout=search)


def harness(*results) -> Harness:
    return Harness(farm_cfg(min_interval_s=0, max_attacks_per_hour=60), Attacks(*results))


@pytest.mark.parametrize(
    "result",
    [nobody(), nobody(False, Screen.ATTACK_SEARCH)],
    ids=["home", "clouds"],
)
def test_a_search_without_an_opponent_never_stops_farming(farm_logs, result):
    h = harness(result)
    now = 100.0
    for number, wait in enumerate((*NO_OPPONENT_WAITS_S, *NO_OPPONENT_WAITS_S[-1:] * 3), 1):
        h.tick(now)
        assert (h.attacked, h.farm.stopped, h.farm.free_aborts) == (number, None, 0)
        h.tick(now + wait - 1)
        assert h.attacked == number
        now += wait
    assert len(messages(farm_logs, "farm_no_opponent")) == 6
    assert h.farm.fought_at is None


@pytest.mark.parametrize("screen", [Screen.UNKNOWN, Screen.SCOUT, Screen.BATTLE])
def test_a_search_left_on_what_may_be_a_village_is_broken_off(screen):
    h = harness(nobody(False, screen))
    h.tick(100.0)
    assert h.farm.broken_off == 1 and h.farm.no_opponents == 0


def test_searches_that_ended_on_something_unknown_wait_longer_each_time():
    search = ScoutResult(reason="no enemy village appeared within 40 s", home=True)
    h = harness(attacked(search))
    for number in range(4):
        h.tick(100.0 + number * 1800.0)
    assert h.attacked == 3 and h.farm.free_aborts == 3  # then an hour


def test_a_battle_starts_the_waits_again():
    h = harness(nobody(), nobody(), done(), nobody(), done())
    for now in (100.0, 220.0, 820.0, 830.0):
        h.tick(now)
    assert h.attacked == 4 and h.farm.no_opponents == 1
    h.tick(830.0 + NO_OPPONENT_WAITS_S[0])
    assert h.attacked == 5


def test_other_attacks_given_up_for_free_keep_their_count():
    h = harness(free(), nobody(), free(), free())
    now = 100.0
    for _ in range(4):
        h.tick(now)
        now += 1800.0
    assert h.attacked == 4 and h.farm.free_aborts == 3


def test_the_one_attack_of_once_is_tried_again_soon():
    h = harness(nobody())
    h.farm = Farm(farm_cfg(), 4.0, h.village, h.attacks, h.classifier, once=True)
    for number in range(ONCE_TRIES):
        assert h.farm.ended == ""
        h.tick(100.0 + number * ONCE_WAIT_S)
    assert h.attacked == ONCE_TRIES and h.farm.ended == "no_battle"


# -- a run that starts in the clouds --------------------------------------------------------------


@dataclass
class Clouds:
    """The handler of the main loop in front of ``game``, which stands in the clouds."""

    config: object
    game: CloudGame
    clock: object

    def __post_init__(self):
        self.game.state = "searching"
        self.game.gold_spent = 1100
        self.state = GameState()
        layout = frames.shipped_scout_layout()
        self.handler = StrayClouds(self.config.scout, layout, cached(), self.game.sleep, self.clock)

    def tick(self, device=None) -> None:
        now = self.clock.now
        self.state.update_screen(Screen.ATTACK_SEARCH, 1.0, now)
        seen = Classification(Screen.ATTACK_SEARCH, 1.0, ())
        self.handler.handle(
            TickContext(device or self.game, None, self.state, self.game.page, seen, now)
        )


def test_clouds_nobody_waits_in_are_left_after_a_while(config, game, clock):
    run = Clouds(config, game, clock)
    run.tick()
    clock.advance(STRAY_S - 1)
    run.tick()
    assert game.leaves == []
    clock.advance(1)
    run.tick()
    assert len(game.leaves) == 1 and game.state == "village" and game.map_taps == []


def test_an_opponent_that_appears_with_that_tap_is_left(config, game, clock):
    game.late = True
    run = Clouds(config, game, clock)
    run.tick()
    clock.advance(STRAY_S)
    run.tick()
    assert game.pressed == ["end_battle"] and game.state == "village" and game.map_taps == []


def test_a_way_out_that_fails_is_tried_once(config, game, clock, home_wait):
    game.deaf = 99
    run = Clouds(config, game, clock)
    for _ in range(4):
        run.tick()
        clock.advance(STRAY_S)
    assert len(game.leaves) == MAX_LEAVES < MAX_HOME_WAIT_S


def test_a_dry_run_only_looks(config, game, clock):
    run = Clouds(config, game, clock)
    run.tick()
    clock.advance(STRAY_S)
    before = clock.now
    run.tick(DryRunDevice(game))
    assert game.taps == [] and clock.now == before


@pytest.mark.parametrize(
    ("switches", "leaves"), [(["--attack"], True), ([], False), (["--ranked"], False)]
)
def test_only_a_run_that_farms_leaves_the_clouds(tmp_path, monkeypatch, switches, leaves):
    from cocbot.cli import build_parser

    class Built(Exception):
        pass

    def build(*_args, closers=None, **_kwargs):
        raise Built(Screen.ATTACK_SEARCH in (closers or {}))

    class Control:
        asked_to_halt = staticmethod(lambda: False)
        state = type("State", (), {"run_id": "a" * 32})

    config = load_config(REPO_ROOT / "config" / "default.toml")
    config = replace(config, logging=replace(config.logging, dir=tmp_path))
    monkeypatch.setattr(run_cli, "build_registry", build)
    monkeypatch.setattr(account_run, "build_registry", build)
    args = build_parser().parse_args(["run", *switches])
    with pytest.raises(Built) as built:
        run_cli._run_registry(args, config, shipped_classifier(), Control(), None, None)
    assert built.value.args == (leaves,)
    # The look at the account comes before the routines of the run.
    monkeypatch.setattr(run_cli, "build_classifier", lambda _config: shipped_classifier())
    monkeypatch.setattr(run_cli, "go_first", lambda: None)
    with pytest.raises(Built) as built:
        run_cli.cmd_run(args, config, lambda: None, None, None)
    assert built.value.args == (leaves,)
