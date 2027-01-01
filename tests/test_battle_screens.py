"""The screens of a battle and after it: recognised, told apart, and never tapped.

Built from crops of English captures."""

from dataclasses import replace

import battle_frames
import frames
import pytest
from fakes import FakeDevice
from supervisor_rig import Rig, events

from cocbot.battle_layout import BUTTON_SCREENS, load_battle_layout
from cocbot.geometry import Point
from cocbot.handlers import CHEST_POINTS, build_registry
from cocbot.state import Screen
from cocbot.supervisor import handle_unknown
from cocbot.watchdog import Action


def card_pack_frame(seed: int = 0):
    frame = frames.texture(seed)
    frames.put(frame, frames.template("battle/card_pack.png"), Point(560, 500))
    return frame


def season_bank_frame(seed: int = 0):
    frame = frames.texture(seed)
    frames.put(frame, frames.template("battle/bank_pig.png"), Point(620, 386))
    return frame


def event_talk_frame(seed: int = 0):
    frame = frames.texture(seed)
    frames.put(frame, frames.template("battle/event_pack_hand.png"), Point(282, 588))
    return frame


BUILDERS = {
    Screen.BATTLE_ACTIVE: battle_frames.battle_active_frame,
    Screen.REWARD_POPUP: battle_frames.reward_popup_frame,
    Screen.BATTLE_RESULT: battle_frames.result_frame,
    Screen.NOTIFICATION_POPUP: battle_frames.notification_frame,
    Screen.STAR_BONUS: battle_frames.star_bonus_frame,
    Screen.BONUS_CHEST: battle_frames.chest_frame,
    Screen.CHEST_REWARD: battle_frames.chest_reward_frame,
    Screen.CARD_PACK: card_pack_frame,
    Screen.SEASON_BANK: season_bank_frame,
    Screen.EVENT_TALK: event_talk_frame,
}
ONLY_AT_THE_START = (Screen.SEASON_BANK, Screen.EVENT_TALK)
# The question for notifications is answered (tests/test_handlers.py).
WAITS = [screen for screen in BUILDERS if screen is not Screen.NOTIFICATION_POPUP]
OLD_BUILDERS = {
    Screen.VILLAGE: frames.village_frame,
    Screen.LOADING: frames.loading_frame,
    Screen.POPUP: frames.popup_frame,
    Screen.DISCONNECTED: frames.dialog_frame,
    Screen.ATTACK_MENU: frames.attack_menu_frame,
    Screen.ARMY_WINDOW: frames.army_window_frame,
    Screen.ATTACK_SEARCH: frames.clouds_frame,
    Screen.SCOUT: frames.enemy_frame,
    Screen.BATTLE: lambda seed: frames.enemy_frame(seed, battle=True),
    Screen.UNKNOWN: frames.texture,
}


@pytest.fixture(scope="module")
def classifier():
    return frames.rig_classifier()


shipped_classifier = frames.classifier_of


@pytest.mark.parametrize("screen", list(BUILDERS))
@pytest.mark.parametrize("seed", range(3))
def test_every_new_screen_is_recognised(classifier, screen, seed):
    assert classifier.classify(BUILDERS[screen](seed)).screen is screen


@pytest.mark.parametrize("screen", list(OLD_BUILDERS))
@pytest.mark.parametrize("seed", range(2))
def test_the_screens_known_before_are_classified_as_before(classifier, screen, seed):
    assert classifier.classify(OLD_BUILDERS[screen](seed)).screen is screen


def test_the_reward_popup_after_the_battle_is_the_same_screen(classifier):
    assert classifier.classify(battle_frames.reward_popup_frame(end=True)).screen is (
        Screen.REWARD_POPUP
    )


def test_the_reward_popup_wins_over_the_battle_behind_it(classifier):
    # Seen: the surrender button stays readable for a moment while the popup fades in.
    frame = battle_frames.battle_active_frame()
    frames.put(frame, frames.data(battle_frames.BANNER), battle_frames.BANNER_AT)
    assert classifier.classify(frame).screen is Screen.REWARD_POPUP


def test_the_notice_of_an_empty_siege_machine_does_not_hide_the_battle(classifier):
    # Live 30.12.: 17 Dragons, the siege card is the second; its notice covers "Surrender".
    frame = frames.texture(3)
    frames.put(frame, frames.data(battle_frames.SIEGE_NOTICE), battle_frames.SIEGE_NOTICE_AT)
    assert classifier.classify(frame).screen is Screen.BATTLE_ACTIVE
    # Under a window the same picture is darker: no battle.
    assert classifier.classify(battle_frames.dimmed(frame)).screen is Screen.UNKNOWN


def test_the_same_notice_after_the_first_star_is_still_the_battle(classifier):
    # Not seen yet (a star came before the siege machine on 30.12., with a full castle): put
    # together from the notice and the button as it is after a star.
    frame = frames.enemy_frame(battle=True)
    notice = frames.data(battle_frames.SIEGE_NOTICE)[:, 97:]
    frames.put(frame, notice, Point(97, battle_frames.SIEGE_NOTICE_AT.y))
    assert classifier.classify(frame).screen is Screen.BATTLE
    assert classifier.classify(battle_frames.dimmed(frame)).screen is Screen.UNKNOWN


def test_with_the_first_star_the_battle_is_the_screen_known_before(classifier):
    # The red button says "end battle" again: the same template as before any deployment.
    frame = frames.enemy_frame(battle=True)
    assert classifier.classify(frame).screen is Screen.BATTLE
    frames.put(frame, frames.data(battle_frames.SURRENDER), battle_frames.SURRENDER_AT)
    assert classifier.classify(frame).screen is Screen.BATTLE_ACTIVE


@pytest.mark.parametrize("screen", list(BUILDERS))
def test_a_dimmed_copy_of_a_label_is_not_the_screen(classifier, screen):
    if screen is Screen.NOTIFICATION_POPUP:
        frame = battle_frames.dimmed(BUILDERS[screen](), 0.5)
    else:
        frame = battle_frames.dimmed(BUILDERS[screen](), 0.6)
    assert classifier.classify(frame).screen is not screen


def test_the_notification_window_is_not_the_news_popup(classifier):
    # Both lie over the dimmed village. The one that asks for a setting is answered with
    # "Not now", even with a close button of the other kind on it.
    frame = battle_frames.notification_frame()
    frames.put(frame, frames.template("popup/attack_sword_dim.png"), frames.SWORD_AT)
    frames.put(frame, frames.template("popup/close_x.png"), frames.POPUP_X_AT)
    seen = classifier.classify(frame)
    assert seen.screen is Screen.NOTIFICATION_POPUP
    assert 465 <= seen.tap.x <= 487 and 495 <= seen.tap.y <= 513


def test_the_chest_of_the_treasure_hunt_stands_for_the_sword(classifier):
    """Live 26.12.: during the event the attack button shows a chest on a map."""
    village = frames.village_frame()
    frames.put(village, frames.template("village/attack_chest.png"), frames.SWORD_AT)
    assert classifier.classify(village).screen is Screen.VILLAGE
    popup = frames.popup_frame()
    frames.put(popup, frames.template("popup/attack_chest_dim.png"), frames.SWORD_AT)
    seen = classifier.classify(popup)
    assert seen.screen is Screen.POPUP and seen.tap == frames.popup_tap_point()
    dimmed = frames.village_frame(dim=0.5)
    frames.put(dimmed, frames.template("popup/attack_chest_dim.png"), frames.SWORD_AT)
    assert classifier.classify(dimmed).screen is Screen.UNKNOWN


@pytest.mark.parametrize("screen", WAITS)
def test_no_new_screen_has_a_tap(classifier, screen):
    # Except the star bonus, whose tap anchor names its button ("Claim"); the run
    # registry does not act on it all the same (below): only the attack routine does.
    seen = classifier.classify(BUILDERS[screen]())
    assert seen.screen is screen
    expected = battle_frames.STAR_CLAIM_TAP if screen is Screen.STAR_BONUS else None
    assert seen.tap == expected


@pytest.mark.parametrize("screen", WAITS)
def test_the_run_registry_only_waits_on_a_new_screen(window_config, clock, screen):
    if screen in CHEST_POINTS:
        pytest.skip("a chest is opened, see below")
    registry = build_registry(window_config, shipped_classifier(window_config), sleep=clock.sleep)
    assert registry.get(screen) is handle_unknown


def test_the_registry_of_the_emulator_backend_only_waits_too(config, clock):
    registry = build_registry(config, shipped_classifier(config), sleep=clock.sleep)
    assert all(
        registry.get(screen) is handle_unknown for screen in WAITS if screen not in CHEST_POINTS
    )


@pytest.mark.parametrize("screen", [screen for screen in WAITS if screen not in CHEST_POINTS])
def test_cocbot_run_taps_nothing_on_a_new_screen(window_config, clock, supervisor_logs, screen):
    classifier = shipped_classifier(window_config)
    rig = Rig(
        window_config,
        clock,
        frames=[BUILDERS[screen](seed) for seed in range(4)],
        classifier=classifier,
        registry=build_registry(window_config, classifier, sleep=clock.sleep),
        size=frames.SIZE,
    )
    rig.supervisor.startup()
    rig.ticks(40)
    assert rig.supervisor.state.screen is screen
    device: FakeDevice = rig.device
    assert [action for action in device.actions if action[0] != "screenshot"] == []
    assert events(supervisor_logs, "dialog_tap") == []
    assert events(supervisor_logs, "collect_tap") == []


@pytest.mark.parametrize("screen", CHEST_POINTS)
def test_a_chest_that_waits_at_the_start_is_opened(window_config, clock, screen):
    # Live 26.12.: the chest of the event came back at every start of the game.
    classifier = shipped_classifier(window_config)
    layout = load_battle_layout(frames.REPO_ROOT / "config" / "battle.toml", frames.SIZE)
    name = {shown: name for name, shown in BUTTON_SCREENS.items()}.get(screen)
    assert name or screen in ONLY_AT_THE_START
    assert name is None or layout.buttons[name].tap == CHEST_POINTS[screen]
    rig = Rig(
        window_config,
        clock,
        frames=[BUILDERS[screen](seed) for seed in range(4)],
        classifier=classifier,
        registry=build_registry(window_config, classifier, sleep=clock.sleep),
        size=frames.SIZE,
    )
    rig.supervisor.startup()
    rig.ticks(12)
    taps = [action for action in rig.device.actions if action[0] != "screenshot"]
    assert taps and set(taps) == {("tap", CHEST_POINTS[screen])}


def test_the_chest_of_the_treasure_hunt_is_recognised(classifier):
    """The same scenes in a brighter room, with a smaller "Continue"."""
    for name, at, screen in (
        ("claim_reward_en", Point(541, 630), Screen.BATTLE_RESULT),
        ("chest_tap_event_en", Point(560, 192), Screen.BONUS_CHEST),
        ("chest_continue_event_en", Point(550, 617), Screen.CHEST_REWARD),
    ):
        frame = frames.texture(3)
        frames.put(frame, frames.template(f"battle/{name}.png"), at)
        assert classifier.classify(frame).screen is screen


@pytest.mark.parametrize("screen", WAITS)
def test_cocbot_run_treats_a_game_that_sits_on_a_new_screen_like_an_unknown_one(
    window_config, clock, supervisor_logs, screen
):
    # No routine of `cocbot run` leads off these screens: a game that stays on one is
    # restarted after watchdog.unknown_screen_s, as before the screen had a name.
    fast = replace(
        window_config, watchdog=replace(window_config.watchdog, unknown_screen_s=10, frozen_s=999)
    )
    classifier = shipped_classifier(fast)
    rig = Rig(
        fast,
        clock,
        frames=[BUILDERS[screen](seed) for seed in range(4)],
        classifier=classifier,
        registry=build_registry(fast, classifier, sleep=clock.sleep),
        size=frames.SIZE,
    )
    rig.supervisor.startup()
    assert rig.ticks(6) == [Action.NONE] * 5 + [Action.RESTART_GAME]
    assert rig.supervisor.state.screen is screen
    taps = [action for action in rig.device.actions if action[0] != "screenshot"]
    assert set(taps) <= {("tap", CHEST_POINTS.get(screen))}
    (escalation,) = events(supervisor_logs, "escalation")
    assert "symptom=unknown_screen" in escalation.getMessage()
