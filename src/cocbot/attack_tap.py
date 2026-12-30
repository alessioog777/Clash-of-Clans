"""The only path from the attack routine to the game: ``AttackTapper``.

Nothing here takes a coordinate from its caller. A caller names a target: a button, the
card of a unit, a numbered deploy point of an edge, a numbered spell point, the hero whose
ability is used, the close button of a popup, the zoom. The tapper looks itself (a fresh
frame, classified; for a card or a point of the map the last look counts while it is new,
``attack_look``), looks again right before sending, and sends only when

* both frames show a screen the target exists on, and the second one no window over it
  (``OVERLAYS``: the anchors of a screen stay visible under a dialog);
* for everything on an enemy village, both frames are lit (``dimming.is_dimmed`` is
  False: a reward popup dims the frame, and templates do not notice) and both reads of
  the troop bar agree on the card in question. Reading the bar takes over 100 ms, so
  one more frame is taken after it and checked for screen, windows and brightness (a
  few milliseconds) immediately before the input is sent;
* the point passes the rules of ``battle_layout`` and ``attack_layout`` once more;
* the budget of the run for that kind of target is not used up, and the same target was
  not tapped within the limiter's interval.

The speed button of a running battle (``battle_speed``) is found by the tapper itself, in
both frames, and tapped at its centre only when both show the same look at one place.

The one swipe is ``attack_drag.Drags.unstick``, only in a battle that counts.

After the first tap on the map the free "end battle" button is locked unless the troop
bar is read, twice, exactly as it was before: untouched.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from cocbot.attack_drag import Drags
from cocbot.attack_event import without_locked_event
from cocbot.attack_layout import (
    BUDGETS,
    SIEGE_OUTSIDE,
    ZOOM_NOTCHES,
    AttackLayout,
    card_point,
    check_popup_close,
    check_rate_never,
    check_siege_pick,
    check_siege_swap,
    check_try_again,
    zoom_point,
)
from cocbot.attack_look import OVERLAYS, BarReader, Sight
from cocbot.battle_layout import (
    MAP_SCREENS,
    check_button,
    check_deploy_point,
    check_map_point,
    check_moved_point,
    check_speed_point,
)
from cocbot.battle_speed import SPEED_SCREENS, UNKNOWN, SpeedSeen, find_speed, green_button
from cocbot.device import Device, sends_input
from cocbot.dimming import is_dimmed
from cocbot.errors import AttackError, InputError, ScoutError
from cocbot.geometry import Frame, MapPoint, Point, Region, Size
from cocbot.handlers import TapLimiter
from cocbot.reward_cards import Card, check_reward_point
from cocbot.scout_layout import check_button as check_scout_button
from cocbot.siege_look import BANNER, OUTSIDE, find_arrows, find_choices
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.troop_bar import (
    COUNTED_KINDS,
    CardState,
    Slot,
    SlotKind,
    TroopBar,
)
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.attack")

# Minimum time between two taps on the same button after a battle, in seconds.
BUTTON_INTERVAL_S = 2.0
FREE_END_SCREENS = frozenset({Screen.SCOUT, Screen.BATTLE})
# After a tap on the map the troop bar is believed to be untouched only when it still
# reads so this many seconds later (a count changes up to 0.7 s after the tap).
FREE_END_WAIT_S = 3.0
RewardPick = Callable[[Frame], Card | None]
_REWARD = frozenset({Screen.REWARD_POPUP})


@dataclass(frozen=True)
class TapRecord:
    kind: str
    target: str
    point: Point
    screen: Screen
    at: float


@dataclass(frozen=True)
class Outcome:
    sent: bool
    sight: Sight
    # Why nothing was sent ("" when it was).
    why: str = ""


def untouched(bar: TroopBar | None, reference: TroopBar | None) -> bool:
    """Whether ``bar`` shows every card of ``reference`` as it was: nothing is deployed."""
    if bar is None or reference is None:
        return False
    bar, reference = without_locked_event(bar), without_locked_event(reference)
    if len(bar.slots) != len(reference.slots):
        return False
    return all(
        now.state in (CardState.READY, CardState.SELECTED)
        and now.unit == old.unit
        and now.count == old.count
        for now, old in zip(bar.slots, reference.slots, strict=True)
    )


class AttackTapper(Drags):
    """One instance per run; ``taps`` is everything it sent, in order."""

    def __init__(
        self,
        device: Device,
        classifier: ScreenClassifier,
        layout: AttackLayout,
        read_bar: BarReader,
        clock: Callable[[], float],
        tap_min_interval_s: float,
        *,
        counted: bool = False,
        by_button: bool = False,
    ) -> None:
        super().__init__(device, classifier, read_bar, clock, by_button=by_button)
        self._layout = layout
        # A battle of a tournament: leaving it is never free.
        self._counted = counted
        self._limiter = TapLimiter(tap_min_interval_s)
        self._buttons = TapLimiter(BUTTON_INTERVAL_S)
        self._used: dict[str, int] = {}
        self.taps: list[TapRecord] = []
        # Further spell points, of this battle only (``attack_zap``).
        self.aimed: tuple[Point, ...] = ()
        # Used instead of the deploy points of these names, in this battle only; checked
        # against the measured map by ``enemy_edge``.
        self.moved: Mapping[tuple[str, int], Point] = {}
        # True from the first tap on the map on: a troop may be out.
        self.committed = False
        self.map_tap_at = 0.0
        self._speed = TapLimiter(layout.battle.speed.min_interval_s)
        # Where the speed button was last found by its picture.
        self._speed_rect: Region | None = None

    # -- sending ---------------------------------------------------------------------

    def _send(
        self,
        kind: str,
        target: str,
        point: Point,
        sight: Sight,
        limiter: TapLimiter,
        key: str | None = None,
    ) -> Outcome:
        if self._used.get(kind, 0) >= BUDGETS[kind]:
            raise AttackError(f"the budget of this run for {kind!r} ({BUDGETS[kind]}) is used up")
        now = self._clock()
        if not limiter.allow(key or f"{kind}:{target}", now):
            return Outcome(False, sight, "too soon after the last tap on it")
        self._used[kind] = self._used.get(kind, 0) + 1
        self.forget()
        if kind in ("deploy", "spell"):
            self.committed, self.map_tap_at = True, now
        if kind in ("deploy", "spell", "zoom"):
            point = MapPoint.of(point)
        if kind == "zoom":
            self._device.wheel(point, int(target))
        else:
            self._device.tap(point)
        self.taps.append(TapRecord(kind, target, point, sight.screen, now))
        event = "attack_tap" if sends_input(self._device) else "attack_would_tap"
        log.info(
            format_event(
                event, kind=kind, target=target, x=point.x, y=point.y, screen=sight.screen.value
            )
        )
        return Outcome(True, sight)

    def _withheld(self, kind: str, target: str, sight: Sight) -> Outcome:
        log.info(
            format_event("attack_tap_withheld", kind=kind, target=target, screen=sight.screen.value)
        )
        return Outcome(False, sight, "the screen changed before the tap")

    # -- buttons after a battle ------------------------------------------------------

    def button(self, name: str) -> Outcome:
        """Tap a button of the battle layout while its one screen is shown."""
        button = self._layout.battle.buttons.get(name)
        if button is None:
            raise AttackError(f"the attack routine has no button {name!r}")
        try:
            check_button(button, self._layout.size)
        except InputError as exc:
            raise AttackError(str(exc)) from exc
        sight = self.look()
        if sight.screen is not button.screen:
            return Outcome(False, sight, f"the screen is {sight.screen.value}")
        if not self._again(frozenset({button.screen}), lit=False)[0]:
            return self._withheld(name, name, sight)
        return self._send(name, name, button.tap, sight, self._buttons)

    def popup_close(self) -> Outcome:
        """Tap the close button of a news popup where the classifier found it."""
        return self._found("popup_close", "x", Screen.POPUP, check_popup_close)

    def rate_never(self) -> Outcome:
        """Answer the wish for a rating with "NEVER", where the classifier found it."""
        return self._found("rate_never", "never", Screen.RATE_DIALOG, check_rate_never)

    def try_again(self) -> Outcome:
        """Tap the one button of "Connection lost"; the game then loads the village."""
        return self._found("try_again", "again", Screen.CONNECTION_LOST, check_try_again)

    def _found(
        self, kind: str, target: str, screen: Screen, check: Callable[[Point, Size], None]
    ) -> Outcome:
        sight = self.look()
        point = sight.seen.tap
        if sight.screen is not screen or point is None:
            return Outcome(False, sight, f"the screen is {sight.screen.value}")
        check(point, self._layout.size)
        if not self._again(frozenset({screen}), lit=False)[0]:
            return self._withheld(kind, target, sight)
        return self._send(kind, target, point, sight, self._buttons)

    def end_battle(self) -> Outcome:
        """Tap "end battle" while that is free: nothing deployed, and no battle that counts."""
        if self._counted:
            return Outcome(False, self.look(), "a battle that counts is never ended")
        button = self._layout.end_battle
        try:
            check_scout_button(button, self._layout.scout_forbidden, self._layout.size)
        except ScoutError as exc:
            raise AttackError(str(exc)) from exc
        sight = self.look()
        if sight.screen not in FREE_END_SCREENS or sight.dimmed is not False:
            return Outcome(False, sight, f"the screen is {sight.screen.value}")
        if self.committed and (
            sight.at - self.map_tap_at < FREE_END_WAIT_S or not untouched(sight.bar, self.reference)
        ):
            return Outcome(False, sight, "a troop may be deployed: ending is not free")
        same, bar = self._again(FREE_END_SCREENS, lit=True)
        if not same or (self.committed and not untouched(bar, self.reference)):
            return self._withheld("end_battle", "end_battle", sight)
        return self._send("end_battle", "end_battle", button.tap, sight, self._buttons)

    def begin_anew(self) -> None:
        """A counted battle goes on after its plan was given up: with new budgets."""
        self._used.clear()

    def reward(self, pick: RewardPick) -> Outcome:
        """Tap the card of a reward popup that ``pick`` chooses, when a second frame, still
        the popup, has the same card chosen at the same place."""
        sight = self.look()
        card = pick(sight.frame) if sight.screen is Screen.REWARD_POPUP else None
        if card is None:
            return Outcome(False, sight, f"no card to choose on {sight.screen.value}")
        check_reward_point(card.point, self._layout.size)
        frame = self._device.screenshot()
        again = pick(frame) if self._holds(frame, _REWARD, False) else None
        if again is None or again.name != card.name or again.point != card.point:
            return self._withheld("reward", card.name, sight)
        return self._send("reward", card.name, card.point, sight, self._buttons)

    # -- the enemy village -----------------------------------------------------------

    def zoom(self, notches: int) -> Outcome:
        """Turn the wheel over the middle of the map, before anything is deployed."""
        if notches not in ZOOM_NOTCHES:
            raise AttackError(f"the attack routine has no wheel turn of {notches!r} notches")
        point = zoom_point(self._layout)
        sight = self.look()
        if not sight.clear or self.committed:
            return Outcome(False, sight, "no lit enemy village before the first deployment")
        if not self._again(MAP_SCREENS, lit=True)[0]:
            return self._withheld("zoom", str(notches), sight)
        return self._send("zoom", str(notches), point, sight, self._limiter)

    def _card_tap(self, kind: str, unit: str, ready: Callable[[Slot], str]) -> Outcome:
        """Tap the card of ``unit`` when ``ready`` (a reason not to, or "") allows it on
        two reads in a row."""
        sight = self.first_look()
        if not sight.clear:
            return Outcome(False, sight, "no lit enemy village")
        slot = self._slot(sight.bar, unit)
        why = "the card is not readable" if slot is None else ready(slot)
        if slot is None or why:
            return Outcome(False, sight, why)
        point = card_point(self._layout, slot.rect)
        same, bar = self._again(MAP_SCREENS, lit=True)
        if not same or not self._same(slot, self._slot(bar, unit)):
            return self._withheld(kind, unit, sight)
        return self._send(kind, unit, point, sight, self._limiter)

    def _slot(self, bar: TroopBar | None, unit: str) -> Slot | None:
        if bar is None or self.reference is None or self.reference.slot(unit) is None:
            return None
        return bar.slot(unit)

    @staticmethod
    def _same(first: Slot, second: Slot | None) -> bool:
        return (
            second is not None
            and second.state is first.state
            and second.count == first.count
            and abs(second.rect.x - first.rect.x) <= 2
        )

    def card(self, unit: str) -> Outcome:
        """Select the untouched card of ``unit``."""

        def ready(slot: Slot) -> str:
            if slot.state is not CardState.READY:
                return "the card is not untouched"
            if slot.kind in COUNTED_KINDS and not slot.count:
                return "nothing is left of it"
            return ""

        return self._card_tap("card", unit, ready)

    def ability(self, unit: str) -> Outcome:
        """Tap the card of a deployed hero: its ability."""

        def ready(slot: Slot) -> str:
            if slot.kind is not SlotKind.HERO or slot.state is not CardState.DEPLOYED:
                return "no deployed hero with an unused ability"
            return ""

        return self._card_tap("ability", unit, ready)

    def _selected(self, bar: TroopBar | None, unit: str, spell: bool) -> Slot | None:
        """The card of ``unit`` if it, and no other card, is selected and can be put down."""
        slot = self._slot(bar, unit)
        if slot is None or bar is None or slot.state is not CardState.SELECTED:
            return None
        if sum(1 for other in bar.slots if other.state is CardState.SELECTED) != 1:
            return None
        if (slot.kind is SlotKind.SPELL) is not spell:
            return None
        if slot.kind in COUNTED_KINDS and not slot.count:
            return None
        return slot

    def _put_more(self, unit: str, target: str, point: Point) -> Outcome:
        """The next one of a row of the same troop (``Battle._row``): the counts of the
        ones before may still be coming in, so the reads need not agree on the count. The
        card must be the one selected card with something left, on frames as for any tap."""
        self.forget()
        same, bar = self._again(MAP_SCREENS, lit=True)
        sight = self._last
        assert sight is not None
        if not same or self._selected(bar, unit, False) is None:
            return self._withheld("deploy", target, sight)
        return self._send("deploy", target, point, sight, self._limiter)

    def _put(self, kind: str, unit: str, target: str, point: Point) -> Outcome:
        sight = self.first_look()
        if not sight.clear:
            return Outcome(False, sight, "no lit enemy village")
        slot = self._selected(sight.bar, unit, kind == "spell")
        if slot is None:
            return Outcome(False, sight, "the card is not the one selected card")
        same, bar = self._again(MAP_SCREENS, lit=True)
        if not same or not self._same(slot, self._selected(bar, unit, kind == "spell")):
            return self._withheld(kind, target, sight)
        return self._send(kind, target, point, sight, self._limiter)

    def deploy(self, unit: str, edge: str, number: int, *, more: bool = False) -> Outcome:
        """Put the selected troop, hero or siege machine on point ``number`` of ``edge``;
        ``more``: right after another one of the same troop (``_put_more``)."""
        battle = self._layout.battle
        side = battle.deploy.get(edge)
        if side is None or type(number) is not int or not 1 <= number <= len(side.points):
            raise AttackError(f"the attack routine has no deploy point {edge!r} {number!r}")
        moved = self.moved.get((edge, number))
        point = moved or side.points[number - 1]
        try:
            if moved is None:
                check_deploy_point(point, edge, self._layout.size, battle.map, battle.hud)
            else:
                check_moved_point(point, edge, number, battle)
        except InputError as exc:
            raise AttackError(str(exc)) from exc
        if more and self.committed and self._last is not None:
            return self._put_more(unit, f"{edge}{number}", point)
        return self._put("deploy", unit, f"{edge}{number}", point)

    def spell(self, unit: str, number: int) -> Outcome:
        """Drop the selected spell on spell point ``number``: those of the layout, then
        ``aimed``."""
        battle = self._layout.battle
        points = battle.spells + self.aimed
        if type(number) is not int or not 1 <= number <= len(points):
            raise AttackError(f"the attack routine has no spell point {number!r}")
        point = points[number - 1]
        try:
            check_map_point(point, self._layout.size, battle.map, battle.hud)
        except InputError as exc:
            raise AttackError(str(exc)) from exc
        return self._put("spell", unit, f"spell{number}", point)

    # -- the siege card of a filled clan castle ------------------------------------------

    def siege_choices(self, frame: Frame) -> Mapping[str, Point] | None:
        """The choices of the open window "Change Troops"; None when it is not open."""
        looks = self._layout.siege
        return None if looks is None else find_choices(frame, self._layout.bar.icons, looks)

    def siege_swap(self, unit: str = BANNER) -> Outcome:
        """Tap the green button on the siege card, which shows ``unit``: it opens that window."""
        looks = self._layout.siege
        sight = self.first_look()
        slot = self._slot(sight.bar, unit)
        if looks is None or not sight.clear or slot is None or self.committed:
            return Outcome(False, sight, f"no {unit} on the siege card before a deployment")
        if self.by_button and is_dimmed(sight.frame) is None:
            # The window behind it is known by the dimmed counters: it could not be closed.
            return Outcome(False, sight, "no counters to know the window by")
        point = find_arrows(sight.frame, slot.rect, looks)
        if slot.state not in (CardState.READY, CardState.SELECTED) or point is None:
            return Outcome(False, sight, "the siege card has no green button")
        check_siege_swap(point, slot.rect, self._layout.size)
        same, bar = self._again(MAP_SCREENS, lit=True)
        second = self._slot(bar, unit)
        if not same or second is None or not self._same(slot, second):
            return self._withheld("siege_swap", unit, sight)
        if self._second is None or find_arrows(self._second, second.rect, looks) != point:
            return self._withheld("siege_swap", unit, sight)
        return self._send("siege_swap", unit, point, sight, self._limiter)

    def _siege_point(self, frame: Frame, unit: str) -> Point | None:
        if unit == OUTSIDE:
            return SIEGE_OUTSIDE.get(self._layout.size) if is_dimmed(frame) is True else None
        return (self.siege_choices(frame) or {}).get(unit)

    def siege_pick(self, unit: str) -> Outcome:
        """Tap the card of ``unit`` in the open window: two frames in a row show it, dimmed all
        around, with that card at one place and nothing else over it. ``OUTSIDE`` needs only the
        two dimmed frames."""
        sight = self.look()
        point = self._siege_point(sight.frame, unit)
        if point is None or sight.screen not in MAP_SCREENS | {Screen.UNKNOWN}:
            return Outcome(False, sight, f"no window with {unit} to choose")
        check_siege_pick(point, self._layout.size)
        frame = self._device.screenshot()
        if self._siege_point(frame, unit) != point or self._classifier.shows(frame, OVERLAYS):
            return self._withheld("siege_pick", unit, sight)
        return self._send("siege_pick", unit, point, sight, self._limiter)

    # -- the speed button of a running battle ------------------------------------------

    def speed_look(self, frame: Frame) -> SpeedSeen:
        """What the speed button region of ``frame`` shows (see ``battle_speed``)."""
        looks = self._layout.speed
        if looks is None:
            return SpeedSeen(None)
        seen = find_speed(frame, self._layout.battle.speed.region, looks)
        if seen.look is not None:
            self._speed_rect = seen.rect
            return seen
        if self._speed_rect is not None and green_button(frame, self._speed_rect):
            return SpeedSeen(UNKNOWN, self._speed_rect)
        return seen

    def speed(self, looks: frozenset[str]) -> Outcome:
        """Tap the speed button at its centre while it shows one of ``looks``, on a lit
        running battle with troops out."""
        settings = self._layout.battle.speed
        sight = self.look()
        if not settings.enabled or self._layout.speed is None:
            return Outcome(False, sight, "the speed button is not tapped")
        if sight.screen not in SPEED_SCREENS or sight.dimmed is not False or not self.committed:
            return Outcome(False, sight, "no lit running battle")
        seen = self.speed_look(sight.frame)
        point = seen.center
        if seen.look not in looks or point is None:
            return Outcome(False, sight, f"the speed button shows {seen.look or 'nothing'}")
        try:
            check_speed_point(point, settings.region, self._layout.size)
        except InputError as exc:
            raise AttackError(str(exc)) from exc
        frame = self._device.screenshot()
        again = self.speed_look(frame) if self._holds(frame, SPEED_SCREENS, True) else None
        if again is None or again.look != seen.look or again.center != point:
            return self._withheld("speed", seen.look, sight)
        return self._send("speed", seen.look, point, sight, self._speed, key="speed")
