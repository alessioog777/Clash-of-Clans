from itertools import combinations

import pytest
from test_war_advice import RULES, profile

from cocbot import war_advice as wa
from cocbot import war_steps as ws
from cocbot.profile_layout import HEROES

ARMIES = {army.name: army for army in RULES.armies}


def subsets(names):
    return [set(part) for size in range(len(names) + 1) for part in combinations(names, size)]


def test_a_condition_decides_and_an_empty_step_is_dropped():
    steps = ws.parse_steps(
        [
            "Always.",
            ["siege: With.", "!siege: Without."],
            "archer_queen+!barbarian_king: The Archer Queen alone.",
            ["others: Send {others}.", "!others: Nobody else."],
        ]
    )
    assert ws.tell(steps, ["archer"], [], False) == ("Always.", "Without.", "Nobody else.")
    assert ws.tell(steps, [], ["archer_queen", "minion_prince"], True) == (
        "Always.", "With.", "The Archer Queen alone.", "Send the Minion Prince.")  # fmt: skip
    assert ws.tell(steps, [], ["archer_queen", "barbarian_king", "dragon_duke"], True)[-1] == (
        "Send the Archer Queen, the Barbarian King and the Dragon Duke.")  # fmt: skip


def test_a_longer_name_does_not_name_the_shorter_one():
    text = "The Archer Queen, two Baby Dragons and the siege machine."
    names = ["archer", "archer_queen", "dragon", "baby_dragon", "siege", "minion"]
    assert ws.named(text, names) == {"archer_queen", "baby_dragon", "siege"}


@pytest.mark.parametrize(
    "step",
    [
        "Send the Royal Champion last.",
        "Then the siege machine.",
        "Balloons follow.",
        "!balloon: Balloons follow.",
        "balloon: The Bowlers follow.",
        "bowler: Nobody has these.",
        "Send {others}.",
    ],
)
def test_a_unit_that_may_be_missing_needs_its_condition(step):
    maybe = {"royal_champion", "balloon"}
    units = {"dragon", "balloon", "bowler", *HEROES}
    with pytest.raises(ValueError):
        ws.check_steps(ws.parse_steps([step]), {"dragon"}, maybe, units)
    ws.check_steps(ws.parse_steps(["Dragons.", "balloon: Balloons."]), {"dragon"}, maybe, units)


@pytest.mark.parametrize("name", ARMIES)
def test_the_steps_name_what_comes_along_and_nothing_else(name):
    army = ARMIES[name]
    names = {*RULES.space, *HEROES, ws.SIEGE}
    checked = 0
    for hall in {max(army.halls[0], 11), army.halls[1]}:
        full = profile(hall)
        for locked in subsets(army.heroes):
            for siege in (True, False):
                gone = locked if siege else {*locked, *army.siege}
                units = dict(full.units) | {n: wa.Profile().unit(n) for n in gone}
                offer = wa.offer(army, wa.Profile(units, hall, hall), hall, RULES)
                if offer is None:
                    assert locked & set(army.needs)
                    continue
                text = " ".join(offer.steps)
                spoken = ws.named(text, names)
                come = {*offer.units, *offer.army.spells, *offer.heroes}
                assert spoken - {ws.SIEGE} <= come
                assert set(offer.heroes) <= spoken
                assert (ws.SIEGE in spoken) == (offer.siege is not None) == siege
                assert "{side} edge" in text
                assert "others" not in text.replace("others do not", "").replace("the others", "")
                checked += 1
    assert checked


def test_a_locked_filler_is_not_spoken_of():
    for offer in wa.offers(profile(19, locked=["balloon", "valkyrie", "bowler"]), 19):
        text = " ".join(offer.steps)
        assert not ws.named(text, RULES.space) & {"balloon", "valkyrie", "bowler"}
