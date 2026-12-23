"""How the attack routine looks (``attack_look``): quick between two taps, full whenever the
screen may have changed, and never one look for two inputs."""

import attack_rig
import battle_frames
import frames
from attack_rig import army, put_counters, quick_classifier, shipped_attack_layout
from attack_tap_rig import Recorder
from fakes import FakeClock

from cocbot.attack_look import FULL_LOOK_S, RECENT_S
from cocbot.attack_tap import AttackTapper
from cocbot.state import Screen
from cocbot.troop_bar import CardState, Slot, TroopBar

BATTLE = put_counters(frames.enemy_frame(1, frames.enemy_strips("e1"), battle=True))
POPUP = battle_frames.dimmed(BATTLE)
frames.put(POPUP, frames.data(battle_frames.BANNER), battle_frames.BANNER_AT)


class Counting:
    """The quick classifier, counting its full classifications."""

    has_definitions = True

    def __init__(self) -> None:
        self.full = 0

    def classify(self, frame):
        self.full += 1
        return quick_classifier().classify(frame)

    def shows(self, frame, screens):
        return quick_classifier().shows(frame, screens)


def bar(selected: str) -> TroopBar:
    return TroopBar(
        tuple(
            Slot(
                index,
                attack_rig.Region(card.x, frames.CARD_TOP, 77, 103),
                card.kind,
                card.unit,
                card.count,
                CardState.SELECTED if card.unit == selected else CardState.READY,
            )
            for index, card in enumerate(army(), start=1)
        )
    )


def rig(*shots):
    clock, seen, device = FakeClock(), Counting(), Recorder(*shots)
    tapper = AttackTapper(
        device, seen, shipped_attack_layout(), lambda _f: bar("pekka"), clock, 0.3
    )
    tapper.reference = bar("pekka")
    return tapper, device, seen, clock


def test_a_battle_that_goes_on_is_classified_in_full_only_now_and_then():
    tapper, _, seen, clock = rig(BATTLE)
    first = tapper.look()
    assert first.clear and seen.full == 1
    clock.now += FULL_LOOK_S - 0.1
    again = tapper.look()
    assert again.clear and again.screen is first.screen and seen.full == 1
    clock.now += 0.2
    assert tapper.look().clear and seen.full == 2


def test_whatever_covers_or_follows_the_battle_is_seen_at_once():
    for shot, screen in (
        (POPUP, Screen.REWARD_POPUP),
        (battle_frames.result_frame(), Screen.BATTLE_RESULT),
        (frames.lost_frame(), Screen.CONNECTION_LOST),
    ):
        tapper, _, seen, _ = rig(BATTLE, shot)
        assert tapper.look().clear
        sight = tapper.look()
        assert (sight.screen, sight.clear, seen.full) == (screen, False, 2)


def test_a_new_look_serves_one_input_and_no_second_one():
    tapper, device, _, clock = rig(BATTLE)
    sight = tapper.look()
    assert tapper.recent() is sight
    assert tapper.deploy("pekka", "sw", 1).sight is sight
    assert tapper.recent() is None and len(device.sent) == 1
    assert tapper.deploy("pekka", "sw", 2).sight is not sight
    tapper.look()
    clock.now += RECENT_S + 0.1
    assert tapper.recent() is None


def test_a_refused_tap_looks_anew():
    tapper, device, _, _ = rig(BATTLE)
    sight = tapper.look()
    refused = tapper.deploy("dragon", "sw", 1)
    assert not refused.sent and refused.sight is sight
    assert tapper.deploy("dragon", "sw", 1).sight is not sight and device.sent == []


def test_a_popup_after_the_recent_look_still_stops_the_tap():
    tapper, device, _, _ = rig(BATTLE, POPUP)
    assert tapper.look().clear
    assert not tapper.deploy("pekka", "sw", 1).sent and device.sent == []
