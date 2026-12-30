"""The siege card of a filled clan castle is changed to the Stone Slammer (``attack_siege``).

tests/data/troop_bar/live, all of 2026-12-24: the bar with the banner (clan_banner_bar.png,
the frame from x 100, y 630), the selected siege card as banner and as slammer (86x140, like
the cards in ../states) and the window "Change Troops" (from x 375, y 460).
"""

import logging
from dataclasses import replace

import battle_frames
import frames
import pytest
from attack_rig import quick_classifier, shipped_attack_layout
from attack_tap_rig import Recorder, banner_bar, enemy, siege_frame, tapper_for
from siege_rig import SiegeSim

from cocbot.attack import Attack, AttackStatus
from cocbot.attack_battle import Battle
from cocbot.attack_siege import with_siege
from cocbot.attack_tap import untouched
from cocbot.dimming import COUNTER_AREA
from cocbot.geometry import Point, Region
from cocbot.siege_look import BANNER, OUTSIDE, SLAMMER, find_arrows, find_choices, load_siege_looks
from cocbot.troop_bar import CardState, SlotKind, name_doubles, read_troop_bar, with_known_units
from cocbot.vision import TEMPLATES_DIR

READY, SELECTED = CardState.READY, CardState.SELECTED
BAR_AT = Point(100, 630)
SIEGE_X = 380
WINDOW = "troop_bar/live/change_troops.png"


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_troop_bar_layout()


@pytest.fixture(scope="module")
def looks():
    return load_siege_looks(TEMPLATES_DIR)


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def attack(config, sim, clock, layout=None, **kwargs):
    return Attack(
        config.scout,
        layout or shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
        **kwargs,
    ).run(0, lambda _loot: True)


def messages(logs, event: str) -> list[str]:
    return [r.getMessage() for r in logs.records if f"event={event} " in r.getMessage()]


def live_bar(card: str | None = None):
    """The live bar; ``card``: the selected siege card in its place."""
    frame = enemy().copy()
    frames.put(frame, frames.data("troop_bar/live/clan_banner_bar.png"), BAR_AT)
    if card is not None:
        frames.put_state_card(frame, frames.data(f"troop_bar/live/{card}.png"), SIEGE_X)
    return frame


# --- the pictures -------------------------------------------------------------------------


def test_the_live_bar_is_read_with_the_banner_and_both_rages(layout):
    bar = read_troop_bar(live_bar(), layout)
    assert bar is not None and bar.complete
    assert [(s.unit, s.count, s.rect.x) for s in bar.slots] == [
        ("balloon", 8, 118),
        ("dragon", 11, 202),
        ("baby_dragon", 2, 286),
        (BANNER, None, 380),
        ("archer_queen", None, 474),
        ("minion_prince", None, 557),
        ("barbarian_king", None, 642),
        ("lightning_spell", 6, 736),
        ("rage_spell", 1, 819),
        ("earthquake_spell", 3, 903),
        ("rage_spell", 1, 997),
    ]
    assert all(slot.state is READY for slot in bar.slots)


@pytest.mark.parametrize(
    ("card", "unit"), [("clan_banner_selected", BANNER), ("stone_slammer_swap_selected", SLAMMER)]
)
def test_the_selected_siege_card_is_named_and_has_the_green_button(layout, looks, card, unit):
    frame = live_bar(card)
    slot = read_troop_bar(frame, layout).slot(unit)
    assert (slot.kind, slot.state, slot.rect.x) == (SlotKind.SIEGE, SELECTED, SIEGE_X)
    assert find_arrows(frame, slot.rect, looks) == Point(433, 723)


def test_only_the_banners_card_has_the_green_button(layout, looks):
    frame = live_bar()
    points = [find_arrows(frame, s.rect, looks) for s in read_troop_bar(frame, layout).slots]
    assert points == [None] * 3 + [Point(433, 723)] + [None] * 7
    plain = frames.bar_frame(0, [(frames.data("troop_bar/live/stone_slammer.png"), SIEGE_X)])
    assert find_arrows(plain, Region(SIEGE_X, 641, 77, 103), looks) is None


@pytest.mark.parametrize("seed", range(5))
def test_the_window_is_found_over_any_village_only_when_the_frame_is_dimmed(layout, looks, seed):
    lit = enemy().copy()
    lit[170:560] = frames.texture(900 + seed)[170:560]
    dark = battle_frames.dimmed(lit)
    assert find_choices(dark, layout.icons, looks) is None
    for frame in (lit, dark):
        frames.put(frame, frames.data(WINDOW), Point(375, 460))
    assert find_choices(lit, layout.icons, looks) is None
    choices = find_choices(dark, layout.icons, looks)
    assert choices == {SLAMMER: Point(512, 542), BANNER: Point(427, 529)}


def test_the_changed_card_counts_as_untouched(layout):
    # The free "end battle" asks for the bar of the start: the siege card is the slammer now.
    before = name_doubles(read_troop_bar(live_bar(), layout))
    after = read_troop_bar(live_bar("stone_slammer_swap_selected"), layout)
    reference = with_siege(before, BANNER, SLAMMER)
    assert untouched(with_known_units(after, reference), reference)
    assert not untouched(with_known_units(after, before), before)


# --- the tapper ---------------------------------------------------------------------------


def swap_tapper(*shots):
    device = Recorder(*shots)
    tapper = tapper_for(device, banner_bar())
    tapper.reference = banner_bar()
    return tapper, device


def test_the_green_button_is_tapped_only_when_two_frames_show_it():
    tapper, device = swap_tapper(siege_frame(False))
    assert tapper.siege_swap().sent and len(device.sent) == 1
    for shots in ([siege_frame(False), enemy()], [enemy()], [siege_frame(True)]):
        tapper, device = swap_tapper(*shots)
        assert not tapper.siege_swap().sent and device.sent == []


def test_the_window_is_not_opened_in_a_war_without_counters():
    """It is known by them, so it could not be closed again."""
    for counters in (True, False):
        frame = siege_frame(False).copy()
        if not counters:
            COUNTER_AREA.crop(frame)[:] = 60
        tapper, device = swap_tapper(frame)
        tapper.by_button = True
        assert tapper.siege_swap().sent is counters and len(device.sent) == counters
        assert tapper.look().clear


def test_the_green_button_is_not_tapped_once_a_troop_may_be_out():
    tapper, device = swap_tapper(siege_frame(False))
    tapper.committed = True
    assert not tapper.siege_swap().sent and device.sent == []


@pytest.mark.parametrize("unit", [BANNER, SLAMMER, OUTSIDE])
def test_a_card_of_the_window_is_tapped_only_when_two_frames_show_it(unit):
    tapper, device = swap_tapper(siege_frame(True))
    assert tapper.siege_pick(unit).sent and len(device.sent) == 1
    popup = battle_frames.dimmed(enemy())
    frames.put(popup, frames.data(battle_frames.BANNER), battle_frames.BANNER_AT)
    both = siege_frame(True)
    frames.put(both, frames.data(battle_frames.BANNER), battle_frames.BANNER_AT)
    window = siege_frame(True)
    for shots in ([window, enemy()], [window, popup], [window, both], [enemy()], [popup], [both]):
        tapper, device = swap_tapper(*shots)
        assert not tapper.siege_pick(unit).sent and device.sent == []


def test_a_unit_the_window_does_not_show_is_not_tapped():
    tapper, device = swap_tapper(siege_frame(True))
    assert not tapper.siege_pick("wall_wrecker").sent and device.sent == []


# --- whole attacks ------------------------------------------------------------------------

ARMY = {
    "dragon": 11,
    "baby_dragon": 2,
    "barbarian_king": 1,
    "grand_warden": 1,
    "minion_prince": 1,
    "balloon": 8,
    "rage_spell": 1,
    "rage_spell_clan": 1,
    "earthquake_spell": 3,
    "lightning_spell": 6,
}


def slow_change(monkeypatch, sim, look_s: float) -> None:
    """Every screenshot of the change takes ``look_s``."""
    change = Battle._change_siege

    def slow(self, plan):
        sim.look_s = look_s
        change(self, plan)
        sim.look_s = 0.0

    monkeypatch.setattr(Battle, "_change_siege", slow)


def kinds_of(sim) -> list[str]:
    return [what for what, _ in sim.siege_taps]


def assert_whole(sim, result, siege: str) -> None:
    """Everything went out, the siege card at its point of the plan."""
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert result.report.deployed == {**ARMY, siege: 1}
    assert [point for unit, point in sim.deployed if unit == siege] == [Point(271, 464)]


def test_the_banner_is_changed_to_the_slammer_before_the_first_troop(config, clock, logs):
    sim = SiegeSim(clock)
    result = attack(config, sim, clock)
    assert_whole(sim, result, SLAMMER)
    assert kinds_of(sim) == ["swap", "slammer"] and result.report.wasted == []
    assert sim.siege.state is CardState.DEPLOYED
    assert messages(logs, "attack_siege")[0].startswith("event=attack_siege changed=True")
    kinds = [tap.kind for tap in result.taps]
    assert kinds.index("siege_swap") < kinds.index("siege_pick") < kinds.index("card")


def test_without_the_change_the_clan_troops_go_in_from_the_edge(config, clock, monkeypatch):
    # The banner's own step alone, for comparison.
    monkeypatch.setattr(Battle, "_change_siege", lambda self, plan: None)
    sim = SiegeSim(clock)
    result = attack(config, sim, clock)
    assert_whole(sim, result, BANNER)
    assert sim.siege_taps == []


@pytest.mark.parametrize("unit", [SLAMMER, "wall_wrecker"])
def test_a_siege_machine_on_the_card_costs_no_tap_and_no_time(config, clock, monkeypatch, unit):
    def run(run_clock):
        sim = SiegeSim(run_clock, siege=unit)
        assert_whole(sim, attack(config, sim, run_clock), unit)
        assert sim.siege_taps == []
        return run_clock.now, sim.screenshots

    first = run(clock)
    monkeypatch.setattr(Battle, "_change_siege", lambda self, plan: None)
    assert run(type(clock)()) == first


@pytest.mark.parametrize("look_s", [0.0, 0.25])
@pytest.mark.parametrize(
    ("fault", "taps"),
    [
        ("no_open", ["swap", "swap"]),
        ("no_slammer", ["swap", "banner"]),
        ("slammer_dead", ["swap", "slammer", "slammer", "banner"]),
    ],
)
def test_when_the_change_fails_the_banner_is_put_down(
    config, clock, logs, fault, taps, look_s, monkeypatch
):
    sim = SiegeSim(clock, {fault})
    slow_change(monkeypatch, sim, look_s)
    result = attack(config, sim, clock)
    assert_whole(sim, result, BANNER)
    assert not sim.window
    # Slow looks may leave no time for the second try, but always for closing the window.
    sent = kinds_of(sim)
    assert sent == taps or (look_s and sent[:1] == ["swap"] and len(sent) < len(taps))
    (line,) = messages(logs, "attack_siege")
    assert "changed=False" in line and float(line.rsplit("=", 1)[1]) <= 6.0


def test_a_swallowed_tap_is_made_up_for_by_the_second_try(config, clock):
    sim = SiegeSim(clock)
    sim.swallow = 1
    result = attack(config, sim, clock)
    assert_whole(sim, result, SLAMMER)
    assert kinds_of(sim) == ["swap", "swap", "slammer"]


@pytest.mark.parametrize("look_s", [0.0, 0.1, 0.15])
@pytest.mark.parametrize("fault", ["no_slammer", "slammer_dead"])
def test_after_a_lost_tap_on_the_banner_the_window_is_closed_beside_it(
    config, clock, logs, monkeypatch, fault, look_s
):
    sim = SiegeSim(clock, {fault})
    sim.swallow_banner = 1
    slow_change(monkeypatch, sim, look_s)
    result = attack(config, sim, clock)
    assert_whole(sim, result, BANNER)
    assert not sim.window and kinds_of(sim)[-2:] == ["banner", "outside"]
    (line,) = messages(logs, "attack_siege")
    assert float(line.rsplit("=", 1)[1]) <= 6.0


@pytest.mark.parametrize(("look_s", "tap_s"), [(0.0, 1.3), (0.15, 0.9), (0.15, 1.3), (0.3, 1.3)])
def test_a_slow_tap_on_the_slammer_is_waited_for(config, clock, logs, monkeypatch, look_s, tap_s):
    sim = SiegeSim(clock)
    sim.slammer_s = tap_s
    slow_change(monkeypatch, sim, look_s)
    result = attack(config, sim, clock)
    assert_whole(sim, result, SLAMMER)
    (line,) = messages(logs, "attack_siege")
    assert "changed=True" in line and "banner" not in kinds_of(sim)


def test_a_card_that_shows_the_slammer_only_after_the_change_goes_out(config, clock, logs):
    sim = SiegeSim(clock)
    sim.card_s = 6.0
    result = attack(config, sim, clock)
    assert_whole(sim, result, SLAMMER)
    assert "changed=False" in messages(logs, "attack_siege")[0]
    assert len(messages(logs, "attack_siege_late")) == 1


def test_a_window_that_does_not_close_deploys_nothing_and_taps_nothing_else(config, clock, logs):
    sim = SiegeSim(clock, {"stuck"})
    result = attack(config, sim, clock)
    assert sim.bad == [] and sim.map_taps == [] and sim.deployed == []
    assert not result.committed and "no lit enemy village" in result.reason
    assert kinds_of(sim) == ["swap", *["slammer"] * 2, "banner", *["outside"] * 2, "slammer"]
    (line,) = messages(logs, "attack_siege")
    assert float(line.rsplit("=", 1)[1]) <= 6.0


def test_the_battle_may_start_while_the_window_is_open(config, clock):
    sim = SiegeSim(clock)
    put = sim.tap

    def tap(point):
        put(point)
        if sim.window and sim.state == "scout":
            sim._enter("battle")

    sim.tap = tap
    result = attack(config, sim, clock)
    assert_whole(sim, result, SLAMMER)
    assert kinds_of(sim) == ["swap", "slammer"]


def test_a_popup_instead_of_the_window_gets_no_tap(config, clock):
    sim = SiegeSim(clock, {"popup"})
    result = attack(config, sim, clock)
    assert all(state != "popup" for state, _ in sim.taps)
    assert_whole(sim, result, BANNER)
    assert kinds_of(sim) == ["swap"]


def test_the_slammer_goes_out_when_its_card_is_still_the_selected_one(config, clock):
    # A plan of the slammer alone: no other card is selected between the change and its step.
    layout = shipped_attack_layout()
    step = next(s for s in layout.plan.others[0].steps if s.unit == SLAMMER)
    short = replace(layout.plan.others[0], steps=(replace(step, at_s=0.0),))
    layout = replace(layout, plan=replace(layout.plan, others=(short,)))
    sim = SiegeSim(clock)
    result = attack(config, sim, clock, layout)
    assert sim.bad == [] and result.report.deployed == {SLAMMER: 1}
    assert [tap.kind for tap in result.taps].count("card") == 0


def test_the_free_end_still_works_with_the_changed_card(config, clock):
    # Every deploy point is refused: the battle is ended for free, as before.
    sim = SiegeSim(clock)
    sim.red = {"sw", "se", "nw", "ne"}
    result = attack(config, sim, clock)
    assert sim.bad == [] and sim.siege.unit == SLAMMER
    assert sim.deployed == [] and sim.pressed[-1] == "end_battle" and result.home
