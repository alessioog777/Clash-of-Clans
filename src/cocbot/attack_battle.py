"""A battle by the plan: read the troop bar, zoom out, deploy, spells, abilities.

``Battle.fight`` starts on the enemy village the scout routine accepted:

1. read the troop bar until two reads agree: the cards, by unit, of this battle;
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

from cocbot.attack_layout import (
    MAX_ZOOM_TESTS,
    ZOOM_IN_NOTCHES,
    ZOOM_OUT_NOTCHES,
    ZOOM_TEST_NOTCHES,
    AttackLayout,
    view_change,
    view_moved,
    view_signature,
)
from cocbot.attack_plan import Action, Step, choose_plan
from cocbot.attack_tap import AttackTapper, Outcome, Sight
from cocbot.battle_layout import MAP_SCREENS
from cocbot.geometry import Frame
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.troop_bar import COUNTED_KINDS, CardState, Slot, SlotKind, TroopBar, confirm_bar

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
_GONE = (CardState.EMPTY, CardState.DEPLOYED, CardState.SPENT)
_BATTLE = MAP_SCREENS | {Screen.REWARD_POPUP, Screen.UNKNOWN}


@dataclass
class Report:
    """What a battle did, as far as it was seen to take effect."""

    # Units whose deployment was seen to take effect, and how many.
    deployed: dict[str, int] = field(default_factory=dict)
    abilities: list[str] = field(default_factory=list)
    # Taps that showed no effect: "deploy pekka sw1".
    wasted: list[str] = field(default_factory=list)


class PlanStopped(Exception):
    """The plan was given up; the message says why."""


class TooFewTroops(PlanStopped):
    """The troop bar shows fewer troop units than wanted: nothing is deployed."""


class _Over(Exception):
    """The battle is over (or was never there): nothing is left to do but go home."""


class Battle:
    def __init__(
        self,
        tapper: AttackTapper,
        layout: AttackLayout,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        min_troops: int = 0,
        dump: ZoomDump | None = None,
        on_sight: Callable[[Sight], None] | None = None,
    ) -> None:
        self._tapper = tapper
        self._on_sight = on_sight or (lambda _sight: None)
        self._dump = dump
        # The last frame of every view at rest while zooming out, by label (emptied
        # once the proof is done).
        self.rest_frames: list[tuple[str, Frame]] = []
        self._min_troops = min_troops
        self._layout = layout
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

    def _slot(self, unit: str) -> Slot | None:
        """The card of ``unit`` on a fresh frame, with its count if it has one; within the
        time a tap takes to show, else the last one seen without a count, or None."""
        deadline = self._clock() + self._timing.effect_timeout_s
        partial: Slot | None = None
        while True:
            sight = self._sight()
            slot = None if sight.bar is None else sight.bar.slot(unit)
            if slot is not None and slot.state is not None:
                if _counted(slot) or _used(slot):
                    return slot
                partial = slot
            if self._clock() >= deadline:
                return partial
            self._sleep(self._timing.poll_interval_s)

    def _card(self, unit: str, usable: Callable[[Slot], bool]) -> Slot | None:
        """``_slot``, once more when it finds no card of ``unit`` or one not ``usable``:
        the bar may just have changed, and a step must not give up on one read."""
        slot = self._slot(unit)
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
        units = [slot.unit for slot in self._tapper.reference.slots if slot.unit is not None]
        log.info(format_event("attack_bar", cards=len(self._tapper.reference.slots)))
        troops = sum(
            slot.count or 0 for slot in self._tapper.reference.slots if slot.kind is SlotKind.TROOP
        )
        if troops < self._min_troops:
            raise TooFewTroops(
                f"too few troops: the troop bar shows {troops}, at least "
                f"{self._min_troops} are wanted"
            )
        plan = choose_plan(self._layout.plan, units)
        log.info(format_event("attack_plan_chosen", name=plan.name))
        self._zoom_out()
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

    def _reference(self) -> TroopBar:
        """The untouched troop bar, as two reads in a row show it."""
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
                    return confirmed
            if self._clock() - start >= BAR_TIMEOUT_S:
                raise PlanStopped("the troop bar could not be read")
            self._sleep(self._timing.poll_interval_s)

    def _rest(self, label: str) -> np.ndarray | None:
        """The signature of the view once three looks in a row show the same; its last
        frame is kept in ``rest_frames`` (the last three when it does not come to rest)."""
        deadline = self._clock() + self._timing.zoom_settle_s
        pause = max(self._timing.poll_interval_s, 0.4)
        views: list[np.ndarray | None] = []
        shots: list[Frame] = []
        while True:
            self._sleep(pause)
            shots = [*shots[-2:], self._sight().frame]
            views.append(view_signature(shots[-1], self._layout.size))
            if len(views) >= 3 and not any(
                view_moved(a, b) is not False
                for a, b in ((views[-3], views[-2]), (views[-2], views[-1]), (views[-3], views[-1]))
            ):
                self.rest_frames.append((label, shots[-1]))
                return views[-1]
            if self._clock() >= deadline:
                self.rest_frames.extend(
                    (f"{label}-moving{n}", shot) for n, shot in enumerate(shots)
                )
                raise PlanStopped("the view of the enemy village did not come to rest")

    def _compared(self, notches: int, before: np.ndarray | None, label: str) -> bool | None:
        """Turn the wheel, wait for the view to rest and log how much it changed: whether
        it moved; None also when no turn could be sent (``self._sent`` is False then)."""
        tapper = self._tapper
        self._sent = self._try(lambda: tapper.zoom(notches)).sent
        if not self._sent:
            return None
        self._view = self._rest(label)
        change = view_change(before, self._view)
        median, share = ("-", "-") if change is None else (f"{change[0]:.1f}", f"{change[1]:.2f}")
        moved = view_moved(before, self._view)
        fields = {"notches": notches, "median": median, "share": share, "moved": moved}
        log.info(format_event("attack_zoom_view", **fields))
        return moved

    def _turned(self, notches: int, before: np.ndarray | None) -> np.ndarray | None:
        """Turn the wheel and return the view at rest after it, which must differ from
        ``before``: posted input has been swallowed by the game, and a wheel that does
        nothing looks exactly like a view that cannot zoom out any further."""
        label = f"in{notches}" if notches > 0 else f"out{-notches}"
        moved = self._compared(notches, before, label)
        if not self._sent:
            raise PlanStopped("the mouse wheel could not be turned")
        if moved is not True:
            raise PlanStopped(
                f"a turn of the mouse wheel ({notches:+d}) did not move the view: "
                "nothing is deployed"
            )
        return self._view

    def _zoom_out(self) -> None:
        """Zoom out and prove it; the frames at rest go to ``dump`` when the proof fails."""
        self.rest_frames = []
        try:
            self._prove_zoomed_out()
        except PlanStopped:
            if self._dump is not None:
                self._dump(list(self.rest_frames))
            raise
        finally:
            # Full frames: not kept through the battle.
            self.rest_frames = []

    def _prove_zoomed_out(self) -> None:
        closer = self._turned(ZOOM_IN_NOTCHES, self._rest("start"))
        before = self._turned(ZOOM_OUT_NOTCHES, closer)
        for number in range(1, MAX_ZOOM_TESTS + 1):
            moved = self._compared(ZOOM_TEST_NOTCHES, before, f"test{number}")
            if not self._sent:
                break
            if moved is False:
                log.info(format_event("attack_zoomed_out", tests=number))
                return
            before = self._view
        raise PlanStopped("the enemy village is not known to be zoomed out: nothing is deployed")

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
        for number in step.points:
            for _ in range(step.each):
                if not self._put_one(step.unit, number, step.action is Action.SPELL):
                    return

    def _spells_left(self, step: Step) -> None:
        """Every spell card of the bar, one spell after the other on the points of the
        step in turn, until the card is used up (at most what it held at the start)."""
        reference = self._tapper.reference
        cards = [] if reference is None else reference.slots
        spells = [
            (slot.unit, slot.count or 1)
            for slot in cards
            if slot.kind is SlotKind.SPELL and slot.unit is not None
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
        while True:
            slot = self._card(unit, lambda now: not _used(now) and _counted(now))
            if slot is None or not (_used(slot) or _counted(slot)):
                # Only a card that shows it is used up ends a step with "nothing_left".
                log.info(format_event("attack_step_ended", unit=unit, why="not_readable"))
                return False
            if _used(slot):
                log.info(format_event("attack_step_ended", unit=unit, why="nothing_left"))
                return False
            if slot.state is CardState.READY:
                if not self._select(unit):
                    log.warning(format_event("attack_step_ended", unit=unit, why="not_selected"))
                    return False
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
                if refused >= 3:
                    log.warning(format_event("attack_step_ended", unit=unit, why=outcome.why))
                    return False
                continue
            if self._until(unit, _went_out(slot.count)):
                self._strikes[name] = 0
                self.report.deployed[unit] = self.report.deployed.get(unit, 0) + 1
                if self._started is None:
                    self._started = outcome.sight.at
                    log.info(format_event("attack_commit", edge=edge))
                return True
            self._strikes[name] = self._strikes.get(name, 0) + 1
            if self._strikes[name] >= 2:
                self._blocked.add(name)
                log.warning(format_event("attack_point_blocked", point=name))
            self._wasted(f"{'spell' if spell else 'deploy'} {unit} {name}")

    def _putter(self, unit: str, edge: str, point: int) -> Callable[[], Outcome]:
        if edge == "spell":
            return lambda: self._tapper.spell(unit, point)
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


def _used(slot: Slot) -> bool:
    """Whether ``slot`` shows that nothing is left of it: grey, deployed, spent, or "x0"."""
    return slot.state in _GONE or (slot.kind in COUNTED_KINDS and slot.count == 0)


def _counted(slot: Slot) -> bool:
    """Whether the count of ``slot`` is known, or its kind has none."""
    return slot.kind not in COUNTED_KINDS or slot.count is not None


def _went_out(before: int | None) -> Callable[[Slot], bool]:
    """Whether a card shows that one of its units left it: the count ``before`` is one
    lower, or the card has changed its form (used up, deployed)."""
    return lambda now: now.state in _GONE or (before is not None and now.count == before - 1)
