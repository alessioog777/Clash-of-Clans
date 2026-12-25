"""A battle by the plan: read the troop bar, zoom out, deploy, spells, abilities.

``Battle.fight`` starts on the enemy village the scout routine accepted:

1. read the troop bar until two reads agree: the cards, by unit, of this battle;
   With troops in the clan castle the siege card is changed first (``attack_siege``);
2. zoom out as far as it goes (the edge of the map is not on screen before) and prove it:
   a notch in and the turn out must each move the view (the game takes the wheel), then
   test turns of two notches out follow until one does not move the view (it is at its
   limit), at most ``MAX_ZOOM_TESTS``. Without that proof nothing is deployed, and the
   view at rest after each turn goes to the ``dump`` callback for a later look;
3. carry out the plan (``config/attack_plan.toml``; of its plans the one that fits the
   troop bar, ``attack_plan.choose_plan``): select a card, put its units on named
   points at the edge of the map, drop spells on named points, use hero abilities. Every
   tap is checked: the count of the card must go down, the card must change. A point that
   does not take two taps in a row is blocked (the red zone of the enemy) and the next
   point, or before the first deployment the next edge, is used. A tap without effect is
   repeated only after a fresh look. A card is tapped where a fresh read of the bar
   finds it: the game may add a card during the battle, which moves the others
   (``troop_bar.with_known_units``).

Every input goes through ``AttackTapper``; this module never sees a coordinate. A reward
popup is waited out; every look goes to ``on_sight`` (``reward_choice``: it may tap a card).
``fight`` returns when the plan is done or the battle is over, raises ``PlanStopped`` when
it gives up; the way home (``attack_home``) follows either way.
"""

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from cocbot.attack_cards import army_spells, units_of
from cocbot.attack_cards import counted as _counted
from cocbot.attack_cards import readable as _readable
from cocbot.attack_cards import usable as _usable
from cocbot.attack_cards import used as _used
from cocbot.attack_cards import went_out as _went_out
from cocbot.attack_edge import EdgeFinder, EdgeOut
from cocbot.attack_layout import AttackLayout
from cocbot.attack_plan import Action, Step, choose_plan
from cocbot.attack_row import RowOut
from cocbot.attack_siege import SiegeOut
from cocbot.attack_spells import NEVER_LEFT, NO_TROOPS, SpellsOnTroops
from cocbot.attack_tap import AttackTapper, Outcome, Sight
from cocbot.attack_zap import Zap
from cocbot.attack_zoom import PlanStopped, ZoomOut
from cocbot.battle_layout import MAP_SCREENS, check_map_point
from cocbot.enemy_hall import side_by_hall
from cocbot.errors import InputError, VisionError
from cocbot.geometry import Frame
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.troop_bar import CardState, Slot, SlotKind, TroopBar, confirm_bar, name_doubles

log = logging.getLogger("cocbot.attack")

# Taps without effect after which the plan is given up.
MAX_WASTED = 20
# Blocked points of one edge after which, before the first deployment, the next edge is used.
EDGE_BLOCKED = 2
# How long the routine waits for a troop bar that two reads agree on, and after how long
# it stops waiting for a name for every card, in seconds.
BAR_TIMEOUT_S = 6.0
BAR_NAMES_S = 3.0
# Takes the frames of a failed zoom-out proof, by label; must not raise.
ZoomDump = Callable[[list[tuple[str, Frame]]], None]
# Takes the troop bar of the last look (``BAR_ROWS`` of the frame, full width) when a step
# ends because its card was not readable, with the unit as label; must not raise.
BarDump = Callable[[str, Frame], None]
BAR_ROWS = (600, 750)
# What to take out with spells before the first troop, from the zoomed out enemy village and
# the number of every spell in the troop bar.
Aim = Callable[[Frame, dict[str, int]], list[Zap]]
# A selected hero card that a read no longer finds gets one more read after this wait
# (the live run of the dragon plan lost the selected Archer Queen right after the tap).
HERO_REREAD_S = 1.0
_BATTLE = MAP_SCREENS | {Screen.REWARD_POPUP, Screen.UNKNOWN}


@dataclass
class Report:
    """What a battle did, as far as it was seen to take effect."""

    # Units whose deployment was seen to take effect, and how many.
    deployed: dict[str, int] = field(default_factory=dict)
    abilities: list[str] = field(default_factory=list)
    # Taps that showed no effect: "deploy pekka sw1".
    wasted: list[str] = field(default_factory=list)


class TooFewTroops(PlanStopped):
    """The troop bar shows fewer troop units than wanted: nothing is deployed."""


class _Over(Exception):
    """The battle is over (or was never there): nothing is left to do but go home."""


class Battle(ZoomOut, RowOut, EdgeOut, SiegeOut, SpellsOnTroops):
    def __init__(
        self,
        tapper: AttackTapper,
        layout: AttackLayout,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        min_troops: int = 0,
        dump: ZoomDump | None = None,
        bar_dump: BarDump | None = None,
        on_sight: Callable[[Sight], None] | None = None,
        aim: Aim | None = None,
        edge_finder: EdgeFinder | None = None,
        step_out: str = "off",
    ) -> None:
        self._tapper = tapper
        self._aim = aim
        self._edge_finder = edge_finder
        self._on_sight = on_sight or (lambda _sight: None)
        self._dump = dump
        self._bar_dump = bar_dump
        # The frame of the last lit enemy village.
        self._frame: Frame | None = None
        # The last frame of every view at rest while zooming out, by label (emptied
        # once the proof is done).
        self.rest_frames: list[tuple[str, Frame]] = []
        self._min_troops = min_troops
        self._layout = layout
        self._battle_layout = layout.battle
        self._init_step_out(step_out)
        self._timing = layout.plan.timing
        self._sleep = sleep
        self._clock = clock
        self._edges = list(layout.plan.edges)
        self._blocked: set[str] = set()
        self._strikes: dict[str, int] = {}
        # When the first deployment was seen, and for how long popups stopped the battle.
        self._started: float | None = None
        self._paused = 0.0
        # The signature of the view after the last wheel turn.
        self._view: np.ndarray | None = None
        self._sent = False
        self.report = Report()

    def fight(self) -> None:
        try:
            self._battle()
        except _Over:
            log.info(format_event("attack_battle_over"))

    # -- looking ---------------------------------------------------------------------

    def _sight(self) -> Sight:
        """A lit enemy village. Waits while a reward popup or something unknown covers it
        (bounded); raises ``_Over`` when another screen shows twice in a row.

        A reward popup stops the battle: the time from the first look that showed it to
        the first lit enemy village after it (the looks themselves and the frames in
        which it fades included) does not count for the steps of the plan."""
        deadline = self._clock() + self._timing.popup_timeout_s
        other = 0
        popup_at: float | None = None
        while True:
            sight = self._tapper.look()
            self._on_sight(sight)
            if sight.clear:
                if popup_at is not None:
                    self._paused += sight.at - popup_at
                self._frame = sight.frame
                return sight
            if sight.screen is Screen.REWARD_POPUP and popup_at is None:
                popup_at = sight.at
            self._waited(sight, deadline)
            other = other + 1 if sight.screen not in _BATTLE else 0
            if other >= 2:
                raise _Over
            self._sleep(self._timing.poll_interval_s)

    def _waited(self, sight: Sight, deadline: float) -> None:
        if self._clock() >= deadline:
            raise PlanStopped(
                f"no lit enemy village within {self._timing.popup_timeout_s:g} s "
                f"(screen: {sight.screen.value})"
            )

    def _try(self, action: Callable[[], Outcome]) -> Outcome:
        """One input of the tapper. Refused on a frame that is no lit enemy village: wait
        for one (see ``_sight``) and ask again; refused for another reason: give it the
        time a tap takes to show, then return the refusal."""
        deadline = self._clock() + self._timing.effect_timeout_s
        while True:
            outcome = action()
            if outcome.sent:
                return outcome
            if not outcome.sight.clear:
                self._sight()
                deadline = self._clock() + self._timing.effect_timeout_s
            elif self._clock() >= deadline:
                return outcome
            self._sleep(self._timing.poll_interval_s)

    def _slot(self, unit: str, *, recent: bool = False) -> Slot | None:
        """The card of ``unit`` on a fresh frame, with its count if it has one; within the
        time a tap takes to show, else the last one seen without a count, or None."""
        deadline = self._clock() + self._timing.effect_timeout_s
        partial: Slot | None = None
        # The look that saw the last tap take effect is still good for the next one.
        sight = self._tapper.recent() if recent else None
        while True:
            sight = sight or self._sight()
            slot = None if sight.bar is None else sight.bar.slot(unit)
            if slot is not None and slot.state is not None:
                if _counted(slot) or _used(slot):
                    return slot
                partial = slot
            if self._clock() >= deadline:
                return partial
            self._sleep(self._timing.poll_interval_s)
            sight = None

    def _card(self, unit: str, usable: Callable[[Slot], bool]) -> Slot | None:
        """``_slot``, once more when it finds no card of ``unit`` or one not ``usable``:
        the bar may just have changed, and a step must not give up on one read."""
        slot = self._slot(unit, recent=True)
        if slot is None or not usable(slot):
            slot = self._slot(unit)
        return slot

    def _until(self, unit: str, done: Callable[[Slot], bool]) -> bool:
        """Whether the card of ``unit`` shows ``done`` within the effect time-out."""
        deadline = self._clock() + self._timing.effect_timeout_s
        while True:
            self._sleep(self._timing.poll_interval_s)
            sight = self._sight()
            slot = None if sight.bar is None else sight.bar.slot(unit)
            if slot is not None and slot.state is not None and done(slot):
                return True
            if self._clock() >= deadline:
                return False

    # -- the battle ------------------------------------------------------------------

    def _battle(self) -> None:
        self._tapper.reference = self._reference()
        log.info(format_event("attack_bar", cards=len(self._tapper.reference.slots)))
        troops = sum(
            slot.count or 0 for slot in self._tapper.reference.slots if slot.kind is SlotKind.TROOP
        )
        if troops < self._min_troops:
            raise TooFewTroops(
                f"too few troops: the troop bar shows {troops}, at least "
                f"{self._min_troops} are wanted"
            )
        plan = choose_plan(self._layout.plan, units_of(self._tapper.reference))
        log.info(format_event("attack_plan_chosen", name=plan.name))
        self._change_siege(plan)
        self._zoom_out()
        self._late_blimp()
        units = units_of(self._tapper.reference)
        if plan.aim_spells and not plan.edge_chosen:  # fixed spell points belong to one side
            self._edges = side_by_hall(self._edges, self._sight().frame)
        self._aim_spells = plan.aim_spells
        self._move_edge_points(lambda: self._sight().frame)
        if self._aim is not None:
            self._zap(self._aim)
        for step in plan.steps:
            if step.action is Action.SPELLS_LEFT:
                self._wait_for(step)
                self._spells_left(step)
                continue
            if step.unit not in units:
                log.info(format_event("attack_step_skipped", unit=step.unit, why="not_in_bar"))
                continue
            self._wait_for(step)
            if step.action is Action.ABILITY:
                self._ability(step.unit)
            else:
                self._deploy(step)

    def _zap(self, aim: Aim) -> None:
        """Spells on the targets of ``aim`` before the first troop. Without a target the
        spells stay for the steps of the plan. When one cannot be dropped, the others of its
        target stay too: that building would not fall. The clock of the plan still starts
        with the first troop."""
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
        for number, point in enumerate(points, start=first):
            units = [zap.unit for zap in zaps if zap.point == point for _ in range(zap.count)]
            for unit in units:
                if not self._put_one(unit, number, True):
                    break
        self._started, self._paused = None, 0.0

    def _on_map(self, zap: Zap) -> bool:
        battle = self._layout.battle
        try:
            check_map_point(zap.point, self._layout.size, battle.map, battle.hud)
        except InputError as exc:
            log.info(format_event("attack_zap_left_out", why=" ".join(str(exc).split())))
            return False
        return True

    def _reference(self) -> TroopBar:
        """The untouched troop bar, as two reads in a row show it; a second card of a spell
        has a name of its own."""
        start = self._clock()
        previous: TroopBar | None = None
        while True:
            sight = self._sight()
            confirmed = confirm_bar(previous, sight.bar)
            previous = sight.bar
            if (
                confirmed is not None
                and confirmed.complete
                and all(slot.state is CardState.READY for slot in confirmed.slots)
                and len({slot.unit for slot in confirmed.slots if slot.unit}) > 0
            ):
                named = all(slot.unit is not None for slot in confirmed.slots)
                if named or self._clock() - start >= BAR_NAMES_S:
                    return name_doubles(confirmed)
            if self._clock() - start >= BAR_TIMEOUT_S:
                raise PlanStopped("the troop bar could not be read")
            self._sleep(self._timing.poll_interval_s)

    def _wait_for(self, step: Step) -> None:
        """Wait until ``step.at_s`` after the first deployment, popups not counted."""
        while (
            self._started is not None and self._clock() - self._started - self._paused < step.at_s
        ):
            self._sight()
            self._sleep(self._timing.poll_interval_s)

    def _select(self, unit: str) -> bool:
        tapper = self._tapper
        for _ in range(2):
            if not self._try(lambda: tapper.card(unit)).sent:
                return False
            if self._until(unit, lambda slot: slot.state is CardState.SELECTED):
                return True
            self._wasted(f"card {unit}")
        return False

    def _wasted(self, what: str) -> None:
        self.report.wasted.append(what)
        log.warning(format_event("attack_no_effect", tap=what.replace(" ", "_")))
        if len(self.report.wasted) >= MAX_WASTED:
            raise PlanStopped(f"{MAX_WASTED} taps showed no effect")

    def _target(self, number: int, spell: bool) -> tuple[str, int] | None:
        """The point to use for point ``number``: itself, or while it is blocked the
        nearest free point of the edge. None: nothing is left to try."""
        if spell:
            return None if f"spell{number}" in self._blocked else ("spell", number)
        while self._edges:
            edge = self._edges[0]
            points = self._layout.battle.deploy[edge].points
            wanted = points[number - 1]
            free = [n for n in range(1, len(points) + 1) if f"{edge}{n}" not in self._blocked]
            blocked = len(points) - len(free)
            free = self._preferred(edge, free)
            if free and (self._started is not None or blocked < EDGE_BLOCKED):
                return edge, min(
                    free,
                    key=lambda n: (
                        math.hypot(points[n - 1].x - wanted.x, points[n - 1].y - wanted.y),
                        n,
                    ),
                )
            if self._started is not None:
                return None
            self._edges.pop(0)
            if self._edges:
                verified = self._layout.battle.deploy[self._edges[0]].verified
                log.warning(
                    format_event("attack_next_edge", edge=self._edges[0], verified=verified)
                )
        raise PlanStopped("the game took no deploy point of any edge: nothing is deployed")

    def _deploy(self, step: Step) -> None:
        spell = step.action is Action.SPELL
        numbers = [number for number in step.points for _ in range(step.each)]
        while numbers:
            if not self._put_one(step.unit, numbers.pop(0), spell):
                return
            if not spell and len(numbers) > 1:
                numbers = numbers[self._row(step.unit, numbers) :]

    def _spells_left(self, step: Step) -> None:
        """Every spell card of the bar, one spell after the other on the points of the
        step in turn, until the card is used up (at most what it held at the start)."""
        reference = self._tapper.reference
        cards = [] if reference is None else reference.slots
        spells = [
            (slot.unit, slot.count or 1)
            for slot in cards
            if slot.kind is SlotKind.SPELL and slot.unit not in (None, *NEVER_LEFT)
        ]
        if not spells:
            log.info(format_event("attack_step_skipped", unit="spells_left", why="no_spell"))
        for unit, count in spells:
            for turn in range(count):
                if not self._put_one(unit, step.points[turn % len(step.points)], True):
                    break

    def _put_one(self, unit: str, number: int, spell: bool) -> bool:
        """Put one ``unit`` on point ``number``; False when the step cannot go on."""
        refused = 0
        tapped = False
        while True:
            slot = self._card(unit, _usable)
            if (slot is None or not _readable(slot)) and tapped and self._hero(unit):
                self._sleep(HERO_REREAD_S)
                slot = self._card(unit, _usable)
            if slot is None or not _readable(slot):
                # Only a card that shows it is used up ends a step with "nothing_left".
                log.info(format_event("attack_step_ended", unit=unit, why="not_readable"))
                self._dump_bar(unit)
                return False
            if _used(slot):
                log.info(format_event("attack_step_ended", unit=unit, why="nothing_left"))
                return False
            if slot.state is CardState.READY:
                if not self._select(unit):
                    log.warning(format_event("attack_step_ended", unit=unit, why="not_selected"))
                    return False
                tapped = True
                continue
            target = self._target(number, spell)
            if target is None:
                log.warning(format_event("attack_step_ended", unit=unit, why="points_blocked"))
                return False
            edge, point = target
            name = f"{edge}{point}"
            outcome = self._try(self._putter(unit, edge, point))
            if not outcome.sent:
                refused += 1
                if refused >= 3 or outcome.why == NO_TROOPS:
                    log.warning(format_event("attack_step_ended", unit=unit, why=outcome.why))
                    return False
                continue
            if self._until(unit, _went_out(slot.count)):
                self._strikes[name] = 0
                self._count(unit, 1)
                if not spell:
                    self._points_took([target])
                if self._started is None:
                    self._started = outcome.sight.at
                    log.info(format_event("attack_commit", edge=edge))
                return True
            self._strikes[name] = self._strikes.get(name, 0) + 1
            if self._strikes[name] >= 2:
                self._blocked.add(name)
                log.warning(format_event("attack_point_blocked", point=name))
            if not spell:
                self._points_refused([target])
            self._wasted(f"{'spell' if spell else 'deploy'} {unit} {name}")

    def _count(self, unit: str, units: int) -> None:
        self.report.deployed[unit] = self.report.deployed.get(unit, 0) + units

    def _hero(self, unit: str) -> bool:
        reference = self._tapper.reference
        card = None if reference is None else reference.slot(unit)
        return card is not None and card.kind is SlotKind.HERO

    def _dump_bar(self, unit: str) -> None:
        if self._bar_dump is not None and self._frame is not None:
            self._bar_dump(unit, self._frame[BAR_ROWS[0] : BAR_ROWS[1]].copy())

    def _putter(self, unit: str, edge: str, point: int) -> Callable[[], Outcome]:
        if edge == "spell":
            return lambda: self._drop_spell(unit, point)
        return lambda: self._tapper.deploy(unit, edge, point)

    def _ability(self, unit: str) -> None:
        tapper = self._tapper
        for _ in range(2):
            slot = self._card(unit, lambda now: now.state is CardState.DEPLOYED)
            if slot is None or slot.state is not CardState.DEPLOYED:
                log.info(format_event("attack_step_skipped", unit=unit, why="no_ability"))
                return
            if not self._try(lambda: tapper.ability(unit)).sent:
                return
            if self._until(unit, lambda now: now.state is CardState.SPENT):
                self.report.abilities.append(unit)
                return
            self._wasted(f"ability {unit}")
