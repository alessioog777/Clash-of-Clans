"""The farm of ``cocbot run --attack`` with the real attack routine against the model of
the game (tests/attack_rig.py), and the troop check of the routine itself."""

import frames
import pytest
from attack_rig import AttackSim, quick_classifier, shipped_attack_layout

from cocbot.attack import Attack, AttackStatus
from cocbot.farm import Farm
from cocbot.farm_config import FarmConfig
from cocbot.handlers import DryRunDevice
from cocbot.state import GameState, Screen
from cocbot.supervisor import TickContext

# The army of the model: 5 archers and 11 P.E.K.K.A (heroes, siege and spells not counted).
TROOPS = 16


@pytest.fixture
def sim(clock) -> AttackSim:
    return AttackSim(clock)


def make(config, sim, clock, min_troops: int) -> Attack:
    return Attack(
        config.scout,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
        min_troops=min_troops,
    )


def accept(_loot) -> bool:
    return True


def test_enough_troops_attack(config, sim, clock):
    result = make(config, sim, clock, TROOPS).run(0, accept)
    assert result.status is AttackStatus.DONE
    assert result.home and sim.deployed


def test_too_few_troops_end_the_battle_for_free(config, sim, clock):
    result = make(config, sim, clock, TROOPS + 1).run(0, accept)
    assert result.status is AttackStatus.SKIPPED
    assert result.reason == "too few troops: the troop bar shows 16, at least 17 are wanted"
    assert result.home and sim.state == "village" and not result.committed
    assert sim.deployed == [] and sim.wheels == [] and sim.map_taps == []
    assert sim.pressed[-1] == "end_battle" and sim.bad == []


def test_min_troops_is_validated(config, sim, clock):
    with pytest.raises(ValueError, match="min_troops"):
        make(config, sim, clock, -1)


class Run:
    """One farm on the model, ticked like the supervisor would."""

    def __init__(
        self, config, sim, clock, *, min_troops=TROOPS, zoom_needed=3, device=None
    ) -> None:
        self.sim, self.clock = sim, clock
        # What the farm taps through: the model itself, or a dry-run wrapper of it.
        self.device = sim if device is None else device
        sim.zoom_needed = zoom_needed
        self.state = GameState()
        self.chores: list[float] = []
        cfg = FarmConfig(
            min_interval_s=900.0,
            max_attacks=5,
            max_attacks_per_hour=4,
            min_troops=min_troops,
            full_fraction=0.95,
            gold_capacity=0,
            elixir_capacity=0,
            dark_elixir_capacity=0,
        )
        self.farm = Farm(
            cfg,
            3.0,
            self._chore,
            lambda device: make(config, device, clock, min_troops).run(0, accept),
            quick_classifier(),
        )

    def _chore(self, ctx: TickContext) -> None:
        self.chores.append(ctx.now)

    def tick(self) -> None:
        frame = self.sim.screenshot()
        seen = quick_classifier().classify(frame)
        now = self.clock()
        self.state.update_screen(seen.screen, seen.score, now)
        self.farm.handle(TickContext(self.device, None, self.state, frame, seen, now))
        self.clock.sleep(2.0)


def test_the_farm_attacks_and_finds_the_village_again(config, sim, clock):
    run = Run(config, sim, clock)
    for _ in range(3):
        run.tick()
    assert len(run.farm.results) == 1
    assert run.farm.results[0].status is AttackStatus.DONE
    assert run.farm.stopped is None and sim.state == "village" and sim.bad == []
    # No second attack before the interval.
    for _ in range(5):
        run.tick()
    assert len(run.farm.results) == 1
    assert len(run.chores) == 8


def test_a_skipped_battle_keeps_the_farm_going(config, sim, clock):
    run = Run(config, sim, clock, min_troops=TROOPS + 1)
    for _ in range(3):
        run.tick()
    assert [r.status for r in run.farm.results] == [AttackStatus.SKIPPED]
    assert run.farm.stopped is None and sim.deployed == []
    assert quick_classifier().classify(sim.screenshot()).screen is Screen.VILLAGE


def test_attacks_given_up_before_any_deployment_back_off_and_three_stop_the_farm(
    config, sim, clock
):
    # The view never proves to be zoomed out: the battle is ended for free, status aborted.
    run = Run(config, sim, clock, zoom_needed=100)
    for _ in range(3):
        run.tick()
    assert [r.status for r in run.farm.results] == [AttackStatus.ABORTED]
    assert run.farm.stopped is None and run.farm.free_aborts == 1
    # The first wait (10 min) ends within the interval of the farm (15 min).
    clock.sleep(900.0)
    for _ in range(3):
        run.tick()
    assert len(run.farm.results) == 2 and run.farm.stopped is None
    clock.sleep(900.0)
    run.tick()
    assert len(run.farm.results) == 2  # the second wait is 30 minutes
    clock.sleep(1000.0)
    for _ in range(3):
        run.tick()
    assert len(run.farm.results) == 3
    assert run.farm.stopped.startswith("3 attacks in a row were given up before anything")
    clock.sleep(5000.0)
    for _ in range(3):
        run.tick()
    assert len(run.farm.results) == 3 and sim.deployed == [] and sim.state == "village"


def test_a_dry_run_stops_the_farm_before_any_input(config, sim, clock, monkeypatch):
    """``cocbot run --attack --dry-run``: the real attack on a dry-run device logs its first
    tap instead of sending it, and the farm stops for the rest of the run."""

    def refuse(*args):
        raise AssertionError(f"input reached the game: {args}")

    for name in ("tap", "swipe", "wheel"):
        monkeypatch.setattr(sim, name, refuse)
    run = Run(config, sim, clock, device=DryRunDevice(sim))
    for _ in range(3):
        run.tick()
    assert [r.status for r in run.farm.results] == [AttackStatus.DRY_RUN]
    assert run.farm.stopped.startswith("attack status dry_run: dry run: ")
    clock.sleep(5000.0)
    for _ in range(3):
        run.tick()
    assert len(run.farm.results) == 1 and len(run.chores) == 6
    assert sim.state == "village" and sim.taps == [] and sim.bad == []
