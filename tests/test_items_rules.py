from dataclasses import replace
from pathlib import Path

import pytest

from cocbot.errors import ConfigError
from cocbot.geometry import Point
from cocbot.items_config import load_items_config
from cocbot.items_rules import Facts, choose_treat, potion_decision, treat_decision
from cocbot.items_vision import TreatCard

ROOT = Path(__file__).resolve().parents[1]
CFG = replace(load_items_config(ROOT, ROOT / "config" / "items.toml"))
ON = replace(CFG, enabled=True, research_potion=True, resource_potion=True, hero_potion=True)


def cake(left=682, expires=1312, usable=True):
    return TreatCard(left, usable, "cake", expires if usable else None,
                     Point(left + 31, 533) if usable else None)  # fmt: skip


def test_the_shipped_config_is_off_and_dry():
    assert CFG.enabled is False
    assert CFG.dry_run is True
    assert CFG.loot_treats == ("cake",)
    assert CFG.builder_use_without_times is False
    assert CFG.research_potion is False


def test_an_unknown_key_or_treat_is_refused(tmp_path):
    bad = tmp_path / "local.toml"
    bad.write_text("[items]\nsell = true\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="items.sell: unknown key"):
        load_items_config(ROOT, bad)
    bad.write_text('[items]\nloot_treats = ["gem"]\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="items.loot_treats"):
        load_items_config(ROOT, bad)


def test_the_power_potion_only_right_before_an_attack_session():
    facts = Facts(now=0.0, about_to_attack=True, attacks_left=5, last_attack_done=True)
    assert potion_decision(ON, "power_potion", facts, {}).use is True
    village = replace(facts, about_to_attack=False)
    assert potion_decision(ON, "power_potion", village, {}).use is False
    few = potion_decision(ON, "power_potion", replace(facts, attacks_left=2), {})
    assert few.use is False and "2 attack(s) left" in few.why
    running = potion_decision(ON, "power_potion", replace(facts, now=3599.0), {"power_potion": 0})
    assert running.use is False
    assert potion_decision(ON, "power_potion", replace(facts, now=3600.0), {"power_potion": 0}).use
    assert potion_decision(replace(ON, power_potion=False), "power_potion", facts, {}).use is False


def test_the_builder_potion_never_with_a_free_builder():
    facts = Facts(now=0.0, builders=(1, 5), builder_hours_left=(20.0, 20.0, 20.0, 20.0))
    decision = potion_decision(ON, "builder_potion", facts, {})
    assert decision.use is False and "wasted" in decision.why
    busy = replace(facts, builders=(0, 5), builder_hours_left=(20.0, 9.0, 8.5, 2.0, 1.0))
    assert potion_decision(ON, "builder_potion", busy, {}).use is True
    short = replace(busy, builder_hours_left=(20.0, 9.0, 8.0, 2.0, 1.0))
    assert potion_decision(ON, "builder_potion", short, {}).use is False


def test_the_builder_potion_without_times_trusts_the_counter_only_when_told():
    facts = Facts(now=0.0, builders=(0, 5))
    assert potion_decision(ON, "builder_potion", facts, {}).why == (
        "the builders' times are not readable"
    )
    trust = replace(ON, builder_use_without_times=True)
    assert potion_decision(trust, "builder_potion", facts, {}).use is True
    two = replace(facts, builders=(0, 2))
    assert potion_decision(trust, "builder_potion", two, {}).use is False
    assert potion_decision(trust, "builder_potion", replace(facts, builders=None), {}).use is False


def test_the_research_potion_needs_the_lab_time():
    facts = Facts(now=0.0)
    assert potion_decision(ON, "research_potion", facts, {}).use is False
    assert potion_decision(ON, "research_potion", replace(facts, lab_hours_left=30.0), {}).use
    assert not potion_decision(ON, "research_potion", replace(facts, lab_hours_left=8.0), {}).use


def test_items_without_a_rule_are_never_used():
    assert potion_decision(ON, "wall_ring", Facts(now=0.0), {}).use is False


def test_a_loot_treat_before_an_attack_unless_one_is_active():
    facts = Facts(now=0.0, about_to_attack=True, last_attack_done=True)
    assert treat_decision(ON, cake(), [cake()], facts).use is True
    active = [cake(562, usable=False), cake()]
    assert treat_decision(ON, cake(), active, facts).why == "a cake is still active"
    assert treat_decision(ON, cake(), [cake()], replace(facts, about_to_attack=False)).use is False
    first = treat_decision(ON, cake(), [cake()], replace(facts, last_attack_done=False))
    assert first.use is False and "not done" in first.why


def test_no_attack_potion_before_an_attack_that_may_not_happen():
    facts = Facts(now=0.0, about_to_attack=True, attacks_left=10, within_hour=4)
    for item in ("power_potion", "hero_potion"):
        refused = potion_decision(ON, item, facts, {})
        assert refused.use is False and "not done" in refused.why
        assert potion_decision(ON, item, replace(facts, last_attack_done=True), {}).use is True


def test_no_power_potion_when_too_few_attacks_fit_into_its_hour():
    facts = Facts(now=0.0, about_to_attack=True, attacks_left=10, last_attack_done=True)
    few = potion_decision(ON, "power_potion", replace(facts, within_hour=2), {})
    assert few.use is False and "within the hour" in few.why
    assert potion_decision(ON, "power_potion", replace(facts, within_hour=3), {}).use is True


def test_a_loot_treat_that_expires_soon_is_used_anyway():
    soon = cake(expires=119)
    village = Facts(now=0.0)
    assert treat_decision(ON, soon, [cake(562, usable=False), soon], village).use is True
    assert treat_decision(ON, cake(expires=120), [cake(expires=120)], village).use is False


def test_other_treats_are_never_used():
    cupcake = TreatCard(805, True, "cupcake", 10, Point(836, 533))
    unknown = TreatCard(805, True, None, 10, Point(836, 533))
    facts = Facts(now=0.0, about_to_attack=True, last_attack_done=True)
    assert treat_decision(ON, cupcake, [cupcake], facts).use is False
    assert treat_decision(ON, unknown, [unknown], facts).use is False
    assert treat_decision(replace(ON, treats=False), cake(), [cake()], facts).use is False


def test_the_soonest_expiring_loot_treat_is_chosen():
    late, early = cake(682, 1312), cake(805, 300)
    facts = Facts(now=0.0, about_to_attack=True, last_attack_done=True)
    chosen, lines = choose_treat(ON, [late, early], facts)
    assert chosen == early
    assert lines[0].startswith("cake at x=805 expires=300: use")


def test_a_loot_treat_waits_while_every_storage_is_full():
    facts = Facts(now=0.0, about_to_attack=True, last_attack_done=True)
    keeps, soon = cake(805, 1000), cake(805, 30)
    assert treat_decision(ON, keeps, [keeps], facts).use is True
    full = replace(facts, storages_full=True)
    assert treat_decision(ON, keeps, [keeps], full).use is False
    # One that expires soon would be lost anyway.
    assert treat_decision(ON, soon, [soon], full).use is True
