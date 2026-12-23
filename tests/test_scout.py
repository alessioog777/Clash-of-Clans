"""The scout routine against a model of the game (tests/scout_rig.py): the walk, its
time-outs, unexpected screens, the dry run and the guards around every tap."""

import logging
from dataclasses import replace

import frames
import pytest
from fakes import FakeDevice
from scout_rig import RECTS, GameSim, shipped_classifier

from cocbot.config import MAX_SCOUT_NEXT
from cocbot.errors import InputError, ScoutError
from cocbot.geometry import Point, Region
from cocbot.handlers import DryRunDevice, TapLimiter
from cocbot.loot import Loot, read_loot
from cocbot.scout import ButtonTapper, Scout, ScoutStatus
from cocbot.scout_layout import BUTTON_SCREENS, Button, contains
from cocbot.state import Screen


@pytest.fixture
def cfg(config):
    return config.scout


@pytest.fixture
def logs(caplog, monkeypatch):
    """caplog that sees the log lines of the scout routine and of the dry-run device."""
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


@pytest.fixture
def sim(clock) -> GameSim:
    return GameSim(clock)


def make(cfg, device, clock, **kwargs) -> Scout:
    return Scout(
        cfg,
        frames.shipped_scout_layout(),
        shipped_classifier(),
        device,
        sleep=clock.sleep,
        clock=clock,
        **kwargs,
    )


def loot_of(*enemies: str) -> list[Loot]:
    return [Loot(*frames.ENEMIES[enemy]) for enemy in enemies]


def assert_only_buttons_were_tapped(sim: GameSim) -> None:
    """Every tap hit a button of the screen that was shown; none hit the map or the bar."""
    assert sim.map_taps == []
    assert len(sim.pressed) == len(sim.taps)
    layout = frames.shipped_scout_layout()
    for state, point in sim.taps:
        if state in ("scout", "battle"):
            assert not any(contains(region, point) for region in layout.forbidden)


def test_a_walk_with_two_next_taps(cfg, sim, clock, logs):
    seen = []
    result = make(cfg, sim, clock, on_enemy=seen.append).run(2)
    assert result.status is ScoutStatus.DONE
    assert result.home and result.reason == ""
    assert [enemy.loot for enemy in result.enemies] == loot_of("e1", "e2", "e3")
    assert [enemy.number for enemy in result.enemies] == [1, 2, 3]
    assert seen == result.enemies
    assert sim.pressed == ["attack", "find_match", "start_search", "next", "next", "end_battle"]
    assert [tap.button for tap in result.taps] == sim.pressed
    assert result.next_taps == 2
    assert sim.state == "village"
    assert sim.gold_spent == 3300
    assert_only_buttons_were_tapped(sim)
    log = logs.text
    assert "event=scout_tap button=attack x=72 y=678 screen=village" in log
    assert "event=scout_tap button=next x=1100 y=570 screen=scout" in log
    assert "event=scout_enemy number=1 accepted=False gold=229459 elixir=260081" in log
    assert "event=scout_end status=done enemies=3 next_taps=2 home=True" in log


def test_every_tap_follows_a_fresh_frame_of_the_buttons_screen(cfg, sim, clock):
    result = make(cfg, sim, clock).run(1)
    assert [(tap.button, tap.screen) for tap in result.taps] == [
        ("attack", Screen.VILLAGE),
        ("find_match", Screen.ATTACK_MENU),
        ("start_search", Screen.ARMY_WINDOW),
        ("next", Screen.SCOUT),
        ("end_battle", Screen.SCOUT),
    ]
    assert [state for state, _ in sim.taps] == [
        "village",
        "attack_menu",
        "army_window",
        "scout",
        "scout",
    ]


def test_without_next_taps_one_village_is_scouted(cfg, sim, clock):
    result = make(cfg, sim, clock).run(0)
    assert result.status is ScoutStatus.DONE and result.home
    assert [enemy.loot for enemy in result.enemies] == loot_of("e1")
    assert sim.pressed == ["attack", "find_match", "start_search", "end_battle"]


def test_the_default_number_of_next_taps_comes_from_the_configuration(cfg, sim, clock):
    assert cfg.max_next == 5
    result = make(replace(cfg, max_next=1), sim, clock).run()
    assert result.next_taps == 1 and len(result.enemies) == 2


@pytest.mark.parametrize("value", [-1, MAX_SCOUT_NEXT + 1, 2.0, True])
def test_max_next_has_a_hard_cap(cfg, sim, clock, value):
    with pytest.raises(InputError, match="between 0 and 60"):
        make(cfg, sim, clock).run(value)
    assert sim.taps == [] and sim.screenshots == 0


def test_the_cap_itself_is_allowed(cfg, sim, clock):
    result = make(cfg, sim, clock).run(MAX_SCOUT_NEXT)
    assert result.status is ScoutStatus.DONE
    assert result.next_taps == 60 and len(result.enemies) == 61
    assert_only_buttons_were_tapped(sim)


def test_an_accepted_village_is_left_on_screen(cfg, sim, clock):
    result = make(cfg, sim, clock).run(5, decide=lambda loot: loot.gold == 247069)
    assert result.status is ScoutStatus.ACCEPTED
    assert not result.home
    assert [enemy.accepted for enemy in result.enemies] == [False, True]
    assert sim.pressed == ["attack", "find_match", "start_search", "next"]
    assert sim.state == "scout"
    assert_only_buttons_were_tapped(sim)


def test_a_failing_decision_goes_home(cfg, sim, clock):
    def decide(_loot):
        raise ValueError("boom")

    result = make(cfg, sim, clock).run(3, decide=decide)
    assert result.status is ScoutStatus.ABORTED
    assert "decision callback failed: boom" in result.reason
    assert result.home and sim.state == "village"
    assert sim.pressed[-1] == "end_battle"


def test_a_dry_run_sends_nothing_and_stops_at_the_first_tap(cfg, sim, clock, logs):
    result = make(cfg, DryRunDevice(sim), clock).run(3)
    assert result.status is ScoutStatus.DRY_RUN
    assert "'attack' would be tapped" in result.reason
    assert result.home
    assert sim.taps == []
    assert result.enemies == []
    assert "event=dry_tap x=72 y=678" in logs.text
    assert "event=scout_would_tap button=attack" in logs.text
    assert "event=scout_tap " not in logs.text


@pytest.mark.parametrize("state", ["attack_menu", "army_window", "searching", "dialog"])
def test_not_starting_on_the_village_taps_nothing(cfg, clock, state, home_wait):
    sim = GameSim(clock, state=state)
    sim.search_never_ends = True
    result = make(cfg, sim, clock).run(2)
    assert result.status is ScoutStatus.ABORTED
    assert "not on the home village" in result.reason
    assert not result.home
    assert sim.taps == []


def test_starting_on_an_enemy_village_ends_that_battle(cfg, clock):
    sim = GameSim(clock, state="scout")
    sim.enemy_index = 0
    result = make(cfg, sim, clock).run(2)
    assert result.status is ScoutStatus.ABORTED
    assert result.home and sim.pressed == ["end_battle"]
    assert_only_buttons_were_tapped(sim)


@pytest.mark.parametrize("button", ["attack", "find_match", "start_search"])
def test_a_tap_without_effect_is_repeated_once(cfg, sim, clock, button, logs):
    sim.ignore = [button]
    result = make(cfg, sim, clock).run(0)
    assert result.status is ScoutStatus.DONE
    assert sim.pressed.count(button) == 2
    assert f"event=scout_tap_ignored button={button}" in logs.text
    assert sim.gold_spent == 1100


def test_a_button_that_never_works_ends_the_run(cfg, sim, clock):
    sim.ignore = ["attack"] * 5
    result = make(cfg, sim, clock).run(2)
    assert result.status is ScoutStatus.ABORTED
    assert "'attack' had no effect" in result.reason
    assert sim.pressed == ["attack", "attack"]
    assert result.home


def test_a_stuck_attack_menu_is_reported_and_left_alone(cfg, sim, clock):
    sim.ignore = ["find_match"] * 5
    result = make(cfg, sim, clock).run(2)
    assert result.status is ScoutStatus.ABORTED
    assert "'find_match' had no effect" in result.reason
    assert not result.home
    assert sim.pressed == ["attack", "find_match", "find_match"]
    # Nothing was tried to close the menu: the routine has no button for that.
    assert sim.state == "attack_menu"


def test_an_ignored_next_tap_counts_against_the_limit(cfg, sim, clock, logs):
    sim.ignore = ["next"]
    result = make(cfg, sim, clock).run(2)
    assert result.status is ScoutStatus.DONE and result.home
    assert result.next_taps == 2
    assert [enemy.loot for enemy in result.enemies] == loot_of("e1", "e2")
    assert sim.gold_spent == 2200
    assert "event=scout_tap_ignored button=next" in logs.text
    assert_only_buttons_were_tapped(sim)


def test_taps_on_one_button_keep_the_minimum_interval(cfg, sim, clock):
    sim.ignore = ["next", "next", "end_battle"]
    result = make(cfg, sim, clock).run(3)
    by_button: dict[str, list[float]] = {}
    for tap in result.taps:
        by_button.setdefault(tap.button, []).append(tap.at)
    assert len(by_button["next"]) == 3 and len(by_button["end_battle"]) == 2
    for times in by_button.values():
        assert all(b - a >= cfg.tap_min_interval_s for a, b in zip(times, times[1:], strict=False))


def test_a_search_that_never_finds_anyone_times_out(cfg, sim, clock, logs, home_wait):
    sim.search_never_ends = True
    result = make(cfg, sim, clock).run(2)
    assert result.status is ScoutStatus.ABORTED
    assert "no enemy village appeared within 40 s" in result.reason
    assert not result.home
    assert sim.pressed == ["attack", "find_match", "start_search"]
    # The clouds are still there: the routine watches them far longer than home_timeout_s
    # and says clearly that it left the game in a search.
    assert cfg.home_timeout_s < home_wait
    assert home_wait <= clock.now < cfg.search_timeout_s + home_wait + 20
    assert result.left_on is Screen.ATTACK_SEARCH
    assert "WARNING: the game was left on the screen 'attack_search'" in result.reason
    assert "event=scout_left_unattended screen=attack_search" in logs.text


def test_an_unknown_dialog_is_never_tapped(cfg, sim, clock):
    sim.instead_of_enemy = "dialog"
    result = make(cfg, sim, clock).run(2)
    assert result.status is ScoutStatus.ABORTED
    assert result.reason == "unexpected screen: system_dialog"
    assert not result.home
    assert sim.pressed == ["attack", "find_match", "start_search"]
    assert sim.state == "dialog"


def test_when_the_countdown_runs_out_the_battle_is_ended(cfg, clock):
    # The battle starts while the loot is still being read: "next" is gone.
    sim = GameSim(clock, countdown_s=0.2)
    result = make(cfg, sim, clock).run(3)
    assert result.status is ScoutStatus.ABORTED
    assert "'next' cannot be tapped (screen: battle)" in result.reason
    assert result.home and sim.state == "village"
    assert sim.pressed == ["attack", "find_match", "start_search", "end_battle"]
    assert sim.gold_spent == 1100
    assert_only_buttons_were_tapped(sim)


def test_next_is_not_tapped_late_in_the_countdown(cfg, sim, clock, logs):
    def slow(_loot):
        clock.advance(cfg.next_deadline_s + 1)
        return False

    result = make(cfg, sim, clock).run(3, decide=slow)
    assert result.status is ScoutStatus.DONE and result.home
    assert len(result.enemies) == 1 and result.next_taps == 0
    assert sim.pressed[-1] == "end_battle"
    assert "event=scout_next_too_late" in logs.text


def test_the_battle_can_be_ended_after_the_countdown(cfg, sim, clock):
    def very_slow(_loot):
        clock.advance(31)
        return False

    result = make(cfg, sim, clock).run(0, decide=very_slow)
    assert result.status is ScoutStatus.DONE and result.home
    assert result.taps[-1].button == "end_battle"
    assert result.taps[-1].screen is Screen.BATTLE


def test_an_unreadable_value_stays_unknown(cfg, clock):
    sim = GameSim(clock, strips={"dark_elixir": "dark_elixir_unreadable_4227_1"})
    started = clock.now
    result = make(cfg, sim, clock).run(0)
    assert result.status is ScoutStatus.DONE
    assert result.enemies[0].loot == Loot(229459, 260081, None)
    assert clock.now - started >= cfg.loot_timeout_s


def test_a_value_needs_two_reads_that_agree(cfg, clock):
    enemy = frames.enemy_frame(1)
    other = frames.enemy_frame(1, frames.enemy_strips("e2"))
    device = FakeDevice([enemy, other, other], frames.SIZE)
    scout = make(cfg, device, clock)
    scout._look()
    assert scout._confirmed_loot() == Loot(*frames.ENEMIES["e2"])
    assert device.actions.count(("screenshot",)) == 3


def test_loot_is_only_read_from_the_scout_screen(cfg, clock):
    # The second frame has the same loot rows but not the end-battle button (a fade): it
    # is not the scout screen, so its values confirm nothing.
    enemy = frames.enemy_frame(1)
    faded = enemy.copy()
    at = frames.END_BATTLE_AT
    faded[at.y : at.y + 34, at.x : at.x + 120] = frames.texture(9)[:34, :120]
    assert shipped_classifier().classify(faded).screen is Screen.UNKNOWN
    assert read_loot(faded, frames.shipped_scout_layout().loot).complete
    device = FakeDevice([enemy, faded], frames.SIZE)
    scout = make(cfg, device, clock)
    scout._look()
    assert scout._confirmed_loot() == Loot()


def test_a_device_error_ends_the_run(cfg, sim, clock):
    # The 16th look is on the first enemy village.
    sim.fail_screenshot_at = 16
    result = make(cfg, sim, clock).run(2)
    assert result.status is ScoutStatus.ABORTED
    assert result.reason == "the window is gone"
    # The way home works again: the battle is ended and the village is reached.
    assert sim.pressed == ["attack", "find_match", "start_search", "end_battle"]
    assert result.home and sim.map_taps == []


# --- the tapper ---


def tapper_for(device, clock, layout=None, max_taps=10, interval=2.0) -> ButtonTapper:
    return ButtonTapper(
        device,
        frames.shipped_classifier(),
        layout or frames.shipped_scout_layout(),
        TapLimiter(interval),
        clock,
        max_taps,
    )


@pytest.mark.parametrize(
    ("frame", "allowed"),
    [
        (frames.village_frame(1), {"attack"}),
        (frames.attack_menu_frame(1), {"find_match"}),
        (frames.army_window_frame(1), {"start_search"}),
        (frames.enemy_frame(1), {"next", "end_battle"}),
        (frames.enemy_frame(1, battle=True), {"end_battle"}),
        (frames.clouds_frame(1), set()),
        (frames.texture(1), set()),
        (frames.popup_frame(1), set()),
        (frames.dialog_frame(1), set()),
        (frames.attack_menu_frame(1, dim=0.55), set()),
    ],
)
def test_a_button_is_tapped_only_on_its_own_screen(clock, frame, allowed):
    for name in BUTTON_SCREENS:
        device = FakeDevice([frame], frames.SIZE)
        tapped, seen = tapper_for(device, clock).press(name)
        assert tapped == (name in allowed)
        taps = [action for action in device.actions if action[0] == "tap"]
        if tapped:
            assert taps == [("tap", frames.shipped_scout_layout().buttons[name].tap)]
            assert contains(RECTS[name], taps[0][1])
            # Two frames were taken before the tap: one to classify, one right before it.
            assert device.actions == [("screenshot",), ("screenshot",), taps[0]]
        else:
            assert taps == []
        assert seen.screen is frames.shipped_classifier().classify(frame).screen


def test_the_tapper_knows_only_the_buttons_of_the_layout(clock):
    device = FakeDevice([frames.enemy_frame(1)], frames.SIZE)
    tapper = tapper_for(device, clock)
    for name in ("deploy", "troop_1", "", "map"):
        with pytest.raises(ScoutError, match="no button"):
            tapper.press(name)
    assert not hasattr(tapper, "tap")
    assert device.actions == []


@pytest.mark.parametrize("point", [Point(600, 300), Point(160, 690), Point(432, 590)])
@pytest.mark.parametrize("name", ["next", "end_battle"])
def test_a_forged_layout_cannot_send_a_tap_into_the_map_or_the_troop_bar(clock, name, point):
    layout = frames.shipped_scout_layout()
    forged = Button(name, BUTTON_SCREENS[name], point, Region(0, 0, 1200, 750))
    layout = replace(layout, buttons={**layout.buttons, name: forged})
    device = FakeDevice([frames.enemy_frame(1)], frames.SIZE)
    with pytest.raises(ScoutError, match="forbidden region"):
        tapper_for(device, clock, layout).press(name)
    assert device.actions == []


def test_a_forged_layout_ends_a_run_without_a_tap_on_the_enemy_village(cfg, sim, clock):
    layout = frames.shipped_scout_layout()
    forged = Button("next", BUTTON_SCREENS["next"], Point(600, 300), Region(0, 0, 1200, 750))
    layout = replace(layout, buttons={**layout.buttons, "next": forged})
    scout = Scout(cfg, layout, shipped_classifier(), sim, sleep=clock.sleep, clock=clock)
    result = scout.run(2)
    assert result.status is ScoutStatus.ABORTED
    assert "forbidden region" in result.reason
    assert sim.map_taps == []
    assert result.home and sim.pressed[-1] == "end_battle"


def test_the_limiter_blocks_a_second_tap_on_the_same_button(clock):
    device = FakeDevice([frames.enemy_frame(1)], frames.SIZE)
    tapper = tapper_for(device, clock)
    assert tapper.press("next")[0]
    assert not tapper.press("next")[0]
    assert tapper.press("end_battle")[0]
    clock.advance(2.0)
    assert tapper.press("next")[0]
    assert [tap.button for tap in tapper.taps] == ["next", "end_battle", "next"]


def test_the_tap_budget_of_a_run_is_a_hard_stop(clock):
    device = FakeDevice([frames.enemy_frame(1)], frames.SIZE)
    tapper = tapper_for(device, clock, max_taps=2, interval=0.1)
    for _ in range(2):
        clock.advance(1)
        assert tapper.press("next")[0]
    clock.advance(1)
    with pytest.raises(ScoutError, match="tap budget"):
        tapper.press("next")
    assert sum(1 for action in device.actions if action[0] == "tap") == 2


def test_a_run_never_taps_more_than_its_budget(cfg, clock, home_wait):
    # Every tap is swallowed: the run ends by itself after a bounded number of taps.
    sim = GameSim(clock, state="scout")
    sim.enemy_index = 0
    sim.ignore = ["end_battle"] * 50
    result = make(cfg, sim, clock).run(MAX_SCOUT_NEXT)
    assert result.status is ScoutStatus.ABORTED and not result.home
    assert sim.pressed == ["end_battle"] * 3
