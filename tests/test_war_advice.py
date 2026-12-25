import json

import pytest

from cocbot import war_advice as wa
from cocbot.errors import ConfigError
from cocbot.profile_units import Profile, Unit
from cocdata import DEFAULT_DATA_DIR, load_buildings, load_heroes

RULES = wa.shipped_rules()
HEROES = load_heroes()
ALL = {*RULES.space, *RULES.newest_level, *HEROES, "battle_blimp", "log_launcher"}


def profile(hall, share=1.0, locked=(), unread=()):
    """A player with levels that are ``share`` of what his hall has."""
    units = {}
    expected = 1 - (RULES.newest - hall) * RULES.level_step
    for name in ALL:
        if name in HEROES:
            most = max((x.level for x in HEROES[name].levels
                        if x.town_hall_required <= hall), default=1)  # fmt: skip
            level = max(1, int(most * share))
        else:
            level = max(1, round(RULES.newest_level.get(name, 10) * expected * share))
        units[name] = Unit(name, True, level)
    units |= {name: Unit(name, False) for name in locked}
    units |= {name: Unit(name, True) for name in unread}
    return Profile(units, hall, hall)


@pytest.mark.parametrize("hall", range(11, 20))
def test_every_army_fills_camps_and_spells_and_only_with_unlocked_units(hall):
    halls = load_buildings()["hero_hall"].levels
    raw = json.loads((DEFAULT_DATA_DIR / "buildings" / "hero_hall.json").read_text("utf-8"))
    assert len(raw["levels"]) == len(halls)
    places = max(x["hero_slots"] for x in raw["levels"] if x["town_hall_required"] <= hall)
    found = wa.offers(profile(hall), hall)
    assert found
    for offer in found:
        assert wa.housing(offer.units, RULES) == RULES.camp[hall]
        assert wa.housing(offer.army.spells, RULES) == RULES.spell_space
        assert len(offer.heroes) == places


@pytest.mark.parametrize("hall", range(11, 20))
def test_every_request_fills_the_castle_of_that_hall(hall):
    levels = load_buildings()["clan_castle"].levels
    space = max(x.housing_space for x in levels if x.town_hall_required <= hall)
    camp = load_buildings()["army_camp"].levels
    assert RULES.camp[hall] == 4 * max(
        x.housing_space for x in camp if x.town_hall_required <= hall
    )
    for army in RULES.armies:
        request = wa.request_for(army, hall)
        assert wa.housing(request.troops, RULES) == request.troop_space == space
        assert wa.housing(request.spells, RULES) == request.spell_space
        assert request.text.startswith("Request: ")


def test_locked_and_unread_units_are_never_advised():
    found = wa.offers(profile(19, locked=["thrower"], unread=["electro_dragon"]), 19)
    names = {name for offer in found for name in offer.units}
    assert found and not names & {"thrower", "electro_dragon"}
    # A locked filler is replaced by another one.
    no_balloons = wa.offers(profile(19, locked=["balloon"]), 19)
    assert all("balloon" not in offer.units for offer in no_balloons)


def test_nothing_unlocked_gives_no_army():
    assert wa.offers(Profile({}, 19, 19), 19) == []
    assert wa.offers(profile(19), 9) == []


def test_only_what_the_plan_of_the_bot_holds_is_for_the_bot():
    by_name = {o.army.name: o for o in wa.offers(profile(12), 12)}
    assert by_name["Dragons with Lightning"].bot
    assert by_name["Dragons with Lightning"].units == {"baby_dragon": 2, "dragon": 11, "balloon": 8}
    assert not {o.army.name: o for o in wa.offers(profile(13), 13)}["Dragons with Lightning"].bot
    assert not any(o.bot for o in wa.offers(profile(19), 19) if not o.army.bot)


def test_the_chance_follows_halls_and_levels_and_promises_nothing():
    def word(hall, enemy, share):
        player = profile(hall, share)
        return wa.chance(wa.offers(player, hall)[0], player, hall, enemy)

    assert word(15, 17, 1.0)[0] is wa.Chance.POOR
    assert word(15, 15, 0.6)[0] is wa.Chance.POOR
    assert word(15, 15, 0.87)[0] is wa.Chance.MIDDLE
    assert word(15, 15, 1.0)[0] is wa.Chance.GOOD
    assert word(16, 14, 0.9)[0] is wa.Chance.GOOD
    assert "not certain" in word(16, 14, 0.9)[1]
    assert word(15, None, 1.0)[0] is wa.Chance.UNKNOWN
    assert wa.chance(None, Profile(), None, 15)[0] is wa.Chance.UNKNOWN


def test_words():
    assert (
        wa.listed({"dragon": 2, "root_rider": 1, "pekka": 1})
        == "2 Dragons, 1 Root Rider, 1 P.E.K.K.A"
    )
    assert wa.amount("witch", 2) == "2 Witches"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("60 = { electro_dragon = 2 }", "60 = { electro_dragon = 3 }"),
        ("spells = { rage_spell = 5, freeze_spell = 1 }", "spells = { rage_spell = 5 }"),
        ('main = "yeti"', 'main = "nobody"'),
        ("reserve = 40", "reserv = 40"),
        ("12 = 3\n13 = 4", "13 = 4"),
        ("royal_champion: Send the Royal Champion last", "Send the Royal Champion last"),
        ('needs = ["grand_warden"]', 'needs = ["dragon_duke"]'),
    ],
)
def test_a_file_that_would_give_wrong_advice_is_refused(tmp_path, old, new):
    text = wa.CONFIG_FILE.read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "war_plan.toml"
    path.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(ConfigError):
        wa.load_rules(path)


@pytest.mark.parametrize("hall", [11, 12])
def test_three_heroes_below_town_hall_13(hall):
    found = wa.offers(profile(hall, locked=["royal_champion", "dragon_duke"]), hall)
    assert found
    assert all(len(offer.heroes) == 3 for offer in found)


def test_smaller_camps_are_filled_exactly():
    for hall, full in RULES.camp.items():
        for space in range(full - 60, full + 1, 5):
            found = wa.offers(profile(hall), hall, space=space)
            assert found, (hall, space)
            assert {o.space for o in found} == {space}
            assert all(wa.housing(o.units, RULES) == space for o in found)


def test_no_word_for_a_hall_that_is_only_a_lower_limit():
    player = profile(15)
    word, reason = wa.chance(wa.offers(player, 15)[0], player, 15, 13, exact=False)
    assert word is wa.Chance.UNKNOWN
    assert "at least Town Hall 15" in reason
