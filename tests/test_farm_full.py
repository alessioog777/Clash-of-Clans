"""Farming while every storage is full: off by default, slow with ``full_interval_s``."""

import logging

import pytest
from test_farm import SETTLE_S, Harness, farm_cfg, messages

from cocbot.farm import Farm
from cocbot.state import Resources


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
