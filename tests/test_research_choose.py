"""The choice of one research on the lab page of the real capture (``research_game``)."""

from dataclasses import replace

import pytest
import research_game as rg

from cocbot.research_choose import (
    choose_research,
    full_storages,
    research_listing,
)
from cocbot.research_config import ResearchConfig
from cocbot.research_vision import read_research_page
from cocbot.upgrade_menu_layout import Resource

CFG = ResearchConfig(
    enabled=True,
    dry_run=True,
    priority=("dragon", "lightning_spell", "earthquake_spell", "witch"),
    suggested=True,
    min_fill=0.8,
    interval_s=1800,
    retry_s=3600,
    max_per_run=3,
    reserve_elixir=0,
    reserve_dark=0,
)
FULL = {"gold": 1, "elixir": 13_500_000, "dark_elixir": 240_000}


@pytest.fixture(scope="module")
def listing():
    page = read_research_page(rg.panel("lab"))
    assert page is not None
    return research_listing([page, page])


def choose(listing, cfg=CFG, **resources):
    return choose_research(listing, cfg, {**FULL, **resources}, rg.CAPS)


def test_the_first_unit_of_the_priority_on_offer_wins(listing):
    decision = choose(listing)
    assert (decision.item, decision.pay, decision.reason) == (
        "lightning_spell",
        "elixir",
        "priority",
    )


def test_a_storage_below_the_threshold_passes_to_the_next_unit(listing):
    # 11.1 M of 14 M elixir is 79 %: the quake, paid with dark elixir, comes next.
    decision = choose(listing, elixir=11_100_000)
    assert (decision.item, decision.pay) == ("earthquake_spell", "dark_elixir")
    assert any("elixir below 80% full" in why for _, why in decision.rejected)


def test_nothing_when_no_storage_is_full_enough(listing):
    decision = choose(listing, elixir=11_100_000, dark_elixir=239_000)
    assert decision.index is None and decision.reason == "every candidate was rejected"


def test_the_reserve_and_an_unread_storage_count(listing):
    cfg = replace(CFG, priority=("earthquake_spell",), suggested=False, reserve_dark=220_000)
    assert choose(listing, cfg).index is None
    cfg = replace(cfg, reserve_dark=0)
    assert choose(listing, cfg, dark_elixir=None).rejected[0][1] == "dark_elixir not read"
    no_cap = choose_research(listing, cfg, FULL, {**rg.CAPS, "dark_elixir": None})
    assert no_cap.rejected[0][1] == "dark_elixir capacity unknown"


def test_suggested_rows_follow_the_priority(listing):
    cfg = replace(CFG, priority=("dragon",))
    decision = choose(listing, cfg)
    assert (decision.item, decision.reason) == ("bowler", "suggested")
    assert choose(listing, replace(cfg, suggested=False)).index is None


def test_unknown_gem_and_incomplete_rows_are_never_chosen(listing):
    rows = list(listing.rows)
    lightning = next(i for i, row in enumerate(rows) if row.name_id == "lightning_spell")
    gem = replace(listing, rows=tuple(replace(r, has_gem=True) for r in rows))
    assert choose(gem).index is None
    paid_in_gems = tuple(replace(r, resource=Resource.GEM) for r in rows)
    assert choose(replace(listing, rows=paid_in_gems)).index is None
    unknown = rows[:lightning] + [replace(rows[lightning], name_id=None)] + rows[lightning + 1 :]
    assert choose(replace(listing, rows=tuple(unknown))).item == "earthquake_spell"
    assert choose(replace(listing, complete=False, reason="gap")).reason == "list gap"


def test_full_storages():
    assert full_storages(FULL, rg.CAPS, 0.8) == ("elixir", "dark_elixir")
    assert full_storages({"elixir": 11_100_000}, rg.CAPS, 0.8) == ()
    assert full_storages({"elixir": 13_000_000}, {"elixir": None}, 0.8) == ()
