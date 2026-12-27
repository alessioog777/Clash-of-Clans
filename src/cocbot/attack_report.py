"""What a battle did, and the one log line that sums it up (``battle_report``).

``scripts/compare_plans.py`` compares the plans by these lines: plan, whether the base takes
part in a trial (``plan_trial``), side, town hall, cards left over, stars and percent, and when
the Warden's ability was used, or would have been, because a hero was in distress.
"""

from dataclasses import dataclass, field

from cocbot.battle_result import BattleResult
from cocbot.enemy_hall import Hall
from cocbot.supervisor import format_event
from cocbot.troop_bar import TroopBar


@dataclass
class Report:
    """What a battle did, as far as it was seen to take effect."""

    # Units whose deployment was seen to take effect, and how many.
    deployed: dict[str, int] = field(default_factory=dict)
    abilities: list[str] = field(default_factory=list)
    # Taps that showed no effect: "deploy pekka sw1".
    wasted: list[str] = field(default_factory=list)
    # The plan played, and whether the base takes part in its trial (None: there is none).
    plan: str = ""
    eligible: bool | None = None
    # The side the first troop went out on, and the town hall if it was looked for and found.
    side: str = ""
    hall: Hall | None = None
    # The troop bar before the first troop: how many of each unit ("unknown": no name read).
    cards: dict[str, int] = field(default_factory=dict)
    # Seconds and cause of an ability tapped before its time, and of one that only would have
    # been (``attack_early``): "24.3:dragon_duke:42".
    early: str = ""
    would_fire: str = ""

    def left(self) -> dict[str, int]:
        """What was in the troop bar and not seen to go out."""
        rest = {unit: n - self.deployed.get(unit, 0) for unit, n in self.cards.items()}
        return {unit: n for unit, n in rest.items() if n > 0}


def cards_of(bar: TroopBar | None) -> dict[str, int]:
    """How many of each unit ``bar`` holds; a card without a count is one."""
    cards: dict[str, int] = {}
    for slot in bar.slots if bar is not None else ():
        unit = slot.unit or "unknown"
        cards[unit] = cards.get(unit, 0) + (1 if slot.count is None else slot.count)
    return cards


def format_report(report: Report, result: BattleResult | None) -> str:
    """One log line; "-" for what there is not, "?" for a result that was not read."""
    hall = report.hall
    stars = None if result is None else result.stars
    percent = None if result is None else result.percent
    return format_event(
        "battle_report",
        plan=report.plan or "-",
        trial_eligible="-" if report.eligible is None else str(report.eligible).lower(),
        side=report.side or "-",
        hall_x="-" if hall is None else hall.at.x,
        hall_y="-" if hall is None else hall.at.y,
        hall_level="-" if hall is None else hall.level or "-",
        left=",".join(f"{unit}:{n}" for unit, n in report.left().items()) or "-",
        stars="?" if stars is None else stars,
        percent="?" if percent is None else percent,
        warden_early=report.early or "-",
        warden_would_fire=report.would_fire or "-",
    )
