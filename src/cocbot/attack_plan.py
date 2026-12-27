"""The plan of an attack: which unit goes where and when, and the time-outs of the routine.

The file (``config/attack_plan.toml``) names units and numbered points; it holds no pixel.
What it cannot do is fixed here: the number of steps, how many units one step puts on a
point and how long anything may take all have caps in this module.

The file holds one plan of its own (the default, top-level ``[[step]]``) and may hold
further plans (``[[plan]]`` with ``name``, ``when``, an optional ``unless`` and
``aim_spells``, and ``[[plan.step]]``) for other armies. They share the edges and the
timing of the file. A battle plays the first further plan whose ``when`` units are all in
the troop bar and whose ``unless`` units are all absent, else the default
(``choose_plan``).
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from cocbot.battle_layout import EDGES, MAX_POINTS
from cocbot.errors import InputError, VisionError
from cocbot.geometry import Point
from cocbot.village import _integer, _keys, _table, _tables
from cocbot.vision import read_layout_toml

MAX_STEPS = 40
MAX_EACH = 20
MAX_AT_S = 180
# Further plans of one file, at most.
MAX_PLANS = 8
DEFAULT_NAME = "default"
_UNIT_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")
_EARLY = frozenset({"early", "early_from_s", "early_below"})


class Action(StrEnum):
    DEPLOY = "deploy"
    SPELL = "spell"
    ABILITY = "ability"
    # Every spell card of the troop bar that still holds a spell: all of them, one after
    # the other, on the spell points of the step (taken in turn). No unit: the bar says
    # which spells there are, so a spell the plan does not name is not left unused.
    SPELLS_LEFT = "spells_left"


class Early(StrEnum):
    """What an ability step does when a hero is in distress before its time."""

    OFF = "off"
    # Only log when it would have been used (``attack_early``).
    SHADOW = "shadow"
    USE = "use"


# The unit of a "spells_left" step: it names no unit of its own.
ANY_SPELL = "*"


@dataclass(frozen=True)
class Step:
    # A unit name; ``ANY_SPELL`` for "spells_left".
    unit: str
    action: Action
    # Numbers of the points (1 = first): of the edge for "deploy", of the spell points
    # for "spell" and "spells_left"; empty for "ability".
    points: tuple[int, ...] = ()
    each: int = 1
    at_s: float = 0.0
    # Only for "ability" (``attack_early``): from ``early_from_s`` on it is used before
    # ``at_s`` when one of these heroes has at most so many percent of health.
    early: Early = Early.OFF
    early_from_s: float = 0.0
    early_below: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class Timing:
    poll_interval_s: float
    tap_min_interval_s: float
    effect_timeout_s: float
    zoom_settle_s: float
    popup_timeout_s: float
    battle_timeout_s: float
    home_timeout_s: float


# Upper limits of the timing values, in seconds (all must be above 0).
_TIMING_MAX: Mapping[str, float] = {
    "poll_interval_s": 2,
    "tap_min_interval_s": 10,
    "effect_timeout_s": 10,
    "zoom_settle_s": 15,
    "popup_timeout_s": 300,
    "battle_timeout_s": 600,
    "home_timeout_s": 600,
}


@dataclass(frozen=True)
class AttackPlan:
    edges: tuple[str, ...]
    timing: Timing
    steps: tuple[Step, ...]
    name: str = DEFAULT_NAME
    # The units that must all be in the troop bar for this plan; empty for the default.
    when: tuple[str, ...] = ()
    # Units of which any one in the troop bar rules this plan out (a stray card, such as
    # one donated into the clan castle, must not switch a whole army to this plan).
    unless: tuple[str, ...] = ()
    # Whether Rage and Freeze go to where the own troops are (``attack_spells``) and not to
    # the points of the plan: only for an army whose units ``attack_troops`` can see.
    aim_spells: bool = False
    # Whether the first edge was asked for (``edge_first``): it then stays the first.
    edge_chosen: bool = False
    # The further plans of the file (same edges and timing), tried in order before this
    # one; empty for a further plan itself.
    others: tuple["AttackPlan", ...] = ()
    # Changed plans on trial (``plan_trial``), and the plan such a one is a change of.
    trials: tuple["AttackPlan", ...] = ()
    trial_of: str = ""
    # Its own deploy points, by edge and number, instead of those of the battle layout.
    deploy: Mapping[tuple[str, int], Point] = field(default_factory=dict)


def _parse_timing(value: object, where: str) -> Timing:
    table = _table(value, where)
    _keys(table, set(_TIMING_MAX), where)
    values: dict[str, float] = {}
    for name, high in _TIMING_MAX.items():
        number = table[name]
        if type(number) not in (int, float) or not 0 < float(number) <= high:
            raise VisionError(f"{where} {name}: must be a number in (0, {high:g}]")
        values[name] = float(number)
    return Timing(**values)


def _parse_early(table: Mapping[str, object], at_s: float, where: str) -> dict[str, Any]:
    """The fields of ``Step`` for a use before its time; none without ``early``."""
    given = _EARLY & set(table)
    if not given:
        return {}
    if table.get("action") != Action.ABILITY or given != _EARLY:
        raise VisionError(f"{where}: {', '.join(sorted(_EARLY))} belong together, to an ability")
    early, from_s, below = table["early"], table["early_from_s"], table["early_below"]
    if early not in tuple(Early):
        raise VisionError(f"{where}: early must be one of {', '.join(Early)}")
    if type(from_s) not in (int, float) or not 0 <= float(from_s) < at_s:
        raise VisionError(f"{where}: early_from_s must be a number from 0 to below at_s")
    heroes = _table(below, f"{where} early_below")
    if not heroes:
        raise VisionError(f"{where} early_below: needs one or more heroes")
    limits = tuple(
        (unit_name(unit, f"{where} early_below"), _integer(value, 1, 99, f"{where} {unit}"))
        for unit, value in heroes.items()
    )
    return {"early": Early(early), "early_from_s": float(from_s), "early_below": limits}


def parse_step(table: Mapping[str, object], where: str) -> Step:
    for key in table:
        if key not in {"unit", "action", "points", "each", "at_s"} | _EARLY:
            raise VisionError(f"{where}: unknown key {key!r}")
    unit, action = table.get("unit", ANY_SPELL), table.get("action")
    if action == Action.SPELLS_LEFT:
        if "unit" in table or "each" in table:
            raise VisionError(f"{where}: a 'spells_left' step has no unit and no 'each'")
    elif type(unit) is not str or not unit or not set(unit) <= _UNIT_CHARS:
        raise VisionError(f"{where}: unit must be a unit name (a-z, 0-9, _)")
    where = f"{where} {unit!r}"
    if action not in tuple(Action):
        raise VisionError(f"{where}: action must be one of {', '.join(Action)}")
    action = Action(action)
    points = table.get("points", [])
    if type(points) is not list or any(type(p) is not int for p in points):
        raise VisionError(f"{where}: points must be a list of point numbers")
    if any(not 1 <= p <= MAX_POINTS for p in points) or len(points) > MAX_POINTS:
        raise VisionError(f"{where}: point numbers must be between 1 and {MAX_POINTS}")
    if action is Action.ABILITY:
        if points or "each" in table:
            raise VisionError(f"{where}: an ability has no points and no 'each'")
    elif not points:
        raise VisionError(f"{where}: action {action.value!r} needs at least one point")
    at_s = table.get("at_s", 0)
    if type(at_s) not in (int, float) or not 0 <= float(at_s) <= MAX_AT_S:
        raise VisionError(f"{where}: at_s must be a number between 0 and {MAX_AT_S}")
    each = _integer(table.get("each", 1), 1, MAX_EACH, f"{where} each")
    early = _parse_early(table, float(at_s), where)
    return Step(unit, action, tuple(points), each, float(at_s), **early)


def unit_name(value: object, where: str) -> str:
    if type(value) is not str or not value or not set(value) <= _UNIT_CHARS:
        raise VisionError(f"{where}: must be a unit name (a-z, 0-9, _)")
    return value


def _parse_steps(value: object, where: str) -> tuple[Step, ...]:
    steps = tuple(
        parse_step(entry, f"{where} {number}")
        for number, entry in enumerate(_tables(value, where), start=1)
    )
    return check_steps(steps, where)


def check_steps(steps: tuple[Step, ...], where: str) -> tuple[Step, ...]:
    if not 1 <= len(steps) <= MAX_STEPS:
        raise VisionError(f"{where}: needs 1 to {MAX_STEPS} steps")
    if any(later.at_s < earlier.at_s for earlier, later in zip(steps, steps[1:], strict=False)):
        raise VisionError(f"{where}: the steps must be in the order of their at_s")
    if steps[0].action is not Action.DEPLOY:
        raise VisionError(f"{where}: the first step must deploy a unit")
    return steps


def _parse_other(value: object, edges: tuple[str, ...], timing: Timing, where: str) -> AttackPlan:
    table = _table(value, where)
    _keys(table, {"name", "when", "step"} | ({"unless", "aim_spells"} & set(table)), where)
    name = unit_name(table["name"], f"{where} name")
    where = f"{where} {name!r}"
    when = table["when"]
    if type(when) is not list or not when or len(set(map(str, when))) != len(when):
        raise VisionError(f"{where} when: needs one or more unit names, each once")
    units = tuple(unit_name(unit, f"{where} when") for unit in when)
    unless = table.get("unless", [])
    if type(unless) is not list or len(set(map(str, unless))) != len(unless):
        raise VisionError(f"{where} unless: needs a list of unit names, each once")
    excluded = tuple(unit_name(unit, f"{where} unless") for unit in unless)
    if set(excluded) & set(units):
        raise VisionError(f"{where} unless: a unit cannot be in both when and unless")
    aim = table.get("aim_spells", False)
    if type(aim) is not bool:
        raise VisionError(f"{where} aim_spells: must be true or false")
    steps = _parse_steps(table["step"], f"{where}: step")
    return AttackPlan(edges, timing, steps, name, units, excluded, aim_spells=aim)


def load_attack_plan(path: Path) -> AttackPlan:
    """Read and fully validate the plan file. That a point number exists in the battle
    layout is checked where both are known (``attack_layout.load_attack_layout``)."""
    data = read_layout_toml(path, "attack plan")
    optional = {"name", "plan"} & set(data)
    _keys(data, {"edges", "timing", "step"} | optional, str(path))
    edges = data["edges"]
    if (
        type(edges) is not list
        or not edges
        or any(edge not in EDGES for edge in edges)
        or len(set(edges)) != len(edges)
    ):
        raise VisionError(f"{path}: edges: needs one or more of {', '.join(EDGES)}, each once")
    name = unit_name(data.get("name", DEFAULT_NAME), f"{path}: name")
    timing = _parse_timing(data["timing"], f"{path}: [timing]")
    steps = _parse_steps(data["step"], f"{path}: step")
    entries = _tables(data["plan"], f"{path}: plan") if "plan" in data else []
    others = tuple(
        _parse_other(entry, tuple(edges), timing, f"{path}: plan {number}")
        for number, entry in enumerate(entries, start=1)
    )
    if len(others) > MAX_PLANS:
        raise VisionError(f"{path}: at most {MAX_PLANS} further plans")
    names = [name, *(other.name for other in others)]
    if len(set(names)) != len(names):
        raise VisionError(f"{path}: every plan needs a name of its own")
    return AttackPlan(tuple(edges), timing, steps, name, others=others)


def choose_plan(plan: AttackPlan, units: Collection[str]) -> AttackPlan:
    """The plan for a troop bar with ``units``: the first further plan whose ``when``
    units are all among them and none of whose ``unless`` units is, else ``plan`` itself."""
    present = set(units)
    for other in plan.others:
        if set(other.when) <= present and not set(other.unless) & present:
            return other
    return plan


def edge_first(plan: AttackPlan, edge: str) -> AttackPlan:
    """The plan with ``edge`` tried first; the other edges of the plan keep their order.
    Only an edge the plan already names can be put first. No trial then: it may have sides
    of its own."""
    if edge not in plan.edges:
        raise InputError(
            f"edge must be one of the plan's edges ({', '.join(plan.edges)}), got {edge!r}"
        )
    edges = (edge, *(other for other in plan.edges if other != edge))
    others = tuple(replace(other, edges=edges, edge_chosen=True) for other in plan.others)
    return replace(plan, edges=edges, others=others, trials=(), edge_chosen=True)
