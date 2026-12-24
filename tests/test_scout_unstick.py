"""The short drag of the map after a "next" the game ignored (``ButtonTapper.unstick``)."""

import logging

import frames
import numpy as np
import pytest
from attack_rig import AttackSim, quick_classifier, shipped_attack_layout
from fakes import FakeDevice
from scout_rig import RECTS, GameSim, shipped_classifier

from cocbot.attack import Attack
from cocbot.geometry import Point, Region
from cocbot.handlers import TapLimiter
from cocbot.scout import Scout, ScoutStatus
from cocbot.scout_layout import contains
from cocbot.scout_tap import UNSTICK_DRAGS, UNSTICK_MS, ButtonTapper
from cocbot.troop_bar import CardState, Slot, SlotKind, TroopBar, read_troop_bar

START, END = UNSTICK_DRAGS[frames.SIZE]
DRAG = ("swipe", START, END, UNSTICK_MS)
ENEMY = frames.enemy_frame(1)
BATTLE = frames.enemy_frame(1, battle=True)


def bar(*states: CardState | None, clean: bool = True) -> TroopBar:
    slots = [
        Slot(n + 1, Region(200 + 84 * n, 641, 77, 103), SlotKind.TROOP, None, 5, state)
        for n, state in enumerate(states)
    ]
    return TroopBar(tuple(slots), clean)


READY = bar(CardState.READY, CardState.READY)
SELECTED = bar(CardState.READY, CardState.SELECTED)
_three = bar(CardState.READY, CardState.READY, CardState.READY)
HOLE = TroopBar((_three.slots[0], _three.slots[2]))


@pytest.fixture
def cfg(config):
    return config.scout


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot")
    return caplog


@pytest.fixture
def sim(clock) -> GameSim:
    sim = GameSim(clock)
    sim.next_stuck = True
    return sim


def make(cfg, sim, clock, read_bar) -> Scout:
    return Scout(
        cfg,
        frames.shipped_scout_layout(),
        shipped_classifier(),
        sim,
        sleep=clock.sleep,
        clock=clock,
        read_bar=read_bar,
    )


def test_an_ignored_next_is_tapped_again_after_one_drag(cfg, sim, clock, logs):
    sim.on_swipe = lambda: setattr(sim, "next_stuck", False)
    result = make(cfg, sim, clock, lambda _frame: READY).run(2)
    assert result.status is ScoutStatus.DONE and result.home
    assert len(result.enemies) == 2 and result.next_taps == 2
    assert sim.swipes == [("scout", START, END, UNSTICK_MS)]
    assert sim.map_taps == []
    log = logs.text
    assert log.index("scout_tap_ignored") < log.index("event=scout_unstick x=600 y=400")


def test_a_next_that_works_is_never_followed_by_a_drag(cfg, clock):
    sim = GameSim(clock)
    # ``on_swipe`` is None: a drag would fail the run.
    result = make(cfg, sim, clock, lambda _frame: READY).run(3)
    assert result.status is ScoutStatus.DONE and len(result.enemies) == 4


def test_a_village_is_dragged_once_and_the_next_one_may_be_again(cfg, sim, clock):
    # The first drag of a village does not help, the game takes the third tap by itself.
    sim.next_stuck = False
    sim.ignore = ["next", "next"]
    sim.on_swipe = lambda: None
    result = make(cfg, sim, clock, lambda _frame: READY).run(4)
    assert result.status is ScoutStatus.DONE
    assert sim.pressed.count("next") == 4 and len(sim.swipes) == 1
    sim.ignore = ["next"]
    make(cfg, sim, clock, lambda _frame: READY).run(2)
    assert len(sim.swipes) == 2


def test_a_next_that_worked_late_is_not_tapped_again(cfg, sim, clock):
    sim.on_swipe = lambda: sim._enter("searching")
    result = make(cfg, sim, clock, lambda _frame: READY).run(2)
    assert result.status is ScoutStatus.DONE and len(sim.swipes) == 1
    # One tap per village; the second was the last one of the run.
    assert len(result.enemies) == 2 and sim.pressed.count("next") == 2


def test_clouds_during_the_looks_before_the_drag_do_not_abort(cfg, sim, clock):
    # The ignored tap works late: the drag is withheld and the search goes on.
    def read(_frame):
        sim._enter("searching")
        return READY

    result = make(cfg, sim, clock, read).run(2)
    assert result.status is ScoutStatus.DONE and sim.swipes == []
    assert len(result.enemies) == 2 and sim.pressed.count("next") == 2


def test_a_new_village_during_the_looks_is_judged_and_not_skipped(cfg, sim, clock):
    # The ignored tap works late and the clouds are missed; the drag is withheld.
    def read(_frame):
        if sim.enemy_index == 0:
            sim.enemy_index = 1
            sim.next_stuck = False
        return SELECTED

    result = make(cfg, sim, clock, read).run(2)
    assert result.status is ScoutStatus.DONE and sim.swipes == []
    assert len(result.enemies) == 3 and sim.pressed.count("next") == 2


def test_clouds_right_before_the_repeated_tap_do_not_abort(cfg, sim, clock, monkeypatch):
    look, looks = sim.screenshot, []

    def screenshot():
        # The look after the drag still shows the village, the one before the tap clouds.
        if sim.swipes:
            looks.append(None)
            if len(looks) == 2:
                sim._enter("searching")
        return look()

    monkeypatch.setattr(sim, "screenshot", screenshot)
    sim.on_swipe = lambda: None
    result = make(cfg, sim, clock, lambda _frame: READY).run(2)
    assert result.status is ScoutStatus.DONE
    assert len(result.enemies) == 2 and sim.pressed.count("next") == 2


@pytest.mark.parametrize("read", [None, lambda _frame: None, lambda _frame: SELECTED])
def test_without_the_proof_the_walk_goes_on_without_a_drag(cfg, sim, clock, read):
    result = make(cfg, sim, clock, read).run(3)
    assert result.status is ScoutStatus.DONE and result.home
    assert sim.swipes == [] and len(result.enemies) == 1


def unstick(shown, bars, clock) -> tuple[bool, FakeDevice]:
    device = FakeDevice(shown, frames.SIZE)
    reads = iter(bars)
    tapper = ButtonTapper(
        device,
        frames.shipped_classifier(),
        frames.shipped_scout_layout(),
        TapLimiter(2.0),
        clock,
        10,
        lambda _frame: next(reads),
    )
    return tapper.unstick(), device


def test_the_drag_follows_three_looks_at_the_countdown(clock):
    sent, device = unstick([ENEMY], [READY, READY], clock)
    assert sent and device.actions == [("screenshot",)] * 3 + [DRAG]


@pytest.mark.parametrize(
    ("shown", "bars", "why"),
    [
        ([ENEMY], [SELECTED, SELECTED], "card_not_ready"),
        ([ENEMY], [READY, SELECTED], "card_not_ready"),
        ([ENEMY], [bar(CardState.READY, None)] * 2, "card_not_ready"),
        ([ENEMY], [bar(CardState.READY, clean=False)] * 2, "bar_unclear"),
        ([ENEMY], [bar(), bar()], "bar_unclear"),
        ([ENEMY], [READY, None], "bar_unclear"),
        # The second of three cards is missing from both reads.
        ([ENEMY], [HOLE, HOLE], "card_missing"),
        ([BATTLE], [READY, READY], "not_the_countdown"),
        ([BATTLE, ENEMY], [READY, READY], "not_the_countdown"),
        ([ENEMY, ENEMY, BATTLE], [READY, READY], "not_the_countdown"),
    ],
)
def test_no_drag_that_could_put_a_troop_down(clock, logs, shown, bars, why):
    sent, device = unstick(shown, bars, clock)
    assert not sent
    assert all(action == ("screenshot",) for action in device.actions)
    assert f"event=scout_unstick_withheld why={why}" in logs.text


def with_faint_selected_card(x: int) -> np.ndarray:
    """A row of cards with a selected spell whose white line is just below the limit of the
    reader, as in compressed pictures of the countdown."""
    faint = np.minimum(frames.state_card("earthquake_spell_selected"), 245)
    row = [("archer", 118), ("pekka", 203), ("rage_spell", 288)]
    return frames.put_state_card(frames.put_cards(ENEMY.copy(), row), faint, x)


@pytest.mark.parametrize("shown", [[0], [0, 1], [1, 0], [1, 1, 0]])
def test_a_selected_last_card_the_reader_misses_stops_the_drag(clock, logs, shown):
    layout = frames.shipped_troop_bar_layout()
    selected = with_faint_selected_card(373)
    plain = frames.put_cards(ENEMY.copy(), [("archer", 118), ("pekka", 203), ("rage_spell", 288)])
    # Without a trace: a clean bar of untouched cards, one card short.
    read = read_troop_bar(selected, layout)
    assert read == read_troop_bar(plain, layout) and read.clean and len(read.slots) == 3
    sent, device = unstick([(selected, plain)[n] for n in shown], [read, read], clock)
    assert not sent and all(action == ("screenshot",) for action in device.actions)
    assert "event=scout_unstick_withheld why=white_line" in logs.text
    assert unstick([plain], [read, read], clock)[0]


def test_the_drag_stays_in_the_middle_of_the_map():
    # The red zone of every village: the town hall area, far from buttons, HUD and cards.
    for point in (START, END):
        assert abs(point.x - 600) <= 50 and abs(point.y - 355) <= 50


class DeafAttackSim(AttackSim):
    """Swallows "next" until the map is dragged."""

    def tap(self, point: Point) -> None:
        if not (self.next_stuck and contains(RECTS["next"], point)):
            super().tap(point)


def test_the_attack_gives_its_troop_bar_reader_to_the_search(cfg, clock):
    sim = DeafAttackSim(clock)
    sim.next_stuck = True
    sim.on_swipe = lambda: setattr(sim, "next_stuck", False)
    attack = Attack(
        cfg,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=clock.sleep,
        clock=clock,
        read_bar=sim.read_bar,
    )
    result = attack.run(2)
    assert len(result.scout.enemies) == 2 and len(sim.swipes) == 1
    assert sim.deployed == [] and sim.bad == []
