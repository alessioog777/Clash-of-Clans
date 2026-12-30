"""The steps of a battle that move refused deploy points (``EdgeOut``, mixed into
``Battle``): before the first troop those ``enemy_edge`` finds, and with ``[edge_points]
step_out`` a point the game refused goes a step out before every further try."""

import logging
from collections.abc import Callable, Collection

from cocbot.attack_plan import AttackPlan
from cocbot.attack_report import Report
from cocbot.attack_tap import AttackTapper
from cocbot.battle_layout import MAX_STEPS, BattleLayout, step_place
from cocbot.enemy_hall import Hall, look_for_hall, side_by_hall
from cocbot.errors import InputError, SessionLocked, VisionError
from cocbot.geometry import Frame, Point
from cocbot.plan_trial import PlanTurns
from cocbot.supervisor import format_event
from cocbot.wide_layouts import BATTLE
from cocbot.wide_view import hidden

log = logging.getLogger("cocbot.attack")

# A point of an edge by its number (from 1), as ``AttackTapper.deploy`` takes it.
Name = tuple[str, int]
Moves = dict[Name, Point]
# What to use instead of the fixed points on this frame.
EdgeFinder = Callable[[Frame], Moves]
# After so many refusals on a side since a moved point took a troop (2 to 3 s each; a row
# counted in one look is none), the points refused alone are used only when no other is left:
# one point can go all the way out (``MAX_STEPS``) before that.
MAX_LOST = 4
# A hero who walks by covers the town hall for a moment: so many looks for it, this far apart,
# and no further one after so long (a slow PC; the battle starts by itself after 30 s).
HALL_LOOKS = 3
HALL_AGAIN_S = 0.6
HALL_TIME_S = 3.0


def places(moves: Moves) -> str:
    """For the log: "sw1@262:471,sw2@174:405", "-" for none."""
    return ",".join(f"{e}{n}@{p.x}:{p.y}" for (e, n), p in moves.items()) or "-"


class EdgeOut:
    """Mixed into ``Battle``: asks the finder once, before the first spell or troop."""

    _tapper: AttackTapper
    _edge_finder: EdgeFinder | None
    _blocked: set[str]
    _strikes: dict[str, int]
    _battle_layout: BattleLayout
    _edges: list[str]
    _turns: PlanTurns
    _started: float | None
    _sleep: Callable[[float], None]
    _clock: Callable[[], float]
    report: Report

    def _init_step_out(self, mode: str) -> None:
        self._step_out = mode
        self._took: set[Name] = set()  # points a troop was seen to go out on
        self._steps_out: dict[Name, int] = {}  # moved here: so many steps, 0 is back home
        self._steps_before: dict[Name, int] = {}  # the same before the last move
        # Where they did not take a troop, tapped alone, in steps.
        self._refused: dict[Name, set[int]] = {}
        self._found: dict[str, int] = {}  # by side: how far out a moved point last took one
        self._released: set[Name] = set()  # blocked after they took troops, and used again
        self._lost: dict[str, int] = {}

    def _points_refused(self, names: Collection[Name]) -> None:
        """The taps on ``names``, counted together, put nothing down: the points go one step
        out, a point tapped alone again and again up to ``MAX_STEPS``. A point that took a
        troop before is good, so with one of those among them the taps were lost in another
        way (a slow PC), which says nothing about the others."""
        if self._step_out == "off" or self._took.intersection(names):
            return
        if len(names) > 1:
            self._step_to(names, 1)
            return
        name = next(iter(names))
        edge = name[0]
        self._lost[edge] = self._lost.get(edge, 0) + 1
        if self._step_out == "use" and self._lost[edge] == MAX_LOST:
            log.warning(format_event("edge_points_given_up", edge=edge, lost=MAX_LOST))
        self._refused.setdefault(name, set()).add(self._steps_out.get(name, 0))
        found = self._found.get(edge, 0)
        # Another point went all the way in vain, and none was taken further out: no use.
        vain = not found and any(
            len(at) > MAX_STEPS
            for other, at in self._refused.items()
            if other[0] == edge and other != name
        )
        moved = not vain and self._step_to(names, found)
        if self._step_out != "use" or moved or self._started is not None:
            return
        if vain or name in self._steps_out:
            # Before the first troop the next side is better than a second try here.
            self._blocked.add(f"{edge}{name[1]}")
            log.warning(format_event("attack_point_blocked", point=f"{edge}{name[1]}"))

    def _points_took(self, names: Collection[Name]) -> None:
        """Every one of ``names`` took a troop. The first time, where it had been moved, those
        that never took any follow it, and the count of the side starts again."""
        new = set(names) - self._took
        self._took |= new
        if self._step_out != "use":
            return
        for edge, number in new & self._steps_out.keys():
            self._lost[edge] = 0
            self._found[edge] = self._steps_out[edge, number]
            self._step_to([(edge, n) for n in self._numbers(edge)], self._found[edge])

    def _point_was_late(self, name: Name) -> None:
        """The last tap on ``name`` was taken after all: back to where that was."""
        self._blocked.discard(f"{name[0]}{name[1]}")
        self._refused.pop(name, None)
        if self._step_out == "use" and name in self._steps_before and name not in self._took:
            self._move_points({name: self._steps_before[name]})

    def _numbers(self, edge: str) -> range:
        return range(1, len(self._battle_layout.deploy[edge].points) + 1)

    def _preferred(self, edge: str, free: list[int]) -> list[int]:
        """Of the ``free`` (not blocked) points those to use. After ``MAX_LOST`` refusals on
        this side the ones refused alone wait until no other is left. Before them, and
        before a step ends for want of a point, those that took troops and were blocked
        after that get a second chance, once: without it the army may stay in the bar."""
        if self._step_out != "use":
            return free
        given_up = (
            self._refused.keys() - self._took if self._lost.get(edge, 0) >= MAX_LOST else set()
        )
        good = [n for n in free if (edge, n) not in given_up]
        if good:
            return good
        again = [n for n in self._numbers(edge) if (edge, n) in self._took - self._released]
        if not again:
            return free
        self._released.update((edge, n) for n in again)
        for n in again:
            self._blocked.discard(f"{edge}{n}")
            self._strikes[f"{edge}{n}"] = 0
        log.info(format_event("edge_points_again", points=",".join(f"{edge}{n}" for n in again)))
        return again

    def _step_to(self, names: Collection[Name], least: int) -> bool:
        """Every one of ``names`` that never took a troop goes to the first place at least
        ``least`` steps out that did not refuse it and that no button of a 16:9 screen covers;
        not one moved before the battle. False when no point has such a place."""
        steps: dict[Name, int] = {}
        for name in sorted(names):
            if name in self._took or (name in self._tapper.moved and name not in self._steps_out):
                continue
            if self._step_out == "shadow" and name in self._steps_out:
                continue  # it never went there: nothing is known of the next step
            refused = self._refused.get(name, ())
            free = [n for n in range(least, MAX_STEPS + 1) if n not in refused]
            free = [n for n in free if not n or not hidden(BATTLE, self._stepped(name, n))]
            if free:
                steps[name] = free[0]
        self._move_points(steps)
        return bool(steps)

    def _stepped(self, name: Name, steps: int) -> Point:
        edge, number = name
        return step_place(edge, self._battle_layout.deploy[edge].points[number - 1], steps)

    def _move_points(self, steps: dict[Name, int]) -> None:
        """Move points so many steps out, 0: home. A new place starts without a strike."""
        steps = {name: n for name, n in steps.items() if n != self._steps_out.get(name, 0)}
        out = {name: self._stepped(name, n) for name, n in steps.items() if n}
        back = [name for name, n in steps.items() if not n]
        self._steps_before.update({name: self._steps_out.get(name, 0) for name in steps})
        self._steps_out.update(steps)
        if out:
            log.info(format_event("edge_step_out", mode=self._step_out, moved=places(out)))
        if back:
            points = ",".join(f"{edge}{number}" for edge, number in back)
            log.info(format_event("edge_step_back", points=points))
        if self._step_out != "use":
            return
        moved = {name: at for name, at in self._tapper.moved.items() if name not in back}
        self._tapper.moved = {**moved, **out}
        for edge, number in steps:
            self._blocked.discard(f"{edge}{number}")
            self._strikes[f"{edge}{number}"] = 0

    def _look_for_hall(self, look: Callable[[], Frame]) -> Hall | None:
        start = self._clock()
        for again in range(HALL_LOOKS):
            if again:
                if self._clock() - start >= HALL_TIME_S:
                    break
                self._sleep(HALL_AGAIN_S)
            hall = look_for_hall(look())
            if hall is not None:
                return hall
        return None

    def _choose_side(self, plan: AttackPlan, look: Callable[[], Frame]) -> AttackPlan:
        """The order of the sides, and the deploy points that are not those of the layout. A
        plan with points of its own (``plan_trial``) goes first to the sides they are on.
        Returns the plan to play: a trial is left out on a base that does not take part."""
        # Fixed spell points belong to one side.
        by_hall = plan.aim_spells and not plan.edge_chosen
        needed = self._turns.open or (by_hall and len(self._edges) > 1)
        hall = self._look_for_hall(look) if needed else None
        plan = self._turns.settle(plan, None if hall is None else hall.at)
        edges = list(dict.fromkeys(edge for edge, _ in plan.deploy)) or self._edges
        if by_hall:
            edges = side_by_hall(edges, hall)
        self.report.plan, self.report.eligible = plan.name, self._turns.eligible
        self.report.hall = hall
        self._edges = [*edges, *(edge for edge in self._edges if edge not in edges)]
        self._move_edge_points(look)
        self._tapper.moved = {**self._tapper.moved, **plan.deploy}
        return plan

    def _move_edge_points(self, look: Callable[[], Frame]) -> None:
        self._tapper.moved = {}
        if self._edge_finder is None or self._tapper.committed:
            return
        try:
            self._tapper.moved = self._edge_finder(look())
        except SessionLocked:
            raise
        except (InputError, VisionError) as exc:
            why = " ".join(str(exc).split())
            log.warning(format_event("edge_points_failed", why=why))
