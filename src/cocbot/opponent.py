"""Which enemy village is attacked: enough loot and, by ``[opponent]``, one we can beat.

``Choice`` is the decision of one search (``scout.Decision``). A village with too little
loot is skipped without a closer look. The others are zoomed out and judged
(``enemy_strength``):

* a GOOD one is attacked; with ``avoid_loaded_eagle`` one whose eagle artillery is loaded
  counts as MIDDLE (23./24.12.: 7 of 10 gave three stars, all 18 with an unloaded one did);
* a MIDDLE one only when ``good_first`` villages were seen without a good one, or at once
  when it offers ``rich_loot``;
* a MIDDLE one before that only when the search cannot go on (``last_resort``: no "next" is
  left or it is too late for one);
* a BAD one never in mode "use" (0 of 16 gave three stars): the search then ends without an
  attack.

A village that would be skipped for its loot while its gold or elixir was not read is zoomed
out and read once more (``loot_again``): the digits stand on another ground then.

Skipping costs the search fee, nothing else. A judgement that fails or takes longer than
``JUDGE_LIMIT_S`` makes a village MIDDLE: the countdown of a village is 30 s, and "next" is
tapped in its first 20 only. In mode "shadow" the judgement is logged and only the loot
counts. The only input sent here is the mouse wheel over the map.
"""

import logging
import time
from collections.abc import Callable

from cocbot.attack_layout import (
    ZOOM_OUT_NOTCHES,
    ZOOM_TEST_NOTCHES,
    AttackLayout,
    view_moved,
    view_signature,
    zoom_point,
)
from cocbot.config import Config
from cocbot.device import Device, sends_input
from cocbot.enemy_aim import limited
from cocbot.enemy_buildings import load_enemy_templates
from cocbot.enemy_gaps import Watch, gap_watch
from cocbot.enemy_map import load_sceneries, measure_enemy_map
from cocbot.enemy_strength import Judgement, Strength, judge, load_strength_looks
from cocbot.errors import BotError, SessionLocked
from cocbot.geometry import Frame, MapPoint
from cocbot.loot import Loot, LootLayout, confirm, differs, read_loot, value_text
from cocbot.opponent_config import OpponentConfig
from cocbot.scout import Decision
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.scout")

JUDGE_LIMIT_S = 5.0
# On 23.12. six notches were enough for 35 of 56 villages, ten for all of them.
TURNS = (ZOOM_OUT_NOTCHES, ZOOM_TEST_NOTCHES, ZOOM_TEST_NOTCHES)
# The view is at rest when two looks this far apart show the same, at the latest after
# VIEW_LIMIT_S; the first look waits for the wheel to work.
VIEW_FIRST_S = 1.0
VIEW_PAUSE_S = 0.4
VIEW_LIMIT_S = 4.0

# The zoomed out enemy village on screen, None when it cannot be shown.
View = Callable[[], Frame | None]
Judge = Callable[[Frame], Judgement | None]
# Another look at a village whose loot was not read: its view, if any, and what is known now.
Again = Callable[[Loot], tuple[Frame | None, Loot]]


def enough_loot(loot: Loot, least: int) -> bool:
    """A value that was not read counts as 0."""
    return (loot.gold or 0) + (loot.elixir or 0) >= least


def unsure(loot: Loot, least: int) -> bool:
    """Too little loot, but only because a value was not read."""
    return not enough_loot(loot, least) and (loot.gold is None or loot.elixir is None)


class Choice:
    """The decision of one search."""

    def __init__(
        self,
        cfg: OpponentConfig,
        min_loot: int,
        view: View,
        judge: Judge,
        gaps: Watch | None = None,
        again: Again | None = None,
    ) -> None:
        self._cfg = cfg
        self._again = again
        # What the second look read of the village on screen.
        self._read_again: Loot | None = None
        self._min_loot = min_loot
        self._view = view
        self._judge = judge
        # Told of an accepted village only: the time for "next" is not spent on it.
        self._gaps = gaps
        self.seen = 0
        self._bad = False

    def __call__(self, loot: Loot) -> bool:
        self.seen += 1
        self._bad = False
        self._read_again = None
        frame = None
        if self._again is not None and unsure(loot, self._min_loot):
            frame, loot = self._again(loot)
            self._read_again = loot
        if not enough_loot(loot, self._min_loot):
            return False
        if frame is None:
            frame = self._view()
        found = None if frame is None else self._judge(frame)
        strength = Strength.MIDDLE if found is None else found.strength
        self._bad = strength is Strength.BAD
        loaded = found is not None and found.eagle_unloaded is False
        if strength is Strength.GOOD and loaded and self._cfg.avoid_loaded_eagle:
            strength = Strength.MIDDLE
        fits = self._fits(strength, loot)
        log.info(
            format_event(
                "scout_strength",
                mode=self._cfg.mode,
                number=self.seen,
                strength=strength.value if found else "unknown",
                fits=fits,
                eagle_unloaded=_text(found and found.eagle_unloaded),
                weak_defenses=_text(found and found.weak_defenses),
                blue=found.blue if found else "-",
                known_town_hall=_text(found and found.known_town_hall),
            )
        )
        accepted = fits or self._cfg.mode != "use"
        if accepted and self._gaps is not None and frame is not None and found is not None:
            self._gaps(frame, found)
        return accepted

    def last_resort(self, loot: Loot) -> bool:
        """Whether a skipped village is attacked after all when no other one can follow."""
        return enough_loot(self._read_again or loot, self._min_loot) and not self._bad

    def _fits(self, strength: Strength, loot: Loot) -> bool:
        if strength is Strength.GOOD:
            return True
        if strength is Strength.BAD:
            return False
        rich = self._cfg.rich_loot
        return self.seen > self._cfg.good_first or (rich > 0 and enough_loot(loot, rich))


def _text(value: bool | None) -> object:
    return "unknown" if value is None else value


def zoomed_out_view(
    device: Device,
    classifier: ScreenClassifier,
    layout: AttackLayout,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> View:
    """Turns the wheel out over the map and waits until the view rests. An enemy village
    is zoomed out fully by that; the attack proves it again before the first troop."""
    point = MapPoint.of(zoom_point(layout))

    def look() -> Frame | None:
        frame = device.screenshot()
        return frame if classifier.classify(frame).screen is Screen.SCOUT else None

    def view() -> Frame | None:
        if not sends_input(device) or look() is None:
            return None
        for notches in TURNS:
            device.wheel(point, notches)
        started = clock()
        sleep(VIEW_FIRST_S)
        before = None
        while True:
            frame = look()
            if frame is None:
                return None
            now = view_signature(frame, layout.size)
            if before is not None and view_moved(before, now) is False:
                return frame
            if clock() - started >= VIEW_LIMIT_S:
                return None
            before = now
            sleep(VIEW_PAUSE_S)

    def guarded() -> Frame | None:
        try:
            return view()
        except SessionLocked:
            raise
        except BotError as exc:
            log.warning(format_event("scout_view_failed", error=" ".join(str(exc).split())))
            return None

    return guarded


def loot_again(
    device: Device,
    classifier: ScreenClassifier,
    layout: LootLayout,
    view: View,
    sleep: Callable[[float], None],
) -> Again:
    """Zooms out and reads what is missing. As before a value counts when two looks agree."""

    def look(loot: Loot) -> tuple[Frame | None, Loot]:
        first = view()
        if first is None:
            return None, loot
        sleep(VIEW_PAUSE_S)
        try:
            frame = device.screenshot()
            if classifier.classify(frame).screen is not Screen.SCOUT:
                return None, loot
            one, two = read_loot(first, layout), read_loot(frame, layout)
        except SessionLocked:
            raise
        except BotError as exc:
            log.warning(format_event("scout_view_failed", error=" ".join(str(exc).split())))
            return None, loot
        # A value that was known and is another one now: neither look is to be trusted.
        read = loot if differs(one, loot) or differs(two, loot) else confirm(one, two, loot)
        gold, elixir = value_text(read.gold), value_text(read.elixir)
        log.info(format_event("scout_loot_again", gold=gold, elixir=elixir))
        return frame, read

    return look


def enemy_judge() -> Judge:
    """Loads its pictures at once: a broken file ends the start, not a search."""
    sceneries, templates, looks = load_sceneries(), load_enemy_templates(), load_strength_looks()

    def find(frame: Frame) -> Judgement:
        return judge(frame, measure_enemy_map(frame, sceneries), templates, looks)

    return limited(find, JUDGE_LIMIT_S, "scout_judge")


# Makes the decision of one search on a device.
ChoiceMaker = Callable[[Device], Decision]


def choice_for(
    config: Config,
    layout: AttackLayout,
    classifier: ScreenClassifier,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    loot_layout: LootLayout | None = None,
) -> ChoiceMaker:
    """The decision by ``[attack] min_loot`` and ``[opponent]``. Without ``loot_layout`` there
    is no second look at a loot that was not read."""
    least = config.attack.min_loot

    def again_on(device: Device) -> Again | None:
        if loot_layout is None:
            return None
        view = zoomed_out_view(device, classifier, layout, sleep, clock)
        return loot_again(device, classifier, loot_layout, view, sleep)

    if config.opponent.mode == "off":
        if config.gaps.mode != "off":
            log.warning(format_event("gaps_idle", why="opponent_mode_is_off"))

        def by_loot(device: Device) -> Decision:
            again = again_on(device)
            return lambda loot: enough_loot(
                again(loot)[1] if again and unsure(loot, least) else loot, least
            )

        return by_loot
    judged, gaps = enemy_judge(), gap_watch(config.gaps)

    def make(device: Device) -> Decision:
        view = zoomed_out_view(device, classifier, layout, sleep, clock)
        return Choice(config.opponent, least, view, judged, gaps, again_on(device))

    return make
