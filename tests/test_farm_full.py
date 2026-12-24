"""Farming while every storage is full: off by default, slow with ``full_interval_s``."""

import logging
from itertools import pairwise

import pytest
from test_farm import SETTLE_S, Attacks, Harness, farm_cfg, messages

from cocbot.attack import AttackResult, AttackStatus
from cocbot.errors import SessionLocked
from cocbot.farm import Farm
from cocbot.state import Resources, Screen


@pytest.fixture
def farm_logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def test_full_storages_only_slow_the_attacks_down_with_an_interval(farm_logs):
    full = Resources(gold=10_000_000, elixir=10_000_000, dark_elixir=200_000)
    cfg = farm_cfg(
        gold_capacity=10_000_000,
        elixir_capacity=10_000_000,
        dark_elixir_capacity=200_000,
        full_interval_s=3600.0,
    )
    h = Harness(cfg)
    h.state.resources = full
    h.tick(100.0)
    h.tick(104.0)
    assert h.attacked == 1
    # The interval of a village with room (900 s) is over, that of a full one is not.
    h.state.resources = full
    h.tick(100.0 + 3500)
    assert h.attacked == 1
    assert messages(farm_logs, "farm_wait")[-1] == "event=farm_wait why=storages_full"
    h.state.resources = full
    h.tick(104.0 + 3600)
    assert h.attacked == 2


def test_an_attack_with_full_storages_tells_the_items_so():
    """One attack an hour that brings nothing: no power potion and no loot treat for it."""
    seen = []
    cfg = farm_cfg(gold_capacity=10_000_000, full_interval_s=3600.0)
    h = Harness(cfg)
    h.farm = Farm(
        cfg, SETTLE_S, h.village, h.attacks, h.classifier, lambda _c, out: seen.append(out) or True
    )
    for now, gold in ((100.0, 10_000_000), (4000.0, 10_000_000), (8000.0, 5_000_000)):
        h.state.resources = Resources(gold=gold, elixir=1, dark_elixir=1)
        h.tick(now)
    assert h.attacked == 3
    assert [(out.full, out.within_hour) for out in seen] == [(True, 1), (True, 1), (False, 4)]


@pytest.mark.parametrize(("status", "wait"), [("no_target", 900.0), ("aborted", 900.0)])
def test_a_search_without_a_battle_is_not_the_attack_of_the_hour(status, wait):
    """Live 2026-12-24: the game took no "next", and the bot then waited a whole hour."""
    full = Resources(gold=10_000_000, elixir=1, dark_elixir=1)
    cfg = farm_cfg(gold_capacity=10_000_000, full_interval_s=3600.0)
    first = AttackResult(AttackStatus(status), "no battle", home=True)
    h = Harness(cfg, Attacks(first, AttackResult(AttackStatus.DONE, home=True)))
    for now, attacks in (
        (100.0, 1),
        (100.0 + wait - 10, 1),
        (100.0 + wait + 10, 2),
        # That one was a battle: the next one has to wait the whole hour again.
        (100.0 + 2 * wait + 100, 2),
        (100.0 + wait + 3700, 3),
    ):
        h.state.resources = full
        h.tick(now)
        assert h.attacked == attacks, now


@pytest.mark.parametrize("first", ["no_target", "aborted"])
@pytest.mark.parametrize("how", ["lost", "locked"])
def test_a_battle_that_was_cut_off_is_the_attack_of_the_hour(first, how):
    """A search without a battle before it must not make the later battles free."""
    full = Resources(gold=10_000_000, elixir=1, dark_elixir=1)
    cfg = farm_cfg(gold_capacity=10_000_000, full_interval_s=3600.0)
    lost = AttackResult(
        AttackStatus.ABORTED, "lost", committed=True, left_on=Screen.CONNECTION_LOST
    )
    cut = lost if how == "lost" else SessionLocked("locked")
    h = Harness(cfg, Attacks(AttackResult(AttackStatus(first), "no battle", home=True), cut))
    starts = []
    for now in range(100, 100 + 3 * 3600, 60):
        h.state.resources = full
        before = h.attacked
        try:
            h.tick(float(now))
        except SessionLocked:
            pass
        if h.attacked > before:
            starts.append(now)
    assert starts[1] - starts[0] == 900
    assert all(b - a == 3600 for a, b in pairwise(starts[1:])) and len(starts) >= 3


def test_a_connection_lost_while_searching_is_not_the_attack_of_the_hour():
    full = Resources(gold=10_000_000, elixir=1, dark_elixir=1)
    cfg = farm_cfg(gold_capacity=10_000_000, full_interval_s=3600.0)
    lost = AttackResult(AttackStatus.ABORTED, "lost", left_on=Screen.CONNECTION_LOST)
    h = Harness(cfg, Attacks(lost, AttackResult(AttackStatus.DONE, home=True)))
    for now, attacks in ((100.0, 1), (990.0, 1), (1010.0, 2), (4000.0, 2), (4620.0, 3)):
        h.state.resources = full
        h.tick(now)
        assert h.attacked == attacks, now
