from dataclasses import replace

import pytest

from cocbot.watchdog import Action, Decision, Symptom, Watchdog

THRESHOLDS = {
    Symptom.DEVICE_LOST: 30,
    Symptom.NOT_FOREGROUND: 20,
    Symptom.NO_FRAME: 180,
    Symptom.FROZEN: 180,
    Symptom.UNKNOWN_SCREEN: 300,
    Symptom.STUCK_SCREEN: 120,
}


@pytest.fixture
def cfg(config):
    return config.watchdog


@pytest.fixture
def watchdog(cfg):
    return Watchdog(cfg)


def test_default_thresholds_match_the_table(cfg):
    assert cfg.device_lost_s == THRESHOLDS[Symptom.DEVICE_LOST]
    assert cfg.not_foreground_s == THRESHOLDS[Symptom.NOT_FOREGROUND]
    assert cfg.frozen_s == THRESHOLDS[Symptom.FROZEN]
    assert cfg.unknown_screen_s == THRESHOLDS[Symptom.UNKNOWN_SCREEN]
    assert cfg.stuck_screen_s == THRESHOLDS[Symptom.STUCK_SCREEN]


def test_no_symptoms_means_no_action(watchdog):
    for now in (0.0, 1000.0, 100000.0):
        assert watchdog.observe(set(), now) == Decision(Action.NONE)
    assert (watchdog.game_restarts, watchdog.emulator_restarts) == (0, 0)


@pytest.mark.parametrize("symptom", list(Symptom))
def test_a_symptom_escalates_exactly_at_its_threshold(watchdog, symptom):
    threshold = THRESHOLDS[symptom]
    assert watchdog.observe({symptom}, 100.0).action is Action.NONE
    assert watchdog.observe({symptom}, 100.0 + threshold - 0.1).action is Action.NONE
    decision = watchdog.observe({symptom}, 100.0 + threshold)
    assert decision.symptom is symptom
    assert decision.duration_s == threshold
    if symptom is Symptom.DEVICE_LOST:
        assert decision.action is Action.RESTART_EMULATOR
        assert (decision.game_restarts, decision.emulator_restarts) == (0, 1)
    else:
        assert decision.action is Action.RESTART_GAME
        assert (decision.game_restarts, decision.emulator_restarts) == (1, 0)


def test_a_one_tick_gap_restarts_the_timer(watchdog):
    watchdog.observe({Symptom.NOT_FOREGROUND}, 0.0)
    watchdog.observe({Symptom.NOT_FOREGROUND}, 18.0)
    watchdog.observe(set(), 19.0)
    assert watchdog.observe({Symptom.NOT_FOREGROUND}, 20.0).action is Action.NONE
    assert watchdog.observe({Symptom.NOT_FOREGROUND}, 39.9).action is Action.NONE
    assert watchdog.observe({Symptom.NOT_FOREGROUND}, 40.0).action is Action.RESTART_GAME


def test_the_timer_restarts_after_an_escalation(watchdog):
    watchdog.observe({Symptom.NOT_FOREGROUND}, 0.0)
    assert watchdog.observe({Symptom.NOT_FOREGROUND}, 20.0).action is Action.RESTART_GAME
    # The symptom is still there, but it has to last a full threshold again.
    assert watchdog.observe({Symptom.NOT_FOREGROUND}, 21.0).action is Action.NONE
    assert watchdog.observe({Symptom.NOT_FOREGROUND}, 40.9).action is Action.NONE
    decision = watchdog.observe({Symptom.NOT_FOREGROUND}, 41.0)
    assert (decision.action, decision.game_restarts) == (Action.RESTART_GAME, 2)


def test_priority_order_when_several_symptoms_expire_together(cfg):
    cfg = replace(cfg, unknown_screen_s=10, frozen_s=10, not_foreground_s=10, device_lost_s=10)
    order = [
        Symptom.DEVICE_LOST,
        Symptom.NOT_FOREGROUND,
        Symptom.NO_FRAME,
        Symptom.FROZEN,
        Symptom.UNKNOWN_SCREEN,
    ]
    for position, expected in enumerate(order):
        watchdog = Watchdog(cfg)
        present = set(order[position:])
        watchdog.observe(present, 0.0)
        assert watchdog.observe(present, 10.0).symptom is expected


def test_an_expired_symptom_wins_over_a_more_important_fresh_one(watchdog):
    watchdog.observe({Symptom.FROZEN}, 0.0)
    both = {Symptom.FROZEN, Symptom.NOT_FOREGROUND}
    watchdog.observe(both, 170.0)
    decision = watchdog.observe(both, 180.0)
    assert (decision.symptom, decision.action) == (Symptom.FROZEN, Action.RESTART_GAME)


def test_full_ladder_with_the_default_limits(watchdog):
    actions = [watchdog.escalate(Symptom.FROZEN, float(step)).action for step in range(12)]
    game, emulator = Action.RESTART_GAME, Action.RESTART_EMULATOR
    assert actions == [
        *(game, game, game, emulator),
        *(game, game, game, emulator),
        *(game, game, game, Action.GIVE_UP),
    ]
    assert (watchdog.game_restarts, watchdog.emulator_restarts) == (3, 2)
    # Giving up is stable.
    assert watchdog.escalate(Symptom.FROZEN, 99.0).action is Action.GIVE_UP


def test_the_ladder_is_reached_through_observe_too(cfg):
    watchdog = Watchdog(replace(cfg, max_game_restarts=1, max_emulator_restarts=1))
    actions = []
    now = 0.0
    for _ in range(4):
        watchdog.observe({Symptom.NOT_FOREGROUND}, now)
        now += 20.0
        actions.append(watchdog.observe({Symptom.NOT_FOREGROUND}, now).action)
        now += 1.0
    assert actions == [
        Action.RESTART_GAME,
        Action.RESTART_EMULATOR,
        Action.RESTART_GAME,
        Action.GIVE_UP,
    ]


def test_without_game_restarts_the_emulator_is_next(cfg):
    watchdog = Watchdog(replace(cfg, max_game_restarts=0))
    decision = watchdog.escalate(Symptom.UNKNOWN_SCREEN, 0.0)
    assert decision.action is Action.RESTART_EMULATOR
    assert (decision.game_restarts, decision.emulator_restarts) == (0, 1)


def test_device_lost_skips_game_restarts_and_gives_up_without_emulator_restarts(cfg):
    watchdog = Watchdog(replace(cfg, max_emulator_restarts=0))
    watchdog.observe({Symptom.DEVICE_LOST}, 0.0)
    decision = watchdog.observe({Symptom.DEVICE_LOST}, 30.0)
    assert decision.action is Action.GIVE_UP
    assert (decision.game_restarts, decision.emulator_restarts) == (0, 0)


def test_device_lost_uses_the_emulator_restarts_only(watchdog):
    actions = [watchdog.escalate(Symptom.DEVICE_LOST, float(step)).action for step in range(3)]
    assert actions == [Action.RESTART_EMULATOR, Action.RESTART_EMULATOR, Action.GIVE_UP]


def test_counters_reset_after_a_healthy_period_and_only_once(watchdog):
    watchdog.escalate(Symptom.FROZEN, 100.0)
    watchdog.settle(105.0)
    healthy = watchdog.observe(set(), 704.9)
    assert (healthy.action, healthy.counters_reset, healthy.game_restarts) == (
        Action.NONE,
        False,
        1,
    )
    reset = watchdog.observe(set(), 705.0)
    assert reset == Decision(Action.NONE, counters_reset=True)
    assert (watchdog.game_restarts, watchdog.emulator_restarts) == (0, 0)
    assert watchdog.observe(set(), 706.0) == Decision(Action.NONE)
    assert watchdog.observe(set(), 5000.0).counters_reset is False


@pytest.mark.parametrize(
    ("symptom", "ticks_with_symptom"),
    [(Symptom.NOT_FOREGROUND, 9), (Symptom.UNKNOWN_SCREEN, 145), (Symptom.FROZEN, 60)],
)
def test_a_symptom_that_keeps_recurring_below_its_threshold_is_not_healthy(
    watchdog, symptom, ticks_with_symptom
):
    watchdog.escalate(Symptom.FROZEN, 0.0)
    watchdog.settle(0.0)
    # The symptom is present nearly all the time, with one clean tick before it expires.
    now = 0.0
    while now < 3000.0:
        for _ in range(ticks_with_symptom):
            now += 2.0
            decision = watchdog.observe({symptom}, now)
            assert (decision.action, decision.counters_reset) == (Action.NONE, False)
        now += 2.0
        assert watchdog.observe(set(), now).counters_reset is False
    assert watchdog.game_restarts == 1
    # The first clean tick does not reset: a full healthy period has to pass first.
    start = now
    while now < start + 598.0:
        now += 2.0
        assert watchdog.observe(set(), now).counters_reset is False
    assert watchdog.observe(set(), now + 2.0).counters_reset is True
    assert watchdog.game_restarts == 0


def test_the_healthy_period_starts_when_the_symptom_is_gone(watchdog):
    watchdog.escalate(Symptom.NOT_FOREGROUND, 0.0)
    watchdog.settle(0.0)
    # 10 s are half of the threshold of 20 s: from then on the period is not healthy.
    for now in (500.0, 502.0, 504.0, 506.0, 508.0, 510.0):
        watchdog.observe({Symptom.NOT_FOREGROUND}, now)
    assert watchdog.observe(set(), 512.0).counters_reset is False
    assert watchdog.observe(set(), 1111.9).counters_reset is False
    assert watchdog.observe(set(), 1112.0).counters_reset is True


def test_a_short_blip_does_not_end_the_healthy_period(watchdog):
    watchdog.escalate(Symptom.FROZEN, 0.0)
    watchdog.settle(0.0)
    # Two identical frames in a row, one unrecognised frame, 8 s in the background.
    watchdog.observe({Symptom.FROZEN}, 100.0)
    watchdog.observe({Symptom.FROZEN, Symptom.UNKNOWN_SCREEN}, 102.0)
    watchdog.observe(set(), 104.0)
    for now in (300.0, 302.0, 304.0, 306.0, 308.0):
        watchdog.observe({Symptom.NOT_FOREGROUND}, now)
    assert watchdog.observe(set(), 599.9).counters_reset is False
    # No reset while a symptom is present, however young it is.
    assert watchdog.observe({Symptom.FROZEN}, 600.0).counters_reset is False
    assert watchdog.observe(set(), 602.0).counters_reset is True


def test_settle_clears_the_timers_and_restarts_the_healthy_period(watchdog):
    watchdog.observe({Symptom.NOT_FOREGROUND}, 0.0)
    watchdog.settle(19.0)
    assert watchdog.observe({Symptom.NOT_FOREGROUND}, 20.0).action is Action.NONE
    assert watchdog.observe({Symptom.NOT_FOREGROUND}, 39.9).action is Action.NONE
    assert watchdog.observe({Symptom.NOT_FOREGROUND}, 40.0).action is Action.RESTART_GAME
    # A long recovery action must not count as healthy time.
    watchdog.settle(1000.0)
    assert watchdog.observe(set(), 1599.9).counters_reset is False
    assert watchdog.observe(set(), 1600.0).counters_reset is True


def test_check_unknown_false_ignores_unknown_screens_only(cfg):
    watchdog = Watchdog(cfg, check_unknown=False)
    for now in (0.0, 300.0, 5000.0):
        assert watchdog.observe({Symptom.UNKNOWN_SCREEN}, now) == Decision(Action.NONE)
    both = {Symptom.UNKNOWN_SCREEN, Symptom.FROZEN}
    watchdog.observe(both, 6000.0)
    decision = watchdog.observe(both, 6180.0)
    assert (decision.action, decision.symptom) == (Action.RESTART_GAME, Symptom.FROZEN)


def test_an_ignored_unknown_screen_does_not_block_the_counter_reset(cfg):
    watchdog = Watchdog(cfg, check_unknown=False)
    watchdog.escalate(Symptom.FROZEN, 0.0)
    assert watchdog.observe({Symptom.UNKNOWN_SCREEN}, 600.0).counters_reset is True


def test_escalate_is_usable_directly_and_accepts_string_values(watchdog):
    decision = watchdog.escalate("no_frame", 5.0, 12.5)
    assert decision == Decision(
        Action.RESTART_GAME, symptom=Symptom.NO_FRAME, duration_s=12.5, game_restarts=1
    )
    with pytest.raises(ValueError):
        watchdog.escalate("bored", 6.0)


def test_enum_values():
    assert [symptom.value for symptom in Symptom] == [
        "device_lost",
        "not_foreground",
        "no_frame",
        "frozen",
        "unknown_screen",
        "stuck_screen",
    ]
    assert [action.value for action in Action] == [
        "none",
        "restart_game",
        "restart_emulator",
        "give_up",
    ]
