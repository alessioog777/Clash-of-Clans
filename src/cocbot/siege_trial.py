"""The Battle Blimp against the Stone Slammer: whose turn it is, and one line per battle.

``[attack] siege_trial``, off by default, only for the farm (``cocbot run --attack``). A battle
takes part when it is played by ``siege_trial_plan``, the clan castle is filled (its Rage is in
the troop bar: an empty machine releases nothing) and the window "Change Troops" offers both
machines. ``attack_siege`` opens that window in every such battle, no matter whose turn it is:
only then "on offer" is known for both sides, and both lose the same time.

The turns come in pairs, each pair in a random order. What is left of a pair stands in
``<logging dir>/siege_trial_turns.json``, so the order goes on after a restart. A turn is used
up when something was deployed; a battle without the offer uses none.

Every battle of the plan that began gets one line in ``<logging dir>/siege_trial.jsonl``.
``assigned`` is the machine whose turn it was, also when the change failed: the two sides are
compared by it. Without a turn it is null and ``why`` says why. ``card`` is what the siege card
showed in the end, ``deployed`` what was seen to go out. ``scripts/siege_trial_report.py``
evaluates the lines. Nothing here raises: a full disk costs the line, not the battle.
"""

import json
import logging
import os
import random
from collections.abc import Collection
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from cocbot.attack_plan import Action, AttackPlan
from cocbot.attack_report import Report
from cocbot.battle_result import BattleResult
from cocbot.config import Config
from cocbot.errors import ConfigError
from cocbot.siege_look import BLIMP, CHOICES, SLAMMER
from cocbot.supervisor import format_event
from cocbot.troop_bar import clan_name

log = logging.getLogger("cocbot.attack")

LINES_NAME = "siege_trial.jsonl"
TURNS_NAME = "siege_trial_turns.json"
SIDES = (SLAMMER, BLIMP)
CLAN_RAGE = clan_name("rage_spell")
# Why a battle of the plan got no turn.
CASTLE_EMPTY, OTHER_CARD, LATE = "castle_empty", "other_card", "late"
NO_WINDOW, NOT_OFFERED = "no_window", "not_offered"


@dataclass
class Entry:
    """One battle of the plan on trial."""

    plan: str
    castle_filled: bool
    # The siege card before anything was tapped, and in the end.
    start: str | None
    card: str | None
    # The machines of ``SIDES`` in the window; None: it was not seen open.
    offered: list[str] | None = None
    assigned: str | None = None
    why: str = ""


def hall_down(result: BattleResult | None) -> bool | None:
    """Whether the town hall fell: half of the damage gives one star and the hall another."""
    if result is None or result.stars is None:
        return None
    if result.stars == 1:
        return None if result.percent is None else result.percent < 50
    return result.stars > 1


class PairTurns:
    """The machines in random order, each once in two turns, kept in ``path``."""

    def __init__(self, path: Path, rng: random.Random) -> None:
        self._path = path
        self._rng = rng
        self._left: dict[str, list[str]] = {}
        self._kept = True

    def _read(self) -> None:
        if not self._kept or not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))["left"]
            left = {str(plan): list(units) for plan, units in raw.items()}
            if any(len(set(u)) != len(u) or not set(u) <= set(SIDES) for u in left.values()):
                raise ValueError("not the machines of this trial")
            self._left = left
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            why = " ".join(str(exc).split())
            log.warning(format_event("siege_trial_unreadable", path=str(self._path)) + f" - {why}")

    def _write(self) -> None:
        if not self._kept:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"left": self._left}), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError as exc:
            # A file of an older turn would be read again: this run goes on without it.
            log.warning(format_event("siege_trial_not_written", path=str(self._path)) + f" - {exc}")
            self._kept = False

    def next(self, plan: str) -> str:
        """The machine whose turn it is; the same one until ``used``."""
        self._read()
        if not self._left.get(plan):
            self._left[plan] = self._rng.sample(SIDES, len(SIDES))
            self._write()
        return self._left[plan][0]

    def used(self, plan: str) -> None:
        self._read()
        self._left[plan] = self._left.get(plan, [])[1:]
        self._write()


class SiegeTrial:
    """One instance per run. A battle calls ``begin``, then ``choose`` or ``without``, the
    attack ``finish``."""

    def __init__(self, plan: str, logs_dir: Path, rng: random.Random | None = None) -> None:
        self._plan = plan
        self._path = logs_dir / LINES_NAME
        self._turns = PairTurns(logs_dir / TURNS_NAME, rng or random.Random())
        self.entry: Entry | None = None

    def begin(self, plan: AttackPlan, units: Collection[str], start: str | None) -> bool:
        """Whether this battle opens the window; ``units``: those of the untouched troop bar."""
        self.entry = None
        if plan.name != self._plan:
            return False
        filled = CLAN_RAGE in units
        why = "" if filled and start else OTHER_CARD if filled else CASTLE_EMPTY
        self.entry = Entry(plan.name, filled, start, start, why=why)
        return not why

    def without(self, why: str) -> None:
        """No turn for this battle after all."""
        if self.entry is not None:
            self.entry.why = why

    def choose(self, offered: Collection[str]) -> str:
        """What the siege card is to show, of what the window offers."""
        entry = self.entry
        assert entry is not None
        entry.offered = [unit for unit in SIDES if unit in offered]
        if len(entry.offered) == len(SIDES):
            entry.why, entry.assigned = "", self._turns.next(entry.plan)
            return entry.assigned
        entry.why = NOT_OFFERED
        return SLAMMER if SLAMMER in offered or entry.start is None else entry.start

    def shows(self, unit: str) -> None:
        if self.entry is not None:
            self.entry.card = unit

    def finish(self, report: Report, result: BattleResult | None) -> None:
        """The attack is over: the turn is used and the line written, if the battle began."""
        entry, self.entry = self.entry, None
        if entry is None or not report.deployed:
            return
        if entry.assigned is not None:
            self._turns.used(entry.plan)
        line = {
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            **asdict(entry),
            "deployed": next((unit for unit in CHOICES if report.deployed.get(unit)), None),
            "side": report.side or None,
            "hall_level": None if report.hall is None else report.hall.level,
            "stars": None if result is None else result.stars,
            "percent": None if result is None else result.percent,
            "hall_down": hall_down(result),
        }
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as lines:
                lines.write(json.dumps(line) + "\n")
        except OSError as exc:
            log.warning(format_event("siege_trial_not_logged", path=str(self._path)) + f" - {exc}")


def siege_trial_for(config: Config, plan: AttackPlan) -> SiegeTrial | None:
    """The trial of ``[attack]``; None when it is off. Raises ``ConfigError`` when the plan it
    names cannot play it."""
    if not config.attack.siege_trial:
        return None
    name = config.attack.siege_trial_plan
    plans = {one.name: one for one in (plan, *plan.others)}
    if name not in plans:
        known = ", ".join(plans)
        raise ConfigError(f"attack.siege_trial_plan: there is no plan {name!r} (only {known})")
    placed = {step.unit for step in plans[name].steps if step.action is Action.DEPLOY}
    if missing := [unit for unit in SIDES if unit not in placed]:
        raise ConfigError(
            f"attack.siege_trial: plan {name!r} has no step for {' and '.join(missing)}: "
            "add one, or set siege_trial = false"
        )
    return SiegeTrial(name, config.logging.dir)
