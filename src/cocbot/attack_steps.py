"""The steps of the plan, one after the other, and how a battle goes on in the middle of them
(``StepsOut``, mixed into ``Battle``).

What is still to be done is kept, not what was done: ``_steps`` holds the steps that are left,
``_points_left`` the points the first of them has not used yet, ``_zaps`` the spells on buildings.
``Battle.fight`` of the farm runs through them once. A battle that counts (``cocbot run
--ranked``) calls it again when the plan was given up in the middle, after a picture that
failed for example: ``_catch_up`` then asks the troop bar what went out without having been
counted, so nothing is put down for a unit that is out already, and none is counted twice.
A step such a battle could not carry out stays among ``_steps`` (``attack_rest``).
"""

import logging
from collections.abc import Callable
from typing import Any

from cocbot.attack_cards import army_spells, units_of
from cocbot.attack_cards import used as _used
from cocbot.attack_layout import AttackLayout
from cocbot.attack_plan import Action, Step, Timing
from cocbot.attack_tap import AttackTapper, Sight
from cocbot.attack_zap import Zap
from cocbot.battle_layout import check_map_point
from cocbot.errors import InputError, VisionError
from cocbot.geometry import Frame
from cocbot.siege_look import CHOICES
from cocbot.supervisor import format_event
from cocbot.troop_bar import Slot

log = logging.getLogger("cocbot.attack")


class StepsOut:
    _tapper: AttackTapper
    _layout: AttackLayout
    _timing: Timing
    _sleep: Callable[[float], None]
    _clock: Callable[[], float]
    _sight: Callable[[], Sight]
    _slot: Callable[[str], Slot | None]
    _count: Callable[[str, int], None]
    _put_one: Callable[[str, int, bool], bool]
    _row: Callable[[str, list[int]], int]
    _wait_for: Callable[[Step], None]
    _spells_left: Callable[[Step], None]
    _ability: Callable[[str], None]
    _planned_ability: Callable[[str], None]
    _troops_first: Callable[[], None]
    _more_steps: Callable[[], bool]
    _later: Callable[[], None]
    _zap_again: Callable[[], bool]
    _late_siege: Callable[[], None]
    _siege_failed: bool
    _edges: list[str]
    _blocked: set[str]
    _strikes: dict[str, int]
    _started: float | None
    _paused: float
    report: Any
    # None until everything before the first step is done; then the steps that are left.
    _steps: list[Step] | None = None
    _all_steps: tuple[Step, ...] = ()
    _first_edges: tuple[str, ...] = ()
    # The points the first of ``_steps`` still needs; None: it has not begun.
    _points_left: list[int] | None = None
    # The spells on buildings that are left, as (unit, number of the point); None: that is over.
    _zaps: list[tuple[str, int]] | None = None
    # The unit of the last deployment that was begun.
    _unit: str | None = None
    # A battle that counts (``cocbot run --ranked``).
    _counted = False
    # Why the last step was given up before it was done (``attack_rest``); "": it was not.
    _gave_up = ""
    # So many wasted taps are from before the battle went on.
    _forgiven = 0

    def _carry_out(self) -> None:
        self._drop_zaps()
        steps = self._steps
        assert steps is not None
        while steps or self._more_steps():
            self._troops_first()
            self._gave_up = ""
            self._step(steps[0])
            if self._counted and self._gave_up:
                self._later()
                continue
            steps.pop(0)
            self._points_left = None

    def _step(self, step: Step) -> None:
        if step.action is Action.SPELLS_LEFT:
            self._wait_for(step)
            self._spells_left(step)
            return
        if self._siege_failed and step.unit in CHOICES:
            # Which of these steps is the one is said by the card, as late as possible.
            self._wait_for(step)
            self._late_siege()
        if step.unit not in units_of(self._tapper.reference):
            log.info(format_event("attack_step_skipped", unit=step.unit, why="not_in_bar"))
            return
        self._wait_for(step)
        if step.action is Action.ABILITY:
            self._planned_ability(step.unit)
            self._ability(step.unit)
        else:
            self._deploy(step)

    def _deploy(self, step: Step) -> None:
        spell = step.action is Action.SPELL
        if self._points_left is None:
            self._points_left = [number for number in step.points for _ in range(step.each)]
        numbers = self._points_left
        while numbers:
            if not self._put_one(step.unit, numbers[0], spell):
                return
            del numbers[0]
            if not spell and len(numbers) > 1:
                del numbers[: self._row(step.unit, numbers)]

    # -- spells on buildings, before the first troop -----------------------------------

    def _zap(self, aim: Callable[[Frame, dict[str, int]], list[Zap]]) -> None:
        """Spells on the targets of ``aim`` before the first troop. Without a target the
        spells stay for the steps of the plan."""
        spells = army_spells(self._tapper.reference)
        try:
            zaps = aim(self._sight().frame, spells)
        except (InputError, VisionError) as exc:
            log.warning(format_event("attack_zap_none", why=" ".join(str(exc).split())))
            return
        zaps = [zap for zap in zaps if zap.unit in spells and self._on_map(zap)]
        log.info(format_event("attack_zap", targets=len({zap.point for zap in zaps})))
        points = list(dict.fromkeys(zap.point for zap in zaps))
        first = len(self._layout.battle.spells) + 1
        self._tapper.aimed = tuple(points)
        self._zaps = [
            (zap.unit, number)
            for number, point in enumerate(points, start=first)
            for zap in zaps
            if zap.point == point
            for _ in range(zap.count)
        ]

    def _drop_zaps(self) -> None:
        """When one cannot be dropped, the others of its target stay too: that building would
        not fall. The clock of the plan still starts with the first troop."""
        if self._zaps is None:
            return
        while self._zaps:
            unit, number = self._zaps[0]
            self._gave_up = ""
            if self._put_one(unit, number, True):
                del self._zaps[0]
            elif not self._zap_again():
                self._zaps = [zap for zap in self._zaps if zap[1] != number]
        self._zaps = None
        self._started, self._paused = None, 0.0

    def _on_map(self, zap: Zap) -> bool:
        battle = self._layout.battle
        try:
            check_map_point(zap.point, self._layout.size, battle.map, battle.hud)
        except InputError as exc:
            log.info(format_event("attack_zap_left_out", why=" ".join(str(exc).split())))
            return False
        return True

    # -- going on after the plan was given up --------------------------------------------

    def _catch_up(self) -> None:
        """Before the battle goes on: what the last taps did, and a new start for what was
        given up (blocked points and sides only while no troop is out)."""
        extra = 0 if self._unit is None else self._uncounted(self._unit)
        if self._unit is not None and extra:
            self._count(self._unit, extra)
            self._took_out(self._unit, extra)
        self._forgiven = len(self.report.wasted)
        if self._started is None or not self.report.deployed:
            self._edges[:] = self._first_edges
            self._blocked.clear()
            self._strikes.clear()
            self._steps = self._steps or list(self._all_steps)
        left = 0 if self._steps is None else len(self._steps)
        log.info(format_event("attack_goes_on", steps=left, unit=self._unit, found=extra))

    def _took_out(self, unit: str, extra: int) -> None:
        """``extra`` of ``unit`` are out that were not counted: the plan leaves them out."""
        if self._zaps is not None:
            for _ in range(extra):
                at = next((n for n, zap in enumerate(self._zaps) if zap[0] == unit), None)
                if at is None:
                    return
                del self._zaps[at]
            return
        if self._steps and self._steps[0].unit == unit and self._points_left is not None:
            del self._points_left[:extra]
        if self._started is None:
            self._started = self._tapper.map_tap_at
            self.report.side = self.report.side or (self._edges[0] if self._edges else "")

    def _uncounted(self, unit: str) -> int:
        """How many of ``unit`` left the bar beyond those of the report. A tap gets the time it
        takes to show; two reads, and the smaller number: one too few is only put down now."""
        late = self._tapper.map_tap_at + self._timing.effect_timeout_s - self._clock()
        if self._tapper.committed and late > 0:
            self._sleep(late)
        gone = min(self._gone(unit) for _ in range(2))
        return max(0, gone - self.report.deployed.get(unit, 0))

    def _gone(self, unit: str) -> int:
        reference = self._tapper.reference
        before = None if reference is None else reference.slot(unit)
        now = self._slot(unit)
        if before is None or now is None:
            return 0
        if _used(now):
            return before.count or 1
        if before.count is None or now.count is None:
            return 0
        return max(0, before.count - now.count)
