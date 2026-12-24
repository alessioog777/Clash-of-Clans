"""Which village a search accepts, and the look at it before the decision."""

import logging
from dataclasses import replace

import frames
import pytest
from attack_rig import AttackSim, quick_classifier, shipped_attack_layout

from cocbot import opponent
from cocbot.attack import Attack, AttackStatus
from cocbot.enemy_strength import Judgement, Strength
from cocbot.errors import ConfigError, InputError, SessionLocked
from cocbot.handlers import DryRunDevice
from cocbot.loot import Loot
from cocbot.opponent import TURNS, Choice, choice_for, zoomed_out_view
from cocbot.opponent_config import OpponentConfig, parse_opponent
from cocbot.state import Screen
from cocbot.vision import Classification

GOOD, MIDDLE, BAD = Strength.GOOD, Strength.MIDDLE, Strength.BAD
USE = OpponentConfig("use", good_first=2, rich_loot=0)
RICH = Loot(2_000_000, 2_000_000, 0)
POOR = Loot(1_000_000, 1_000_000, 0)
MIN_LOOT = 3_000_000


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


@pytest.fixture
def sim(clock) -> AttackSim:
    return AttackSim(clock)


def judgement(strength: Strength) -> Judgement:
    return Judgement(strength, None, None, 0)


def choice(cfg, *strengths):
    """A choice that sees villages of these strengths (None: not judged)."""
    left = iter(strengths)

    def judge(_frame):
        strength = next(left)
        return None if strength is None else judgement(strength)

    return Choice(cfg, MIN_LOOT, lambda: frames.texture(), judge)


def answers(cfg, *strengths, loot=RICH):
    decide = choice(cfg, *strengths)
    return [decide(loot) for _ in strengths]


def test_a_good_village_is_taken_at_once_and_a_middle_one_only_later():
    assert answers(USE, GOOD) == [True]
    assert answers(USE, MIDDLE, MIDDLE, MIDDLE) == [False, False, True]


@pytest.mark.parametrize(
    ("avoid", "unloaded", "taken"),
    [(False, False, True), (True, False, False), (True, True, True), (True, None, True)],
)
def test_a_loaded_eagle_makes_a_good_village_a_middle_one(logs, avoid, unloaded, taken):
    found = Judgement(GOOD, unloaded, True, 0)
    cfg = replace(USE, avoid_loaded_eagle=avoid)
    decide = Choice(cfg, MIN_LOOT, lambda: frames.texture(), lambda _frame: found)
    assert decide(RICH) is taken
    assert f"strength={'good' if taken else 'middle'}" in logs.text
    # Still attacked when no other village can follow, and after good_first villages.
    assert decide.last_resort(RICH) is True
    assert decide(RICH) is taken and decide(RICH) is True


def test_a_loaded_eagle_never_lifts_a_bad_village():
    found = Judgement(BAD, False, False, 0)
    cfg = replace(USE, avoid_loaded_eagle=True)
    decide = Choice(cfg, MIN_LOOT, lambda: frames.texture(), lambda _frame: found)
    assert [decide(RICH) for _ in range(4)] == [False] * 4 and not decide.last_resort(RICH)


def test_a_bad_village_is_not_even_the_last_resort_but_a_middle_one_is():
    # Live 23.12.: the only bad one that was attacked gave two stars.
    decide = choice(USE, MIDDLE, BAD, None)
    assert decide(RICH) is False
    assert decide.last_resort(RICH) is True and decide.last_resort(POOR) is False
    assert decide(RICH) is False and decide.last_resort(RICH) is False
    assert decide(POOR) is False and decide.last_resort(POOR) is False
    assert decide(RICH) is True  # not judged: middle, and good_first villages were seen


def test_a_village_that_was_not_judged_counts_as_middle():
    assert answers(USE, None, None, None) == [False, False, True]


def test_a_very_rich_middle_village_is_taken_at_once_but_no_bad_one():
    rich = replace(USE, rich_loot=4_000_000)
    assert answers(rich, MIDDLE) == [True]
    assert answers(rich, BAD) == [False]
    assert answers(replace(rich, rich_loot=4_000_001), MIDDLE) == [False]


def test_too_little_loot_is_skipped_without_a_look_and_counts_as_seen():
    decide = choice(USE, MIDDLE)
    assert [decide(POOR), decide(POOR), decide(RICH)] == [False, False, True]
    assert answers(USE, GOOD, loot=POOR) == [False]


def test_shadow_only_logs(logs):
    assert answers(replace(USE, mode="shadow"), BAD, MIDDLE) == [True, True]
    assert "event=scout_strength mode=shadow number=1 strength=bad fits=False" in logs.text


def view_of(sim, clock):
    return zoomed_out_view(sim, quick_classifier(), shipped_attack_layout(), sim.sleep, clock)


def test_the_look_zooms_out_and_only_over_an_enemy_village(sim, clock):
    view = view_of(sim, clock)
    assert view() is None and sim.wheels == []  # the home village


def test_a_dry_run_turns_no_wheel(sim, clock):
    dry = DryRunDevice(sim)
    view = zoomed_out_view(dry, quick_classifier(), shipped_attack_layout(), sim.sleep, clock)
    assert view() is None and sim.wheels == []


class Broken:
    size = frames.SIZE

    def __init__(self, error):
        self.error = error

    def screenshot(self):
        raise self.error


def test_a_failed_look_is_no_look_but_a_locked_session_is_passed_on(sim, clock, logs):
    args = (quick_classifier(), shipped_attack_layout(), sim.sleep, clock)
    assert zoomed_out_view(Broken(InputError("no")), *args)() is None
    assert "event=scout_view_failed" in logs.text
    with pytest.raises(SessionLocked):
        zoomed_out_view(Broken(SessionLocked("locked")), *args)()


def attack_with(config, sim, clock, monkeypatch, *strengths):
    left = iter(strengths)
    monkeypatch.setattr(opponent, "enemy_judge", lambda: lambda _frame: judgement(next(left)))
    return search(config, sim, clock)


def search(config, sim, clock):
    config = replace(config, opponent=USE, attack=replace(config.attack, min_loot=0))
    make = choice_for(config, shipped_attack_layout(), quick_classifier(), sim.sleep, clock)
    attack = Attack(
        config.scout,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
    )
    return attack.run(2, make(sim))


def test_the_routine_skips_a_bad_village_and_attacks_the_good_one(config, sim, clock, monkeypatch):
    result = attack_with(config, sim, clock, monkeypatch, BAD, GOOD)
    assert result.status is AttackStatus.DONE and result.home
    assert sim.pressed.count("next") == 1 and sim.deployed
    # One look at each village, then the zoom-out proof of the attack; nothing touched
    # that must not be.
    looks = sim.wheels[: 2 * len(TURNS)]
    assert [notches for _, _, notches in looks] == [*TURNS, *TURNS]
    assert {state for state, _, _ in looks} == {"scout"}
    assert sim.bad == []


def test_the_last_village_is_taken_even_when_a_next_was_swallowed(config, sim, clock, monkeypatch):
    sim.ignore.append("next")
    result = attack_with(config, sim, clock, monkeypatch, BAD, MIDDLE, MIDDLE)
    assert result.status is AttackStatus.DONE and sim.deployed and sim.bad == []
    assert sim.pressed.count("next") == 2  # one of them swallowed


def test_a_bad_last_village_ends_the_search_at_home(config, sim, clock, monkeypatch):
    result = attack_with(config, sim, clock, monkeypatch, BAD, BAD, BAD)
    assert result.status is AttackStatus.NO_TARGET and result.home
    assert not sim.deployed and sim.bad == []


def test_a_look_that_takes_too_long_ends_in_an_attack_not_in_a_lost_search(
    config, sim, clock, monkeypatch
):
    monkeypatch.setattr(
        opponent,
        "enemy_judge",
        lambda: lambda _frame: clock.sleep(config.scout.next_deadline_s + 1) or judgement(MIDDLE),
    )
    result = search(config, sim, clock)
    assert result.status is AttackStatus.DONE and sim.deployed and sim.bad == []
    assert "next" not in sim.pressed


def test_a_locked_session_ends_the_search_as_what_it_is(config, sim, clock, monkeypatch):
    def locked(_frame):
        raise SessionLocked("locked")

    monkeypatch.setattr(opponent, "enemy_judge", lambda: locked)
    with pytest.raises(SessionLocked):
        search(config, sim, clock)


def test_a_view_that_leaves_the_village_is_no_look(sim, clock):
    """The screen changes after the wheel was turned."""
    shots = [Screen.SCOUT, Screen.BATTLE, Screen.BATTLE, Screen.BATTLE]

    class Seen:
        def classify(self, _frame):
            return Classification(shots.pop(0), 1.0, ())

    class Wheel:
        size = frames.SIZE
        turned = 0

        def screenshot(self):
            return frames.texture()

        def wheel(self, _point, _notches):
            self.turned += 1

    device = Wheel()
    view = zoomed_out_view(device, Seen(), shipped_attack_layout(), clock.sleep, clock)
    assert view() is None and device.turned == len(TURNS)


def test_off_is_the_loot_rule_and_loads_no_pictures(config, sim, clock, monkeypatch):
    monkeypatch.setattr(opponent, "enemy_judge", lambda: pytest.fail("loaded"))
    assert config.opponent.mode == "off"
    make = choice_for(config, shipped_attack_layout(), quick_classifier(), sim.sleep, clock)
    decide = make(sim)
    least = config.attack.min_loot
    assert decide(Loot(least, 0, 0)) is True and decide(Loot(least - 1, 0, 0)) is False
    assert sim.wheels == []


class Section(dict):
    def string(self, key):
        return self[key]

    def integer(self, key, _low, _high):
        return self[key]

    def boolean(self, key):
        return self[key]


def test_an_unknown_mode_is_refused():
    values = {"good_first": 1, "rich_loot": 0, "avoid_loaded_eagle": True}
    assert parse_opponent(Section(mode="use", **values)) == OpponentConfig("use", 1, 0, True)
    with pytest.raises(ConfigError, match="opponent.mode"):
        parse_opponent(Section(mode="maybe", **values))
