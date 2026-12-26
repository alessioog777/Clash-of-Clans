"""The steps of a battle that move refused deploy points (``EdgeOut``, mixed into
``Battle``): before the first troop those ``enemy_edge`` finds, and with ``[edge_points]
step_out`` a point the game refused goes one step out before its second try."""

import logging
from collections.abc import Callable, Collection

from cocbot.attack_plan import AttackPlan
from cocbot.attack_report import Report
from cocbot.attack_tap import AttackTapper
from cocbot.battle_layout import BattleLayout, check_map_point
from cocbot.enemy_hall import look_for_hall, side_by_hall
from cocbot.errors import InputError, SessionLocked, VisionError
from cocbot.geometry import Frame, Point
from cocbot.plan_trial import PlanTurns
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.attack")

# A point of an edge by its number (from 1), as ``AttackTapper.deploy`` takes it.
Name = tuple[str, int]
Moves = dict[Name, Point]
# What to use instead of the fixed points on this frame.
EdgeFinder = Callable[[Frame], Moves]
# About 0.9 tiles straight out, in pixels: the refused points lay up to 1.3 tiles inside the
# red line, and the game takes a tap less than 0.87 tiles inside it. On eight bases of the
# large account (25. and 26.12.) one step often ended just inside the line, two on it or
# outside: a point goes ``STEPS_OUT`` steps, or fewer where the map ends.
STEPS_OUT = (2, 1)
STEP_OUT = {"sw": (-9, 7), "se": (9, 7), "nw": (-9, -7), "ne": (9, -7)}
# After so many refusals on a side since a moved point took a troop (2 to 3 s each; a row
# counted in one look is one), the points refused alone are used only when no other is left.
MAX_LOST = 4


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
    report: Report

    def _init_step_out(self, mode: str) -> None:
        self._step_out = mode
        self._took: set[Name] = set()  # points a troop was seen to go out on
        self._refused: set[Name] = set()  # those that did not take one, tapped alone
        self._refused_at_home: set[Name] = set()  # of these, at the place of the layout
        self._stepped: set[Name] = set()  # they went out once, and may be back
        self._released: set[Name] = set()  # blocked after they took troops, and used again
        self._lost: dict[str, int] = {}

    def _points_refused(self, names: Collection[Name]) -> None:
        """The taps on ``names``, counted together, put nothing down: the points go one step
        out. A point that took a troop before is good, so with one of those among them the
        taps were lost in another way (a slow PC), which says nothing about the others."""
        if self._step_out == "off" or self._took.intersection(names):
            return
        name = next(iter(names))
        if len(names) == 1:
            self._refused.add(name)
        if len(names) > 1 or name not in self._stepped or name not in self._tapper.moved:
            if len(names) == 1:
                self._refused_at_home.add(name)
            self._move_out(names)
        elif not any(
            n[0] == name[0] and n in self._tapper.moved for n in self._took & self._stepped
        ):
            # Refused further out, where no other point was taken either.
            self._move_back(names)
        for edge in {edge for edge, _ in names}:
            self._lost[edge] = self._lost.get(edge, 0) + 1
            if self._step_out == "use" and self._lost[edge] == MAX_LOST:
                log.warning(format_event("edge_points_given_up", edge=edge, lost=MAX_LOST))

    def _points_took(self, names: Collection[Name]) -> None:
        """Every one of ``names`` took a troop. The first time, where it had gone out, or back,
        those that never took any follow it, and the count of the side starts again."""
        new = set(names) - self._took
        self._took |= new
        if self._step_out != "use":
            return
        for edge, number in new:
            if (edge, number) in self._stepped:
                self._lost[edge] = 0
                others = [(edge, n) for n in self._numbers(edge) if (edge, n) not in self._took]
                out = (edge, number) in self._tapper.moved
                (self._move_out if out else self._move_back)(others)

    def _numbers(self, edge: str) -> range:
        return range(1, len(self._battle_layout.deploy[edge].points) + 1)

    def _preferred(self, edge: str, free: list[int]) -> list[int]:
        """Of the ``free`` (not blocked) points those to use. After ``MAX_LOST`` refusals on
        this side the ones refused alone wait until no other is left. Before them, and
        before a step ends for want of a point, those that took troops and were blocked
        after that get a second chance, once: without it the army may stay in the bar."""
        if self._step_out != "use":
            return free
        given_up = self._refused - self._took if self._lost.get(edge, 0) >= MAX_LOST else set()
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

    def _move_out(self, names: Collection[Name]) -> None:
        """Once per point, and never one that was moved before the battle."""
        battle, moves = self._battle_layout, {}
        for name in sorted(names):
            if name in self._took or name in self._stepped or name in self._tapper.moved:
                continue
            old, (dx, dy) = battle.deploy[name[0]].points[name[1] - 1], STEP_OUT[name[0]]
            for steps in STEPS_OUT:
                new = Point(old.x + steps * dx, old.y + steps * dy)
                try:
                    check_map_point(new, battle.size, battle.map, battle.hud)
                except InputError:
                    continue
                moves[name] = new
                break
        if not moves:
            return
        self._stepped.update(moves)
        log.info(format_event("edge_step_out", mode=self._step_out, moved=places(moves)))
        if self._step_out == "use":
            self._tapper.moved = {**self._tapper.moved, **moves}

    def _move_back(self, names: Collection[Name]) -> None:
        """To the place of the layout, where the point may only have shared a lost row; not
        where it was refused there alone, nor one moved before the battle."""
        moved = dict(self._tapper.moved)
        back = (self._stepped & set(names) & moved.keys()) - self._refused_at_home
        if back:
            self._tapper.moved = {n: p for n, p in moved.items() if n not in back}
            points = ",".join(f"{edge}{number}" for edge, number in sorted(back))
            log.info(format_event("edge_step_back", points=points))

    def _choose_side(self, plan: AttackPlan, look: Callable[[], Frame]) -> AttackPlan:
        """The order of the sides, and the deploy points that are not those of the layout. A
        plan with points of its own (``plan_trial``) goes first to the sides they are on.
        Returns the plan to play: a trial is left out on a base that does not take part."""
        # Fixed spell points belong to one side.
        by_hall = plan.aim_spells and not plan.edge_chosen
        needed = self._turns.open or (by_hall and len(self._edges) > 1)
        hall = look_for_hall(look()) if needed else None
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
