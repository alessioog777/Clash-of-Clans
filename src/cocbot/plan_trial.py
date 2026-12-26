"""A plan on trial: a changed plan that every second battle plays, to compare the two.

``[attack] trial_file`` names a small file: the plan it changes (``trial_of``) and steps. The
steps of the trial take the place of all steps of that plan for the same unit and action; the
others stay, so the two plans differ in nothing but what the file says. With ``[[deploy]]``
the trial has deploy points of its own: seven on each side it names, numbered like those of
``config/battle.toml``. It then attacks from one of these sides (of those of a plan with
``aim_spells`` the one nearest to the town hall), and from the others only when they are refused.

Only a base whose town hall is found above ``HALL_ABOVE`` takes part: the trial comes from an
upper side, and from there the way to a hall further down is long. On all other bases the plan
itself is played, no matter whose turn it is, and no turn is used up. Both plans are judged by the
same rule and the log says so for both (``trial_eligible``), so only like is compared with like.

Which of the two was played last stands in ``<logging dir>/plan_trial.json``. It is written
when a battle starts to deploy, and read before the next one: the turns go on after a restart,
and a battle given up before its first troop takes no turn. The log names the plan of every
battle (``attack_plan_chosen name=...``) and sums each one up (``battle_report``), which
``scripts/compare_plans.py`` evaluates.
"""

import json
import logging
import os
from collections.abc import Collection
from dataclasses import replace
from pathlib import Path

from cocbot.attack_plan import AttackPlan, Step, check_steps, choose_plan, parse_step, unit_name
from cocbot.errors import VisionError
from cocbot.geometry import Point
from cocbot.supervisor import format_event
from cocbot.village import _keys, _tables
from cocbot.vision import read_layout_toml

log = logging.getLogger("cocbot.attack")

FILE_NAME = "plan_trial.json"
# So many deploy points has a side of config/battle.toml.
POINTS = 7
# The row (of 750) above which a town hall must stand for its base to take part in the trial.
HALL_ABOVE = 380


def _merged(plan: AttackPlan, steps: tuple[Step, ...]) -> tuple[Step, ...]:
    """The steps of ``plan`` with those of the trial in the place of their kind."""
    kinds = {(step.unit, step.action) for step in steps}
    kept = [step for step in plan.steps if (step.unit, step.action) not in kinds]
    return tuple(sorted((*steps, *kept), key=lambda step: step.at_s))


def _deploy_points(entries: object, plan: AttackPlan, where: str) -> dict[tuple[str, int], Point]:
    points: dict[tuple[str, int], Point] = {}
    for number, entry in enumerate(_tables(entries, where), start=1):
        _keys(entry, {"edge", "points"}, f"{where} {number}")
        edge, places = entry["edge"], entry["points"]
        if edge not in plan.edges or (edge, 1) in points:
            raise VisionError(f"{where} {number}: edge must be a side of the plan, each once")
        if type(places) is not list or len(places) != POINTS:
            raise VisionError(f"{where} {number}: needs {POINTS} points")
        for count, place in enumerate(places, start=1):
            if type(place) is not list or [type(v) for v in place] != [int, int]:
                raise VisionError(f"{where} {number}: point {count} must be [x, y]")
            points[edge, count] = Point(*place)
    return points


def load_trial(path: Path, plan: AttackPlan) -> AttackPlan:
    """``plan`` with the trial of the file ``path`` in its ``trials``."""
    data = read_layout_toml(path, "plan trial")
    optional = {"deploy", "step"} & set(data)
    if not optional:
        raise VisionError(f"{path}: needs a [[step]] or a [[deploy]]")
    _keys(data, {"name", "trial_of"} | optional, str(path))
    name = unit_name(data["name"], f"{path}: name")
    base_name = unit_name(data["trial_of"], f"{path}: trial_of")
    plans = {one.name: one for one in (plan, *plan.others)}
    if name in plans:
        raise VisionError(f"{path}: name: {name!r} is a plan of the plan file already")
    base = plans.get(base_name)
    if base is None:
        raise VisionError(f"{path}: trial_of: there is no plan {base_name!r}")
    steps: tuple[Step, ...] = ()
    if "step" in data:
        tables = _tables(data["step"], f"{path}: step")
        steps = tuple(
            parse_step(table, f"{path}: step {number}")
            for number, table in enumerate(tables, start=1)
        )
    deploy = _deploy_points(data["deploy"], base, f"{path}: deploy") if "deploy" in data else {}
    own = {(step.unit, step.action) for step in base.steps}
    for step in steps:
        if (step.unit, step.action) not in own:
            raise VisionError(
                f"{path}: plan {base_name!r} has no step {step.action.value} {step.unit!r}"
            )
    merged = check_steps(_merged(base, steps), f"{path}: steps")
    trial = replace(base, name=name, steps=merged, others=(), trial_of=base_name, deploy=deploy)
    return replace(plan, trials=(trial,))


class PlanTurns:
    """Whose turn it is. ``path`` None keeps it in memory only; with ``on`` False no trial is
    played or logged: for battles that are not part of the comparison."""

    def __init__(self, path: Path | None, *, on: bool = True) -> None:
        self._path = path
        self._on = on
        self._last: dict[str, str] = {}
        # The plan on trial and the one of the two this battle plays.
        self._now: tuple[str, str] | None = None
        # The plan it is a trial of, until ``settle`` has decided about this base.
        self._base: AttackPlan | None = None
        # Whether the base takes part; None without a trial for the army.
        self.eligible: bool | None = None

    @property
    def open(self) -> bool:
        """Whether the plan still depends on where the town hall is (``settle``)."""
        return self._base is not None

    def _read(self) -> dict[str, str]:
        if self._path is None or not self._path.exists():
            return self._last
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            return {str(base): str(name) for base, name in raw["last"].items()}
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            why = " ".join(str(exc).split())
            log.warning(format_event("plan_trial_unreadable", path=str(self._path)) + f" - {why}")
            return self._last

    def choose(self, plan: AttackPlan, units: Collection[str]) -> AttackPlan:
        """The plan for a troop bar with ``units`` (``choose_plan``), or its trial when the
        last battle played that plan itself. With a trial ``settle`` has the last word."""
        chosen = choose_plan(plan, units)
        trials = plan.trials if self._on else ()
        trial = next((one for one in trials if one.trial_of == chosen.name), None)
        self._now = self._base = self.eligible = None
        if trial is None:
            log.info(format_event("attack_plan_chosen", name=chosen.name))
            return chosen
        self._base = chosen
        self._last = self._read()
        if self._last.get(chosen.name) == chosen.name:
            chosen = trial
        self._now = (trial.trial_of, chosen.name)
        return chosen

    def settle(self, plan: AttackPlan, hall: Point | None) -> AttackPlan:
        """``plan`` as ``choose`` gave it, or the plan the trial is a change of when this base
        does not take part: then no turn is used up either."""
        base = self._base
        if base is None:
            return plan
        self._base = None
        self.eligible = hall is not None and hall.y < HALL_ABOVE
        if not self.eligible:
            plan, self._now = base, None
        eligible = str(self.eligible).lower()
        log.info(format_event("attack_plan_chosen", name=plan.name, trial_eligible=eligible))
        return plan

    def played(self) -> None:
        """The battle of the plan ``choose`` gave has begun. Never raises: a turn that cannot
        be written down is still remembered by this run."""
        if self._now is None:
            return
        base, name = self._now
        self._last = {**self._last, base: name}
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"last": self._last}), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError as exc:
            # A file of an older turn would be read again: this run goes on without it.
            log.warning(format_event("plan_trial_not_written", path=str(self._path)) + f" - {exc}")
            self._path = None


def plan_turns(logs_dir: Path) -> PlanTurns:
    return PlanTurns(logs_dir / FILE_NAME)
