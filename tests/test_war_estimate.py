import pytest

from cocbot.enemy_map import EnemyMap
from cocbot.enemy_strength import MANY_BLUE
from cocbot.war_base import WarBase, WarBuilding
from cocbot.war_estimate import estimate


def base(hall, defenses=4, level=12.0, blue=0, more=()):
    found = [WarBuilding("air_defense", 5.5 + 5 * n, 5.5, 0.9) for n in range(defenses)]
    found += [WarBuilding(kind, 30, 30, 0.9) for kind in more]
    return WarBase(EnemyMap(1, 600, 29), tuple(found), hall, level if defenses else None, blue)


@pytest.mark.parametrize(
    "seen, chance, said",
    [
        (base(11), "good", "Rathaus 11"),
        (base(12, level=10.5), "good", "schwacher Luftabwehr"),
        (base(12), "middle", "Mauern gemischt"),
        (base(12, blue=MANY_BLUE + 1), "poor", "Mauern Stufe 13"),
        (base(14, level=10.5), "middle", "nie erprobt"),
        (base(14, level=12.0), "poor", "1 bis 2 Sterne"),
        (base(13, level=14.0), "poor", "1 bis 2 Sterne"),
        (base(15, level=10.0), "poor", "nicht empfohlen"),
        (base(18, defenses=0), "poor", "nicht empfohlen"),
    ],
)
def test_the_table(seen, chance, said):
    result = estimate(seen)
    assert result.chance == chance and said in result.reason


@pytest.mark.parametrize(
    "seen, said",
    [
        (None, "keine Kriegsbasis erkannt"),
        (base(None, level=7.0), "Rathaus nicht erkannt"),
        (base(11, defenses=3), "nur 3 von 4"),
        (base(14, defenses=2, level=10.0), "nur 2 von 4"),
        (base(12, defenses=0), "Luftabwehr nicht erkannt"),
    ],
)
def test_what_was_not_read_is_unknown_and_never_a_chance(seen, said):
    result = estimate(seen)
    assert result.chance == "unknown" and said in result.reason
