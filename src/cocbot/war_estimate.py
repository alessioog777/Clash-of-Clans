"""How an attack with the dragons of a town hall 12 may go on an enemy base of a clan war.

The rules are judgement, not measured: not one war attack was made by the bot. They follow
the army and spells it has, and the bot never picks a target by them.

=====================================================  =======
base                                                   chance
=====================================================  =======
town hall 11 or lower, or 12 with weak air defenses    good
town hall 12, its walls mostly level 13                poor
town hall 12, any other                                middle
town hall 13 or 14 with visibly old air defenses       middle
town hall 13 or 14, any other                          poor
town hall 15 or higher                                 poor, not recommended
=====================================================  =======

Without a town hall, or with fewer air defenses found than it has, nothing is said. The eagle
artillery is no signal here: that an unloaded one meant three stars was measured on farm
villages, and from town hall 17 on it is part of the town hall. The reasons are German, for
the user.
"""

from dataclasses import dataclass
from enum import StrEnum

from cocbot.enemy_strength import MANY_BLUE, WEAK_LEVEL
from cocbot.war_base import AIR_DEFENSE, WarBase

# Air defenses up to this look are old for a town hall 13 or 14. Not 12: unknown newer ones
# were read as 12 when the looks of town hall 14 were left out.
OLD_LEVEL = 11.5
NOT_RECOMMENDED = 15


class Chance(StrEnum):
    GOOD = "good"
    MIDDLE = "middle"
    POOR = "poor"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Estimate:
    chance: Chance
    reason: str


def estimate(base: WarBase | None) -> Estimate:
    if base is None:
        return Estimate(
            Chance.UNKNOWN,
            "keine Kriegsbasis erkannt (andere Landschaft, nicht herausgezoomt oder verdeckt)",
        )
    hall = base.town_hall
    if hall is None:
        return Estimate(Chance.UNKNOWN, "Rathaus nicht erkannt")
    if hall >= NOT_RECOMMENDED:
        return Estimate(Chance.POOR, f"Rathaus {hall}: Angriff nicht empfohlen")
    found, expected = base.found(AIR_DEFENSE), base.expected(AIR_DEFENSE)
    if found is None or expected is None or base.defense_level is None:
        return Estimate(Chance.UNKNOWN, f"Rathaus {hall}, aber Luftabwehr nicht erkannt")
    if found < expected:
        return Estimate(
            Chance.UNKNOWN,
            f"Rathaus {hall}, aber nur {found} von {expected} Luftabwehren erkannt",
        )
    if hall <= 11:
        return Estimate(Chance.GOOD, f"Rathaus {hall}")
    if hall == 12:
        return _of_twelve(base.defense_level, base.blue)
    if base.defense_level <= OLD_LEVEL:
        return Estimate(
            Chance.MIDDLE, f"Rathaus {hall} mit sichtbar alter Luftabwehr (nie erprobt)"
        )
    return Estimate(Chance.POOR, f"Rathaus {hall} mit ausgebauter Luftabwehr, eher 1 bis 2 Sterne")


def _of_twelve(defense_level: float, blue: int) -> Estimate:
    if defense_level <= WEAK_LEVEL:
        return Estimate(Chance.GOOD, "Rathaus 12 mit schwacher Luftabwehr")
    if blue > MANY_BLUE:
        return Estimate(Chance.POOR, "Rathaus 12 mit starker Luftabwehr und vielen Mauern Stufe 13")
    return Estimate(Chance.MIDDLE, "Rathaus 12 mit starker Luftabwehr, Mauern gemischt")
