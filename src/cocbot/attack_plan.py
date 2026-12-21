"""The plan of an attack: which unit goes where and when, and the time-outs of the routine.

The file (``config/attack_plan.toml``) names units and numbered points; it holds no pixel.
What it cannot do is fixed here: the number of steps, how many units one step puts on a
point and how long anything may take all have caps in this module.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path

from cocbot.battle_layout import EDGES, MAX_POINTS
from cocbot.errors import InputError, VisionError
from cocbot.village import _integer, _keys, _table, _tables
from cocbot.vision import read_layout_toml

MAX_STEPS = 40
MAX_EACH = 20
MAX_AT_S = 180
_UNIT_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


class Action(StrEnum):
    DEPLOY = "deploy"
    SPELL = "spell"
    ABILITY = "ability"
    # Every spell card of the troop bar that still holds a spell: all of them, one after
    # the other, on the spell points of the step (taken in turn). No unit: the bar says
    # which spells there are, so a spell the plan does not name is not left unused.
    SPELLS_LEFT = "spells_left"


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


def _parse_step(table: Mapping[str, object], where: str) -> Step:
    for key in table:
        if key not in {"unit", "action", "points", "each", "at_s"}:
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
    return Step(unit, action, tuple(points), each, float(at_s))


def load_attack_plan(path: Path) -> AttackPlan:
    """Read and fully validate the plan file. That a point number exists in the battle
    layout is checked where both are known (``attack_layout.load_attack_layout``)."""
    data = read_layout_toml(path, "attack plan")
    _keys(data, {"edges", "timing", "step"}, str(path))
    edges = data["edges"]
    if (
        type(edges) is not list
        or not edges
        or any(edge not in EDGES for edge in edges)
        or len(set(edges)) != len(edges)
    ):
        raise VisionError(f"{path}: edges: needs one or more of {', '.join(EDGES)}, each once")
    steps = tuple(
        _parse_step(entry, f"{path}: step {number}")
        for number, entry in enumerate(_tables(data["step"], f"{path}: step"), start=1)
    )
    if not 1 <= len(steps) <= MAX_STEPS:
        raise VisionError(f"{path}: needs 1 to {MAX_STEPS} steps")
    if any(later.at_s < earlier.at_s for earlier, later in zip(steps, steps[1:], strict=False)):
        raise VisionError(f"{path}: the steps must be in the order of their at_s")
    if steps[0].action is not Action.DEPLOY:
        raise VisionError(f"{path}: the first step must deploy a unit")
    return AttackPlan(tuple(edges), _parse_timing(data["timing"], f"{path}: [timing]"), steps)


def edge_first(plan: AttackPlan, edge: str) -> AttackPlan:
    """The plan with ``edge`` tried first; the other edges of the plan keep their order.
    Only an edge the plan already names can be put first."""
    if edge not in plan.edges:
        raise InputError(
            f"edge must be one of the plan's edges ({', '.join(plan.edges)}), got {edge!r}"
        )
    return replace(plan, edges=(edge, *(other for other in plan.edges if other != edge)))
