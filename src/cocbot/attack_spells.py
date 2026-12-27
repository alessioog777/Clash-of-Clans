"""A Rage, a Freeze or an Invisibility goes to where the own troops are, not to a fixed point
(``SpellsOnTroops``, mixed into ``Battle``); ``attack_troops`` finds them.

Only in a plan with ``aim_spells``, and never the spells of ``[zap]``, whose points are
buildings. Lightning and Earthquake keep the points of the plan in every one: they work
by falling on the same place.

While no troop is to be seen the spell goes to where the army was seen last, if that was at most
``KNOWN_S`` ago (``_known_place``): the battle goes on, so some of it may still live. But troops
under a spell of the same kind that still works are not looked for: when that place lies under one,
the army is probably still there, and the spell waits in the bar for ``spells_left``, which puts it
beside. Without any place it stays in the bar too: on a fixed point it would only hit an empty
town hall (25.12.). Two exceptions go to where the army should be by now (``_lane_place``): a
Totem, which helps most before the troops are hit (unhurt Dragons show no health bar), and
whatever ``spells_left`` still finds in the bar, as nothing comes after it.

From ``LATE_S`` after the first troop on, the army may be gone before the next look: the first
place seen counts. On a slow PC spells stayed in the bar because of three looks for each of them.
"""

import logging
import math
from collections.abc import Callable

import cv2

from cocbot.attack_layout import AttackLayout
from cocbot.attack_look import Sight
from cocbot.attack_report import Report
from cocbot.attack_tap import AttackTapper, Outcome
from cocbot.attack_troops import APART, AREA_X, AREA_Y, spell_point
from cocbot.battle_layout import check_map_point
from cocbot.errors import InputError
from cocbot.geometry import Point
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.attack")

# The spells that work on the own troops or on what those fight.
FOR_TROOPS = ("rage_spell", "freeze_spell", "invisibility_spell", "totem_spell")
# Without ``aim_spells`` it stays in the bar: on a fixed point it only shields what stands there.
NEVER_LEFT = ("invisibility_spell",)
# How far a spell leads along the way of the army, in leads of ``attack_troops``. Invisibility
# hides at once and only for some seconds; a Totem draws the fire ahead of the army.
LEADS = {"invisibility_spell": 0.0, "totem_spell": 2.5}
# Without troops in sight: from so many seconds after the first one the army moves so many
# pixels a second from its edge to the town hall and on to the middle of the map; a spell
# falls at least so far from the edge.
LANE_FROM_S, LANE_SPEED = 10.0, 5.0
LANE_LEAST = 40.0
# So long another spell of the same kind keeps away from the place of one that still works.
WORKS_S = 12.0
# Between the two looks that show what moves.
MOVE_S = 0.35
# With less of the army under it than this a spell waits for a better place: so many looks,
# this far apart. The last one counts.
ENOUGH = 700
LOOKS = 3
# Why such a spell was not sent.
NO_TROOPS = "no_troops"
LOOK_AGAIN_S = 0.8
# How long the place where the army was seen last is good for a spell.
KNOWN_S = 20.0
# From so many seconds after the first troop on no look for a better place (at 16:10 the last
# spell goes out after 46 s, the median of 847 battles).
LATE_S, LATE_LOOKS = 60.0, 2
# Shares of the way to the middle a point off the map is moved, the shortest that will do.
BACK = (0.0, 0.1, 0.2, 0.3, 0.4)
# The way of an army from the edge it was put down on.
AHEAD = {"sw": (0.8, -0.6), "se": (-0.8, -0.6), "nw": (0.8, 0.6), "ne": (-0.8, 0.6)}


class SpellsOnTroops:
    _tapper: AttackTapper
    _layout: AttackLayout
    _edges: list[str]
    _sleep: Callable[[float], None]
    _clock: Callable[[], float]
    _sight: Callable[[], Sight]
    _spells_out: tuple[tuple[str, Point, float], ...] = ()
    # Where the army was seen last, and when.
    _army_at: tuple[Point, float] | None = None
    # The looks for the last spell showed no troop.
    _unseen: bool = False
    _aim_spells: bool = False
    # The last step for spells is running: what finds no troops now would stay in the bar.
    _last_spells: bool = False
    _started: float | None
    _paused: float
    _early_at: float = float("-inf")
    report: Report

    def _drop_spell(self, unit: str, number: int) -> Outcome:
        """``number``: the point of the plan, or behind those one of ``AttackTapper.aimed``."""
        planned = number <= len(self._layout.battle.spells)
        if self._aim_spells and planned and unit.removesuffix("_clan") in FOR_TROOPS:
            return self._spell_on_troops(unit)
        return self._tapper.spell(unit, number)

    def _spell_on_troops(self, unit: str) -> Outcome:
        kind = unit.removesuffix("_clan")
        place = None
        late = self._started is not None and self._battle_s() >= LATE_S
        looks = LOOKS if not late else 1 if self._unseen else LATE_LOOKS
        for look in range(looks):
            if look:
                self._sleep(LOOK_AGAIN_S)
            seen, army = self._army_place(kind)
            # Nothing seen in this look: the place of an earlier one still counts.
            place = seen or place
            if army >= ENOUGH or (late and place is not None):
                break
        self._unseen = place is None
        if place is None and kind != "totem_spell":
            place = self._known_place(kind)
        if place is None and (kind == "totem_spell" or self._last_spells):
            place = self._lane_place()
        if place is None:
            return Outcome(False, self._sight(), NO_TROOPS)
        tapper = self._tapper
        kept = tapper.aimed
        tapper.aimed = (*kept, place)
        try:
            outcome = tapper.spell(unit, len(self._layout.battle.spells) + len(tapper.aimed))
        finally:
            tapper.aimed = kept
        if outcome.sent:
            self._spells_out = (*self._spells_out, (kind, place, self._clock()))
        return outcome

    def _battle_s(self) -> float:
        """Seconds since the first troop, popups not counted."""
        return self._clock() - (self._started or 0.0) - self._paused

    def _working(self, kind: str) -> list[Point]:
        """Where the spells of this kind lie that still work."""
        now = self._clock()
        return [p for unit, p, at in self._spells_out if unit == kind and now - at < WORKS_S]

    def _known_place(self, kind: str) -> Point | None:
        """Where the army was seen last. When a spell of this kind still works there, None: the
        army may be hidden under it. In the last step it is the next free place instead."""
        if self._army_at is None or self._clock() - self._army_at[1] > KNOWN_S:
            return None
        place, taken = self._army_at[0], self._working(kind)
        if any(_covers(spell, place) for spell in taken):
            if not self._last_spells:
                log.info(format_event("attack_spell_aim", status="covered", x=place.x, y=place.y))
                return None
            place = self._free_place(place, taken)
        log.info(format_event("attack_spell_aim", status="known", x=place.x, y=place.y))
        return place

    def _free_place(self, known: Point, taken: list[Point]) -> Point:
        """The first place without a working spell: on the way of the army from ``known``, then
        to its sides, then behind it. Without one the place whose spell ends first."""
        places = [known]
        way = AHEAD.get(self._edges[0]) if self._edges else None
        if way is not None:
            x = math.copysign(APART * AREA_X, way[0])
            y = math.copysign(APART * AREA_Y, way[1])
            for right, down in ((1, 1), (2, 2), (1, -1), (-1, 1), (-1, -1)):
                place = Point(round(known.x + right * x), round(known.y + down * y))
                if self._in_village(place):
                    places.append(place)
        # ``taken`` is in the order the spells went out: the last one on a place ends last.
        ends = [max((i for i, t in enumerate(taken) if _covers(t, p)), default=-1) for p in places]
        return places[ends.index(min(ends))]

    def _village(self) -> tuple[Point, int, int]:
        """The middle of the village and the half of its width and height."""
        left, right = self._layout.battle.inner_left, self._layout.battle.inner_right
        half = (right.x - left.x) // 2
        return Point((left.x + right.x) // 2, left.y), half, half * 3 // 4

    def _in_village(self, place: Point) -> bool:
        battle, (middle, half_x, half_y) = self._layout.battle, self._village()
        if abs(place.x - middle.x) / half_x + abs(place.y - middle.y) / half_y > 1:
            return False
        try:
            check_map_point(place, self._layout.size, battle.map, battle.hud)
        except InputError as exc:
            log.debug(format_event("attack_spell_aim", status="off_map", why=str(exc)))
            return False
        return True

    def _lane_place(self) -> Point | None:
        """On the way over the town hall to the middle, by the time since the first troop."""
        if self._started is None or not self._edges:
            return None
        battle, hall = self._layout.battle, self.report.hall
        start = battle.deploy[self._edges[0]].points[0]
        middle = self._village()[0]
        seconds = self._battle_s() - LANE_FROM_S
        to_go = max(seconds * LANE_SPEED, LANE_LEAST)
        place = start
        for goal in (middle,) if hall is None else (hall.at, middle):
            length = math.hypot(goal.x - place.x, goal.y - place.y)
            share = min(to_go / length, 1.0) if length else 1.0
            place = Point(
                round(place.x + (goal.x - place.x) * share),
                round(place.y + (goal.y - place.y) * share),
            )
            to_go -= length * share
            if to_go < 1:
                break
        try:
            check_map_point(place, self._layout.size, battle.map, battle.hud)
        except InputError as exc:
            log.info(format_event("attack_spell_aim", status="off_map", why=str(exc)))
            return None
        log.info(format_event("attack_spell_aim", status="lane", x=place.x, y=place.y))
        return place

    def _army_place(self, kind: str) -> tuple[Point | None, int]:
        battle, size = self._layout.battle, self._layout.size
        before, early_at = self._sight().frame, self._early_at
        self._sleep(MOVE_S)
        frame = self._sight().frame
        if self._early_at != early_at:
            # An ability went out in between (``attack_early``): too long to compare the two.
            before = frame
            self._sleep(MOVE_S)
            frame = self._sight().frame
        taken = self._working(kind)
        village = self._village()
        middle = village[0]
        lead = LEADS.get(kind, 1.0)
        way = AHEAD.get(self._edges[0]) if self._edges and lead else None
        ahead = None if way is None else (way[0] * lead, way[1] * lead)
        try:
            found = spell_point(frame, before, village, taken, ahead)
        except (cv2.error, ValueError) as exc:
            # A spell that stays in the bar is better than a battle that stops.
            log.warning(format_event("attack_spell_aim", status="error", why=str(exc)[:80]))
            return None, 0
        if found is None:
            log.info(format_event("attack_spell_aim", status="no_troops"))
            return None, 0
        place, amount = found
        # Troops at the lower edge fight behind the buttons: as close to them as the map goes.
        for back in BACK:
            nearer = Point(
                round(place.x + (middle.x - place.x) * back),
                round(place.y + (middle.y - place.y) * back),
            )
            try:
                check_map_point(nearer, size, battle.map, battle.hud)
            except InputError as exc:
                log.debug(format_event("attack_spell_aim", status="off_map", why=str(exc)))
                continue
            place = nearer
            break
        else:
            log.info(format_event("attack_spell_aim", status="off_map", x=place.x, y=place.y))
            return None, 0
        log.info(format_event("attack_spell_aim", x=place.x, y=place.y, army=amount))
        self._army_at = (place, self._clock())
        return place, amount


def _covers(spell: Point, place: Point) -> bool:
    """Whether a spell at ``place`` would lie on the one at ``spell``."""
    return math.hypot((place.x - spell.x) / AREA_X, (place.y - spell.y) / AREA_Y) < APART
