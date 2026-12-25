"""The scout routine when things go wrong around it: Ctrl+C, a failing callback, a search
that outlasts the time-outs, clouds that are missed, a village that is recognised late and
a layout that was tampered with. The game is never left on an enemy village."""

import logging
from dataclasses import replace

import frames
import pytest
from fakes import FakeDevice
from scout_rig import GameSim, LateSight, SlowClassifier, shipped_classifier

from cocbot.errors import ScoutError
from cocbot.geometry import Point, Region, Size
from cocbot.handlers import DryRunDevice, TapLimiter
from cocbot.loot import Loot
from cocbot.scout import BRIEF_BATTLE_S, ButtonTapper, Scout, ScoutStatus
from cocbot.scout_layout import BUTTON_SCREENS, Button
from cocbot.state import Screen


@pytest.fixture
def cfg(config):
    return config.scout


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


@pytest.fixture
def sim(clock) -> GameSim:
    return GameSim(clock)


def make(cfg, sim, clock, *, device=None, classifier=None, layout=None, **kwargs) -> Scout:
    """A scout whose sleep goes through the model, so that the model can interrupt it."""
    return Scout(
        cfg,
        layout or frames.shipped_scout_layout(),
        classifier or shipped_classifier(),
        device or sim,
        sleep=sim.sleep,
        clock=clock,
        **kwargs,
    )


# --- Ctrl+C and exceptions nobody expected ---


@pytest.mark.parametrize("where", ["sleep", "screenshot"])
def test_ctrl_c_on_an_enemy_village_ends_the_battle_first(cfg, sim, clock, where, logs):
    setattr(sim, f"interrupt_{where}_in", "scout")
    with pytest.raises(KeyboardInterrupt):
        make(cfg, sim, clock).run(3)
    assert sim.pressed == ["attack", "find_match", "start_search", "end_battle"]
    assert sim.state == "village" and sim.map_taps == []
    assert "event=scout_interrupted error=KeyboardInterrupt" in logs.text
    assert "event=scout_end status=interrupted home=True" in logs.text


def test_ctrl_c_in_the_clouds_waits_for_the_village_and_ends_the_battle(cfg, sim, clock):
    sim.interrupt_sleep_in = "searching"
    with pytest.raises(KeyboardInterrupt):
        make(cfg, sim, clock).run(3)
    # The search was paid and cannot be stopped: its village is left through the button.
    assert sim.pressed == ["attack", "find_match", "start_search", "end_battle"]
    assert sim.state == "village" and sim.map_taps == []


def test_ctrl_c_before_the_search_taps_nothing_more(cfg, sim, clock):
    sim.interrupt_sleep_in = "attack_menu"
    with pytest.raises(KeyboardInterrupt):
        make(cfg, sim, clock).run(3)
    assert sim.pressed == ["attack"] and sim.state == "attack_menu"
    assert clock.now < cfg.home_timeout_s + 10


def test_ctrl_c_on_the_way_home_after_giving_up_still_goes_home(cfg, clock):
    # The routine gave up on a long search and watches the clouds; Ctrl+C arrives there.
    sim = GameSim(clock, clouds_s=95)
    scout = make(cfg, sim, clock)
    original = scout._return_home
    calls = []

    def return_home():
        calls.append(clock.now)
        if len(calls) == 1:
            sim.interrupt_sleep_in = "searching"
        return original()

    scout._return_home = return_home
    with pytest.raises(KeyboardInterrupt):
        scout.run(3)
    assert len(calls) == 2
    assert sim.pressed == ["attack", "find_match", "start_search", "end_battle"]
    assert sim.state == "village"


def test_a_second_ctrl_c_stops_at_once(cfg, sim, clock):
    sim.interrupt_sleep_in = "searching"
    sim.interrupt_screenshot_in = "scout"
    with pytest.raises(KeyboardInterrupt):
        make(cfg, sim, clock).run(3)
    assert sim.pressed == ["attack", "find_match", "start_search"]
    assert sim.state == "scout"


def test_ctrl_c_in_the_enemy_callback_goes_home(cfg, sim, clock):
    def on_enemy(_enemy):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        make(cfg, sim, clock, on_enemy=on_enemy).run(3)
    assert sim.pressed[-1] == "end_battle" and sim.state == "village"


def test_a_failing_enemy_callback_goes_home(cfg, sim, clock):
    # What print() raises when the output is a closed pipe (cocbot scout | select -First 1).
    def on_enemy(_enemy):
        raise BrokenPipeError("the pipe is closed")

    result = make(cfg, sim, clock, on_enemy=on_enemy).run(3)
    assert result.status is ScoutStatus.ABORTED
    assert "the enemy callback failed: the pipe is closed" in result.reason
    assert result.home and sim.state == "village"
    assert sim.pressed == ["attack", "find_match", "start_search", "end_battle"]
    assert len(result.enemies) == 1


def test_an_unexpected_exception_goes_home_and_is_raised(cfg, sim, clock):
    def decide(_loot):
        raise SystemExit(7)

    with pytest.raises(SystemExit):
        make(cfg, sim, clock).run(3, decide=decide)
    assert sim.pressed[-1] == "end_battle" and sim.state == "village"


# --- a search that outlasts the time-outs ---


def test_a_search_longer_than_every_time_out_still_ends_at_home(cfg, clock, logs):
    sim = GameSim(clock, clouds_s=95)
    assert cfg.search_timeout_s + cfg.home_timeout_s < 95
    result = make(cfg, sim, clock).run(3)
    assert result.status is ScoutStatus.ABORTED
    assert "no enemy village appeared within 40 s" in result.reason
    assert "WARNING" not in result.reason
    # The village the search found was left through the end-battle button.
    assert result.home and result.left_on is None
    assert sim.pressed == ["attack", "find_match", "start_search", "end_battle"]
    assert sim.state == "village" and sim.gold_spent == 1100 and sim.map_taps == []


def test_a_battle_that_cannot_be_ended_is_reported_as_left(cfg, clock, logs, home_wait):
    sim = GameSim(clock, state="scout")
    sim.enemy_index = 0
    sim.ignore = ["end_battle"] * 50
    result = make(cfg, sim, clock).run(2)
    assert result.status is ScoutStatus.ABORTED and not result.home
    assert result.left_on is Screen.BATTLE
    assert "WARNING: the game was left on the screen 'battle'" in result.reason
    assert "event=scout_left_unattended screen=battle" in logs.text


def test_a_dry_run_does_not_wait_on_an_enemy_village(cfg, clock):
    sim = GameSim(clock, state="battle")
    sim.enemy_index = 0
    result = make(cfg, sim, clock, device=DryRunDevice(sim)).run(2)
    assert result.status is ScoutStatus.ABORTED and not result.home
    assert sim.taps == [] and clock.now < cfg.home_timeout_s + 10


# --- clouds that are missed ---


@pytest.mark.parametrize("clouds_s", [0.1, 0.25])
def test_clouds_shorter_than_a_look_do_not_skip_a_village(cfg, clock, clouds_s, logs):
    assert clouds_s < cfg.poll_interval_s
    sim = GameSim(clock, clouds_s=clouds_s)
    result = make(cfg, sim, clock).run(3)
    assert result.status is ScoutStatus.DONE and result.home
    assert result.next_taps == 3 and sim.gold_spent == 4400
    # Every village the game showed was read; none was skipped by a second tap.
    assert [enemy.loot for enemy in result.enemies] == [
        Loot(*frames.ENEMIES[name]) for name in ("e1", "e2", "e3", "e4")
    ]
    assert "event=scout_clouds_missed" in logs.text
    assert "event=scout_tap_ignored" not in logs.text


def test_an_ignored_next_tap_on_the_same_village_is_still_repeated(cfg, sim, clock, logs):
    sim.ignore = ["next"]
    result = make(cfg, sim, clock).run(2)
    assert "event=scout_tap_ignored button=next" in logs.text
    assert "event=scout_clouds_missed" not in logs.text
    assert [enemy.loot for enemy in result.enemies] == [
        Loot(*frames.ENEMIES[name]) for name in ("e1", "e2")
    ]


# --- "next" late in the countdown ---


def test_next_is_not_tapped_when_the_village_was_recognised_late(cfg, sim, clock, logs):
    # The countdown runs from the end of the clouds, not from the first recognised frame.
    late = cfg.next_deadline_s + 1
    result = make(cfg, sim, clock, device=LateSight(sim, late)).run(3)
    assert result.status is ScoutStatus.DONE and result.home
    assert result.next_taps == 0 and len(result.enemies) == 1
    assert sim.pressed == ["attack", "find_match", "start_search", "end_battle"]
    assert "event=scout_next_too_late" in logs.text


@pytest.mark.parametrize("late_tenths", range(60, 165, 5))
def test_no_tap_lands_on_the_battle_screen_after_the_countdown(cfg, clock, late_tenths):
    # Late recognition, a classifier that takes its time and "next" taps the game ignores:
    # the tap that used to arrive after the countdown, on the panel over the map.
    sim = GameSim(clock)
    sim.ignore = ["next"] * 30
    slow = SlowClassifier(shipped_classifier(), clock, 0.3)
    device = LateSight(sim, late_tenths / 10)
    result = make(cfg, sim, clock, device=device, classifier=slow).run(10)
    assert sim.map_taps == []
    assert all(state == "scout" for state, _ in sim.taps[3:-1])
    assert result.home and sim.state == "village"


def tapper_for(device, clock, layout=None) -> ButtonTapper:
    layout = layout or frames.shipped_scout_layout()
    return ButtonTapper(device, frames.shipped_classifier(), layout, TapLimiter(2.0), clock, 10)


def test_a_tap_is_withheld_when_the_screen_changed_after_the_first_frame(clock, logs):
    # Classified as "scout", but the countdown ended before the tap: no "next" any more.
    frames_shown = [frames.enemy_frame(1), frames.enemy_frame(1, battle=True)]
    device = FakeDevice(frames_shown, frames.SIZE)
    tapped, seen = tapper_for(device, clock).press("next")
    assert not tapped and seen.screen is Screen.SCOUT
    assert device.actions == [("screenshot",), ("screenshot",)]
    assert "event=scout_tap_withheld button=next" in logs.text
    # The end-battle button is still there on both frames.
    device = FakeDevice(frames_shown, frames.SIZE)
    assert tapper_for(device, clock).press("end_battle")[0]


def test_the_second_look_checks_only_the_anchors_of_the_buttons_screen():
    classifier = frames.shipped_classifier()
    enemy, battle = frames.enemy_frame(1), frames.enemy_frame(1, battle=True)
    assert classifier.shows(enemy, {Screen.SCOUT})
    assert not classifier.shows(battle, {Screen.SCOUT})
    assert classifier.shows(battle, {Screen.SCOUT, Screen.BATTLE})
    assert classifier.shows(frames.village_frame(1), {Screen.VILLAGE})
    assert not classifier.shows(frames.village_frame(1), {Screen.ATTACK_MENU})
    assert not classifier.shows(enemy, set())


# --- a layout that was tampered with ---


@pytest.mark.parametrize(
    ("name", "point"),
    [("next", Point(600, 300)), ("next", Point(80, 590)), ("end_battle", Point(1100, 570))],
)
def test_without_forbidden_regions_the_buttons_still_cannot_move(
    cfg, sim, clock, name, point, home_wait
):
    # The forbidden regions come from the same file as the buttons: with a tiny one and a
    # rect over the whole frame, only the areas in the code are left.
    layout = frames.shipped_scout_layout()
    forged = Button(name, BUTTON_SCREENS[name], point, Region(0, 0, 1200, 750))
    layout = replace(
        layout, buttons={**layout.buttons, name: forged}, forbidden=(Region(0, 0, 1, 1),)
    )
    result = make(cfg, sim, clock, layout=layout).run(2)
    assert result.status is ScoutStatus.ABORTED
    assert "outside the area of that button" in result.reason
    assert sim.map_taps == []
    # Every tap that was sent hit a real button of the screen that was shown.
    assert len(sim.pressed) == len(sim.taps)


def test_another_frame_size_has_no_enemy_buttons(clock):
    layout = replace(frames.shipped_scout_layout(), size=Size(1280, 720))
    device = FakeDevice([frames.enemy_frame(1)], frames.SIZE)
    with pytest.raises(ScoutError, match="no area is known for it in 1280x720 frames"):
        tapper_for(device, clock, layout).press("end_battle")
    assert device.actions == []


# --- a battle this run did not start ---


def test_a_battle_this_run_did_not_start_is_never_ended(cfg, clock, logs, home_wait):
    # After the countdown the red button of a battle with a star and troops out looks
    # the same as that of a battle nobody deployed in: surrendering is not this routine's.
    sim = GameSim(clock, state="battle")
    sim.enemy_index = 0
    result = make(cfg, sim, clock).run(2)
    assert result.status is ScoutStatus.ABORTED and not result.home
    assert result.left_on is Screen.BATTLE
    assert sim.taps == [] and sim.state == "battle"
    assert logs.text.count("event=scout_end_withheld screen=battle") == 1
    assert "in a battle this run did not start" in result.reason
    assert "end it by hand" not in result.reason


def test_a_countdown_this_run_did_not_start_is_ended_only_while_it_lasts(clock):
    scout, battle = frames.enemy_frame(1), frames.enemy_frame(1, battle=True)
    for shown, tapped in [([scout, scout], True), ([scout, battle], False), ([battle], False)]:
        device = FakeDevice(shown, frames.SIZE)
        assert tapper_for(device, clock).press("end_battle", free_only=True)[0] is tapped
        assert (("tap", Point(80, 590)) in device.actions) is tapped
    # "next" has no screen but the countdown: the narrowing changes nothing for it.
    device = FakeDevice([scout], frames.SIZE)
    assert tapper_for(device, clock).press("next", free_only=True)[0]


# --- a village that shows before its "next" button ---


class LateNext:
    """``Device`` in front of a ``GameSim``: "next" comes ``late_s`` after a new village."""

    def __init__(self, sim: GameSim, late_s: float) -> None:
        self.sim, self.size, self.late_s, self.early = sim, sim.size, late_s, 0

    def screenshot(self):
        frame = self.sim.screenshot()
        if self.sim.state != "scout" or self.sim.state_age >= self.late_s:
            return frame
        self.early += 1
        strips = frames.enemy_strips(self.sim.enemy)
        return frames.enemy_frame(int(self.sim.enemy[1:]), strips, battle=True)

    def tap(self, point: Point) -> None:
        self.sim.tap(point)


def test_a_next_button_that_comes_a_moment_later_does_not_end_the_search(cfg, sim, clock):
    """Seen three times on 25.12.: each cost a wait of ten minutes."""
    device = LateNext(sim, 1.5)
    result = make(cfg, sim, clock, device=device).run(2)
    assert result.status is ScoutStatus.DONE and result.home, result.reason
    assert len(result.enemies) == 3 and device.early >= 3
    assert sim.pressed == ["attack", "find_match", "start_search", "next", "next", "end_battle"]


class LateBattle(LateNext):
    """After the first "next" the old village stays for ``lag_s`` and the clouds are missed."""

    def __init__(self, sim: GameSim, clock, lag_s: float, late_s: float) -> None:
        super().__init__(sim, 0.0)
        self.clock, self.lag_s, self.gone_s = clock, lag_s, late_s
        self.old, self.at = None, None

    def screenshot(self):
        self.late_s = 0.0
        if self.at is None:
            return super().screenshot()
        age = self.clock.now - self.at
        if age < self.lag_s:
            self.sim.screenshot()
            return self.old
        self.late_s = 99.0 if age < self.gone_s else 0.0
        return super().screenshot()

    def tap(self, point: Point) -> None:
        if self.at is None:
            self.old = self.sim.screenshot()
        super().tap(point)
        if self.at is None and self.sim.pressed[-1] == "next":
            self.at = self.clock.now


@pytest.mark.parametrize("late_s", [2.95, 3.45, 3.95, 4.45])
def test_a_village_without_next_at_the_end_of_the_wait_is_still_read(cfg, clock, late_s):
    """It must not count as an ignored tap: the next one would skip it unread."""
    sim = GameSim(clock, clouds_s=0.1)
    device = LateBattle(sim, clock, 2.7, late_s)
    slow = SlowClassifier(shipped_classifier(), clock, 0.2)
    result = make(cfg, sim, clock, device=device, classifier=slow).run(3)
    assert result.status is ScoutStatus.DONE, result.reason
    assert device.early and len(result.enemies) == sim.enemy_index + 1 == 4
    assert sim.pressed.count("next") == 3


def test_a_battle_that_stays_still_ends_the_search(cfg, sim, clock):
    result = make(cfg, sim, clock, device=LateNext(sim, 4 * BRIEF_BATTLE_S)).run(2)
    assert result.status is ScoutStatus.ABORTED
    assert result.reason == "unexpected screen: battle" and result.home
    assert sim.pressed == ["attack", "find_match", "start_search", "end_battle"]
