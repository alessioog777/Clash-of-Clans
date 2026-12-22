"""A selected hero card that a read of the troop bar loses (the live dragon battle of
2026-12-21: the Archer Queen was tapped, then her card was not found any more)."""

import logging
from dataclasses import replace

import frames
import pytest
from attack_rig import AttackSim, quick_classifier, shipped_attack_layout

from cocbot.attack import Attack
from cocbot.attack_battle import BAR_ROWS
from cocbot.troop_bar import CardState, TroopBar
from cocbot.zoom_dump import BAR_SUBDIR, bar_dump_for


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def losing(sim: AttackSim, clock, unit: str, hide_s: float):
    """``sim.read_bar``, but ``unit`` is not named on its selected card for ``hide_s``
    seconds after the first read that showed it selected."""
    since: list[float] = []

    def read(frame):
        bar = sim.read_bar(frame)
        if bar is None:
            return None
        slots = []
        for slot in bar.slots:
            if slot.unit == unit and slot.state is CardState.SELECTED:
                if not since:
                    since.append(clock.now)
                elif clock.now - since[0] < hide_s:
                    slot = replace(slot, unit=None)
            slots.append(slot)
        return TroopBar(tuple(slots), bar.clean)

    return read


def run(config, sim, clock, read, dumped):
    attack = Attack(
        config.scout,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=read,
        bar_dump=lambda unit, bar: dumped.append((unit, bar)),
    )
    return attack.run(0, lambda _loot: True)


def ended(logs, unit: str) -> list[str]:
    return [
        r.getMessage()
        for r in logs.records
        if "event=attack_step_ended" in r.getMessage() and f"unit={unit} " in r.getMessage()
    ]


def test_a_hero_card_lost_for_a_moment_after_the_tap_is_read_once_more(config, clock, logs):
    sim = AttackSim(clock)
    dumped: list = []
    # Longer than the two reads of a step (2 x effect_timeout_s), shorter than the reread.
    result = run(config, sim, clock, losing(sim, clock, "archer_queen", 4.5), dumped)
    assert result.report.deployed.get("archer_queen") == 1
    assert "archer_queen" in result.report.abilities
    assert ended(logs, "archer_queen") == []
    assert dumped == []


def test_a_hero_card_that_stays_lost_ends_the_step_and_its_bar_is_kept(config, clock, logs):
    sim = AttackSim(clock)
    dumped: list = []
    result = run(config, sim, clock, losing(sim, clock, "archer_queen", 1e9), dumped)
    assert "archer_queen" not in result.report.deployed
    assert any("why=not_readable" in line for line in ended(logs, "archer_queen"))
    # The other units of the plan still go out.
    assert result.report.deployed.get("grand_warden") == 1
    assert [unit for unit, _ in dumped] == ["archer_queen"]
    (_, bar) = dumped[0]
    assert bar.shape == (BAR_ROWS[1] - BAR_ROWS[0], frames.SIZE.width, 3)


def test_the_bar_dump_saves_into_captures_battle_a_bounded_number_of_times(tmp_path, logs):
    dump = bar_dump_for(tmp_path, max_per_run=2)
    bar = frames.texture(1)[BAR_ROWS[0] : BAR_ROWS[1]]
    for _ in range(3):
        dump("archer_queen", bar)
    files = sorted((tmp_path / BAR_SUBDIR).glob("*.png"))
    assert len(files) == 2
    assert all("bar_archer_queen" in path.name for path in files)
    # A folder that cannot be made costs a warning, not the battle.
    blocker = tmp_path / "file"
    blocker.write_text("x")
    bar_dump_for(blocker)("archer_queen", bar)
    assert any("attack_bar_frame_failed" in r.getMessage() for r in logs.records)
