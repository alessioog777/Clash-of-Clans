"""The attack routine against a model of the game (tests/attack_rig.py): the plan, the
checks after every tap, blocked points, the reward popup, the ways home."""

import logging
from dataclasses import replace

import frames
import pytest
from attack_rig import AttackSim, army, quick_classifier, shipped_attack_layout
from scout_rig import RECTS

from cocbot.attack import Attack, AttackStatus
from cocbot.attack_battle import Battle
from cocbot.attack_tap import BUDGETS
from cocbot.battle_layout import contains
from cocbot.geometry import Point
from cocbot.handlers import DryRunDevice
from cocbot.state import Screen
from cocbot.troop_bar import CardState


@pytest.fixture
def cfg(config):
    return config.scout


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


@pytest.fixture
def sim(clock) -> AttackSim:
    return AttackSim(clock)


def make(cfg, sim, clock, layout=None, **kwargs) -> Attack:
    return Attack(
        cfg,
        layout if layout is not None else shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
        **kwargs,
    )


def accept(_loot) -> bool:
    return True


def events(logs, name: str) -> list[str]:
    return [r.getMessage() for r in logs.records if f"event={name}" in r.getMessage()]


FULL = {
    "barbarian_king": 1,
    "pekka": 11,
    "overgrowth_spell": 5,
    "wall_wrecker": 1,
    "grand_warden": 1,
    "archer_queen": 1,
    "archer": 5,
    "rage_spell": 1,
}
# What the attack routine taps before the battle is over.
MAP_KINDS = frozenset({"zoom", "card", "deploy", "spell", "ability", "end_battle"})
SW = [Point(271, 464), Point(183, 398), Point(227, 431), Point(315, 497), Point(358, 529)]


def assert_clean(sim: AttackSim) -> None:
    """Nothing was touched that must never be touched, and no tap fell on a popup."""
    assert sim.bad == []
    assert all(state != "popup" for state, _ in sim.taps)


def assert_home_after_battle(sim: AttackSim, result) -> None:
    assert_clean(sim)
    assert result.home and sim.state == "village"
    assert "end_battle" not in sim.pressed


def assert_free_end(sim: AttackSim, result) -> None:
    """The battle was ended before anything was out."""
    assert_clean(sim)
    assert result.status is AttackStatus.ABORTED
    assert result.home and sim.state == "village"
    assert sim.deployed == [] and sim.pressed[-1] == "end_battle"


def test_a_whole_attack(cfg, sim, clock, logs):
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE and result.reason == ""
    assert result.committed
    assert_home_after_battle(sim, result)
    assert result.report.deployed == FULL
    assert result.report.wasted == []
    assert sorted(result.report.abilities) == ["archer_queen", "barbarian_king", "grand_warden"]
    assert sorted(sim.abilities) == sorted(result.report.abilities)
    # The hero first, then the line: two P.E.K.K.A on each of the five points.
    assert sim.deployed[0] == ("barbarian_king", SW[0])
    line = [point for unit, point in sim.deployed[1:11]]
    assert line == [p for p in (SW[1], SW[2], SW[0], SW[3], SW[4]) for _ in range(2)]
    assert sim.deployed[11] == ("overgrowth_spell", Point(600, 335))
    assert sim.card("overgrowth_spell").count == 0
    assert sim.card("pekka").state is CardState.EMPTY
    assert sim.pressed[-3:] == ["go_home", "notification_close", "chest_continue"]
    assert sim.chest_hits == 4
    assert result.battle is not None
    assert (result.battle.stars, result.battle.percent, result.battle.gold) == (3, 100, 535150)
    assert [w[2] for w in sim.wheels] == [1, -6, -2]
    assert len(events(logs, "attack_commit")) == 1
    assert events(logs, "attack_end")[0].startswith("event=attack_end status=done committed=True")


def test_no_village_is_accepted(cfg, sim, clock):
    result = make(cfg, sim, clock).run(1, lambda loot: False)
    assert result.status is AttackStatus.NO_TARGET
    assert result.home and not result.committed and result.taps == []
    assert sim.map_taps == [] and sim.wheels == [] and sim.state == "village"
    assert sim.pressed == ["attack", "find_match", "start_search", "next", "end_battle"]


def test_the_second_village_is_attacked(cfg, sim, clock):
    seen = []

    def decide(loot) -> bool:
        seen.append(loot)
        return len(seen) == 2

    result = make(cfg, sim, clock).run(3, decide)
    assert result.status is AttackStatus.DONE
    assert sim.pressed.count("next") == 1 and sim.enemy == "e2"
    assert_home_after_battle(sim, result)


def test_a_dry_run_sends_nothing(cfg, sim, clock):
    result = make(cfg, DryRunDevice(sim), clock).run(0, accept)
    assert result.status is AttackStatus.DRY_RUN
    assert sim.taps == [] and sim.wheels == [] and sim.pressed == []
    assert result.home and not result.committed


def test_without_a_proven_zoom_the_battle_is_ended_for_free(cfg, sim, clock):
    sim.zoom_needed = 100  # every turn of the wheel still moves the view
    result = make(cfg, sim, clock).run(0, accept)
    assert_free_end(sim, result)
    assert "not known to be zoomed out" in result.reason
    assert sim.map_taps == [] and not result.committed
    assert [w[2] for w in sim.wheels] == [1, -6, -2, -2, -2, -2, -2]


def test_a_view_that_never_rests_ends_the_battle_for_free(cfg, sim, clock):
    sim.zoom_anim_s = 1000.0
    result = make(cfg, sim, clock).run(0, accept)
    assert_free_end(sim, result)
    assert "did not come to rest" in result.reason
    assert sim.map_taps == []


def test_a_view_that_swings_back_counts_as_zoomed_out(cfg, sim, clock):
    sim.bounce_s = 0.9
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE
    assert result.report.deployed == FULL


def test_an_unreadable_troop_bar_ends_the_battle_for_free(cfg, sim, clock, logs):
    kept = []
    attack = Attack(
        cfg,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=lambda frame: None,
        bar_dump=lambda unit, bar: kept.append((unit, bar.shape)),
    )
    result = attack.run(0, accept)
    assert_free_end(sim, result)
    assert result.reason == "the troop bar could not be read"
    assert kept == [("unread", (150, 1200, 3))]
    assert "attack_bar_unread" in logs.text
    assert sim.wheels == [] and sim.map_taps == []


def test_a_red_edge_is_given_up_after_two_blocked_points(cfg, sim, clock, logs):
    sim.red = {"sw"}
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE
    assert_home_after_battle(sim, result)
    assert result.report.deployed == FULL
    # Two taps on each of two points, then the next edge.
    assert (
        result.report.wasted
        == ["deploy barbarian_king sw1"] * 2 + ["deploy barbarian_king sw6"] * 2
    )
    assert [m for m in events(logs, "attack_point_blocked")] == [
        "event=attack_point_blocked point=sw1",
        "event=attack_point_blocked point=sw6",
    ]
    assert events(logs, "attack_next_edge") == ["event=attack_next_edge edge=se verified=True"]
    assert all(sim.edge_of(point) == "se" for unit, point in sim.deployed if "spell" not in unit)


def test_the_next_edge_is_logged_with_its_verified_flag(cfg, sim, clock, logs):
    layout = shipped_attack_layout()
    deploy = dict(layout.battle.deploy)
    deploy["se"] = replace(deploy["se"], verified=False)
    layout = replace(layout, battle=replace(layout.battle, deploy=deploy))
    sim.red = {"sw"}
    result = make(cfg, sim, clock, layout=layout).run(0, accept)
    assert result.status is AttackStatus.DONE
    assert events(logs, "attack_next_edge") == ["event=attack_next_edge edge=se verified=False"]


def test_when_every_edge_is_red_nothing_is_deployed_and_the_battle_is_ended_for_free(
    cfg, sim, clock
):
    sim.red = {"sw", "se", "nw", "ne"}
    result = make(cfg, sim, clock).run(0, accept)
    assert_free_end(sim, result)
    assert result.committed  # taps were sent to the map; the bar proved that none took
    assert "no deploy point of any edge" in result.reason
    assert len(result.report.wasted) == 16 and len(sim.map_taps) == 16


def test_a_point_that_takes_no_troop_twice_is_blocked_and_its_neighbour_used(
    cfg, sim, clock, monkeypatch
):
    # One by one; a row that comes up short is made up for this way (test_attack_row).
    monkeypatch.setattr(Battle, "_row", lambda self, unit, numbers: 0)
    sim.red_points = {SW[2]}
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE
    assert result.report.deployed == FULL
    assert result.report.wasted == ["deploy pekka sw3"] * 2
    assert [p for _, p in sim.deployed].count(SW[2]) == 0
    # Its two P.E.K.K.A went to the nearest free point instead.
    assert [point for unit, point in sim.deployed if unit == "pekka"].count(Point(250, 448)) == 2


@pytest.mark.parametrize("what", ["map", "card", "go_home", "chest", "notification_close"])
def test_a_swallowed_input_is_repeated_after_a_fresh_look(cfg, sim, clock, what):
    sim.drop = [what]
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE
    assert_home_after_battle(sim, result)
    assert result.report.deployed == FULL
    expected = {"map": ["deploy barbarian_king sw1"], "card": ["card barbarian_king"]}
    assert result.report.wasted == expected.get(what, [])


def test_every_tap_follows_a_frame_that_was_taken_after_the_tap_before(cfg, sim, clock):
    shots: list[int] = []
    tap = sim.tap

    def counting(point):
        shots.append(sim.screenshots)
        tap(point)

    sim.tap = counting
    sim.drop = ["map", "map", "card"]
    make(cfg, sim, clock).run(0, accept)
    # At least the look and the second look lie between two taps.
    assert all(later - earlier >= 2 for earlier, later in zip(shots, shots[1:], strict=False))


def test_nothing_is_sent_while_a_reward_popup_covers_the_battle(cfg, sim, clock, logs):
    sim.popups = [2.0, 20.0, 45.0]
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE
    assert_home_after_battle(sim, result)
    assert result.report.deployed == FULL
    assert sorted(sim.abilities) == ["archer_queen", "barbarian_king", "grand_warden"]


def test_a_popup_that_does_not_close_ends_the_plan_and_the_routine_waits(cfg, sim, clock):
    sim.popups, sim.popup_s = [2.0], 100000.0
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.ABORTED and not result.home
    assert result.left_on is Screen.REWARD_POPUP
    assert_clean(sim)
    assert sim.state == "popup"


def test_units_that_are_not_in_the_bar_are_left_out(cfg, sim, clock, logs):
    sim.cards = army(["archer", "pekka", "rage_spell"])
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE
    assert result.report.deployed == {"pekka": 11, "archer": 5, "rage_spell": 1}
    assert result.report.abilities == []
    assert len(events(logs, "attack_step_skipped")) == 11
    assert_home_after_battle(sim, result)


def test_the_red_button_is_never_tapped_once_something_is_out(cfg, sim, clock):
    # The star comes while troops are still being put down: the button says "end battle"
    # again, on the screen that was free before.
    sim.star_at = 4.0
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE
    assert_home_after_battle(sim, result)
    assert not any(contains(RECTS["end_battle"], point) for state, point in sim.taps)


def test_a_battle_that_does_not_end_is_waited_for_and_then_left(cfg, sim, clock):
    sim.battle_s = 100000.0
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.ABORTED and not result.home
    assert result.left_on is Screen.BATTLE
    assert "the home village was not reached (last screen: battle)" in result.reason
    assert_clean(sim)
    assert sim.state == "fighting"


def test_a_slow_troop_bar_is_waited_for(cfg, sim, clock):
    sim.lag_s = 1.2
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE
    assert result.report.deployed == FULL and result.report.wasted == []
    assert len(sim.deployed) == 26


@pytest.mark.parametrize(
    ("homecoming", "pressed"),
    [
        ([], ["go_home"]),
        (["chest"], ["go_home", "chest_continue"]),
        (["notification"], ["go_home", "notification_close"]),
        (["news", "chest"], ["go_home", "chest_continue"]),
        (["rate"], ["go_home", "rate_never"]),
        (["lost"], ["go_home", "try_again"]),
        # The battle that wins the fifth star: the bonus is claimed, which opens the chest.
        (["star_bonus"], ["go_home", "star_bonus_claim", "chest_continue"]),
    ],
)
def test_what_the_game_shows_after_a_battle_is_closed(cfg, sim, clock, homecoming, pressed):
    sim.homecoming = list(homecoming)
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE
    assert_home_after_battle(sim, result)
    assert sim.pressed[-len(pressed) :] == pressed
    assert result.reconnected == ("lost" in homecoming)


def test_the_way_home_through_the_star_bonus(cfg, sim, clock, logs):
    # Live 19.12.: result, "Return Home", clouds, "Star Bonus received!" (English
    # crops), "Claim", the chest tapped open, "Continue", the village.
    sim.homecoming = ["star_bonus"]
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE
    assert_home_after_battle(sim, result)
    after = [(tap.kind, tap.screen) for tap in result.taps if tap.kind not in MAP_KINDS]
    assert after == [
        ("go_home", Screen.BATTLE_RESULT),
        ("star_bonus_claim", Screen.STAR_BONUS),
        *[("chest", Screen.BONUS_CHEST)] * sim.chest_needed,
        ("chest_continue", Screen.CHEST_REWARD),
    ]
    claim = next(tap for tap in result.taps if tap.kind == "star_bonus_claim")
    assert claim.point == Point(600, 590)
    assert sim.pressed[-3:] == ["go_home", "star_bonus_claim", "chest_continue"]
    assert events(logs, "attack_result") == [
        "event=attack_result stars=3 percent=100 gold=535150 elixir=513161 dark_elixir=3934"
    ]


def test_a_chest_that_does_not_open_is_left_after_the_budget(cfg, sim, clock):
    sim.chest_needed = 1000
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.ABORTED and not result.home
    assert result.left_on in (Screen.BONUS_CHEST, Screen.UNKNOWN)
    assert sim.chest_hits == BUDGETS["chest"]
    assert_clean(sim)


def test_the_village_counts_only_once_it_stays(cfg, sim, clock):
    # The chest scene opens by itself after the village was already on screen.
    sim.homecoming, sim.scene_gap_s = ["notification", "chest"], 5.0
    result = make(cfg, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE and sim.state == "village"
    assert sim.chest_hits == 4


@pytest.mark.parametrize("where", ["scout", "fighting"])
def test_ctrl_c_goes_home_first(cfg, sim, clock, where, logs):
    if where == "scout":
        sim.interrupt_wheel = True
    else:
        sim.interrupt_tap_in = "fighting"
    with pytest.raises(KeyboardInterrupt):
        make(cfg, sim, clock).run(0, accept)
    assert_clean(sim)
    assert sim.state == "village"
    assert (sim.pressed[-1] == "end_battle") is (where == "scout")
    assert len(events(logs, "attack_interrupted")) == 1
    assert "home=True" in events(logs, "attack_end")[0]


def test_ctrl_c_on_the_way_home_ends_at_once(cfg, sim, clock):
    sim.interrupt_tap_in = "fighting"
    sim.interrupt_screenshot_in = "result"
    with pytest.raises(KeyboardInterrupt):
        make(cfg, sim, clock).run(0, accept)
    assert_clean(sim)
    assert sim.state == "result"


@pytest.mark.parametrize("state", ["scout", "fighting"])
def test_a_device_error_in_the_battle_leads_home(cfg, sim, clock, state):
    if state == "scout":
        sim.interrupt_wheel = False
        sim.zoom_needed = 3
    sim.fail_in = state
    result = make(cfg, sim, clock).run(0, accept)
    assert_clean(sim)
    assert result.home and sim.state == "village"
    assert "the window is gone" in result.reason
    assert result.status is AttackStatus.ABORTED


def test_an_unexpected_exception_goes_home_first(cfg, sim, clock):
    calls = []

    def broken(frame):
        calls.append(1)
        if len(calls) == 40:
            raise RuntimeError("a bug")
        return sim.read_bar(frame)

    attack = Attack(
        cfg,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=broken,
    )
    with pytest.raises(RuntimeError):
        attack.run(0, accept)
    assert_clean(sim)
    assert sim.state == "village"
