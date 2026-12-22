"""``RewardChoice`` and ``AttackTapper.reward``: one tap per popup on the card the order
picks, checked on a second frame; nothing when no card fits, when the switch is off or
after two popups; the battle hands every look to it."""

import logging
from dataclasses import replace

import pytest
from attack_rig import shipped_attack_layout
from attack_tap_rig import Recorder, enemy, tapper_for
from fakes import FakeClock
from reward_frames import popup, shipped_rules

from cocbot.attack_battle import Battle
from cocbot.geometry import Point
from cocbot.reward_choice import RewardChoice

GOLD = Point(599, 355)


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot")
    return caplog


def choices(logs) -> list[str]:
    return [r.getMessage() for r in logs.records if "event=reward_choice " in r.getMessage()]


def chooser_for(device, mode: str = "farm", enabled: bool = True):
    rules = shipped_rules()
    rules = replace(rules, settings=replace(rules.settings, mode=mode, enabled=enabled))
    layout = replace(shipped_attack_layout(), reward=rules)
    clock = FakeClock()
    tapper = tapper_for(device, None, clock, layout)
    return RewardChoice(tapper, rules), tapper, clock


def test_gold_is_tapped_once_per_popup(logs):
    device = Recorder(popup("r448"))
    chooser, tapper, clock = chooser_for(device)
    for _ in range(4):
        chooser.see(tapper.look())
        clock.advance(3.0)
    assert device.sent == [("tap", GOLD)]
    assert chooser.chosen == ["gold"]
    [message] = choices(logs)
    assert "mode=farm" in message and "cards=rock,gold,bag_of_frostmites" in message
    assert "chosen=gold" in message


def test_a_new_popup_after_the_battle_shows_again_gets_one_more_and_no_third(logs):
    device = Recorder(popup("r448"))
    chooser, tapper, clock = chooser_for(device)
    for _ in range(3):
        device.shots = [popup("r448")]
        chooser.see(tapper.look())
        clock.advance(3.0)
        device.shots = [enemy("surrender")]
        chooser.see(tapper.look())
    assert device.sent == [("tap", GOLD), ("tap", GOLD)]
    assert [m.endswith("chosen=-") for m in choices(logs)] == [False, False, True]


def test_unknown_frames_while_it_fades_keep_it_the_same_popup():
    device = Recorder(popup("r448"))
    chooser, tapper, clock = chooser_for(device)
    chooser.see(tapper.look())
    device.shots = [popup("r448") // 3]
    chooser.see(tapper.look())
    device.shots = [popup("r448")]
    clock.advance(3.0)
    chooser.see(tapper.look())
    assert device.sent == [("tap", GOLD)]


def test_a_full_resource_is_not_taken_on_a_farm_the_troop_in_a_war(logs):
    device = Recorder(popup("b110"))
    chooser, tapper, _ = chooser_for(device)
    chooser.see(tapper.look())
    assert device.sent == []
    [message] = choices(logs)
    assert "cards=rock,elixir(full),frost_yeti" in message and message.endswith("chosen=-")
    device = Recorder(popup("b110"))
    chooser, tapper, _ = chooser_for(device, mode="war")
    chooser.see(tapper.look())
    assert device.sent == [("tap", Point(866, 355))]


def test_nothing_is_tapped_while_the_switch_is_off():
    device = Recorder(popup("r448"))
    chooser, tapper, _ = chooser_for(device, enabled=False)
    chooser.see(tapper.look())
    assert device.sent == []


def test_no_tap_when_the_second_frame_shows_another_card():
    # The look of ``see``, the first look of the tapper, then its second frame.
    device = Recorder(popup("r448"), popup("r448"), popup("r448", skip=("mid_title",)))
    chooser, tapper, _ = chooser_for(device)
    chooser.see(tapper.look())
    assert device.sent == []
    assert chooser.chosen == []


def test_no_tap_on_another_screen_or_cards_still_flying_in():
    device = Recorder(enemy("surrender"))
    chooser, tapper, _ = chooser_for(device)
    chooser.see(tapper.look())
    device.shots = [popup("r448", skip=("left_title", "mid_title", "right_title"))]
    chooser.see(tapper.look())
    assert device.sent == []
    assert tapper.reward(lambda frame: None).sent is False


def test_the_battle_hands_its_looks_to_the_choice():
    device = Recorder(popup("r448"), popup("r448"), popup("r448"), popup("r448"))
    device.shots.append(enemy("surrender"))
    chooser, tapper, clock = chooser_for(device)
    layout = replace(shipped_attack_layout(), reward=shipped_rules())
    battle = Battle(tapper, layout, clock.sleep, clock, on_sight=chooser.see)
    sight = battle._sight()
    assert sight.clear
    assert device.sent == [("tap", GOLD)]
