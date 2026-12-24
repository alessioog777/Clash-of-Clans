"""A small model of the game for the scout tests: a ``Device`` whose frames follow its taps.

The model knows the same five buttons as the scout layout. A tap on a button of the screen
that is shown moves the game on; time passes on a ``FakeClock``. Every tap on an enemy
village that is not on one of its two buttons is recorded in ``map_taps``: the tests
assert that this list stays empty.
"""

import hashlib
from collections.abc import Callable, Collection, Mapping, Sequence
from functools import cache

import frames
import numpy as np
from fakes import FakeClock

from cocbot.errors import BotError
from cocbot.geometry import Frame, Point, Region
from cocbot.scout_layout import contains
from cocbot.state import Screen
from cocbot.vision import Classification, ScreenClassifier

# No walk of the tests looks at the screen this often: a wait without its time-out fails
# instead of running forever.
MAX_SCREENSHOTS = 20000

RECTS = {
    "attack": Region(18, 625, 112, 112),
    "find_match": Region(45, 487, 253, 79),
    "start_search": Region(915, 594, 204, 43),
    "next": Region(1012, 528, 178, 85),
    "end_battle": Region(16, 570, 129, 43),
}
# Which buttons exist in which state of the model.
BUTTONS = {
    "village": ("attack",),
    "attack_menu": ("find_match",),
    "army_window": ("start_search",),
    "scout": ("next", "end_battle"),
    "battle": ("end_battle",),
}


def frame_key(frame: Frame) -> bytes:
    """Digest of every pixel (SHA-256 is hardware-accelerated: about four times faster
    than BLAKE2b on a full frame)."""
    return hashlib.sha256(np.ascontiguousarray(frame).data).digest()


def shown(frame: Frame) -> Frame:
    """A read-only view of a cached frame. Copying a whole frame for every look was a
    large part of the walks' run time; a view costs nothing and the code under test
    cannot change it (an attempt raises).
    """
    view = frame.view()
    view.flags.writeable = False
    return view


class CachedClassifier:
    """The shipped classifier with a memory: the model shows the same few frames again
    and again, and a walk looks at the screen hundreds of times.
    """

    def __init__(self, inner: ScreenClassifier) -> None:
        self._inner = inner
        self._seen: dict[bytes, Classification] = {}
        self._shown: dict[tuple[bytes, frozenset[Screen]], bool] = {}
        self.has_definitions = inner.has_definitions

    def defines(self, screen: Screen) -> bool:
        return self._inner.defines(screen)

    def classify(self, frame: Frame) -> Classification:
        key = frame_key(frame)
        if key not in self._seen:
            self._seen[key] = self._inner.classify(frame)
        return self._seen[key]

    def shows(self, frame: Frame, screens: Collection[Screen]) -> bool:
        key = (frame_key(frame), frozenset(screens))
        if key not in self._shown:
            self._shown[key] = self._inner.shows(frame, screens)
        return self._shown[key]


@cache
def shipped_classifier() -> CachedClassifier:
    return CachedClassifier(frames.shipped_classifier())


@cache
def _frame(state: str, enemy: str | None, replaced: tuple[tuple[str, str], ...]) -> Frame:
    if state == "village":
        return frames.village_frame(1)
    if state == "attack_menu":
        return frames.attack_menu_frame(1)
    if state == "army_window":
        return frames.army_window_frame(1)
    if state in ("searching", "going_home"):
        return frames.clouds_frame(1)
    if state == "dialog":
        return frames.dialog_frame(1, title=False)
    assert enemy is not None
    strips = {**frames.enemy_strips(enemy), **dict(replaced)}
    return frames.enemy_frame(int(enemy[1:]), strips, battle=state == "battle")


class GameSim:
    """``Device`` for the scout routine. ``enemies`` are the villages a search shows, in
    order (keys of ``frames.ENEMIES``); the last one repeats.
    """

    def __init__(
        self,
        clock: FakeClock,
        enemies: Sequence[str] = ("e1", "e2", "e3", "e4", "e5"),
        *,
        state: str = "village",
        clouds_s: float = 1.5,
        countdown_s: float = 30.0,
        strips: Mapping[str, str] | None = None,
    ) -> None:
        self.size = frames.SIZE
        self._clock = clock
        self._enemies = list(enemies)
        self.state = state
        self.clouds_s = clouds_s
        self.countdown_s = countdown_s
        # Loot strips shown instead of the enemies' own, by row name.
        self._replaced = tuple(sorted((strips or {}).items()))
        self._since = clock.now
        self.enemy_index = -1
        self.taps: list[tuple[str, Point]] = []
        self.pressed: list[str] = []
        self.map_taps: list[Point] = []
        self.gold_spent = 0
        # Names of buttons whose next taps are swallowed: one entry per ignored tap.
        self.ignore: list[str] = []
        # Every tap on "next" is swallowed until the map is dragged.
        self.next_stuck = False
        # What a drag of the map does: None = the routine must not drag at all.
        self.on_swipe: Callable[[], None] | None = None
        self.swipes: list[tuple[str, Point, Point, int]] = []
        # Shown instead of the first enemy village: a state name such as "dialog".
        self.instead_of_enemy: str | None = None
        # Raised by the n-th screenshot (1-based), once.
        self.fail_screenshot_at: int | None = None
        # Raised by ``sleep`` (see ``sleeper``) or by a screenshot, once, when set.
        self.interrupt_sleep_in: str | None = None
        self.interrupt_screenshot_in: str | None = None
        self.search_never_ends = False
        self.screenshots = 0

    def _enter(self, state: str) -> None:
        self.state = state
        self._since = self._clock.now

    def _settle(self) -> None:
        """Apply what happened by itself since the last look."""
        age = self._clock.now - self._since
        if self.state == "searching" and age >= self.clouds_s and not self.search_never_ends:
            if self.instead_of_enemy is not None:
                self._enter(self.instead_of_enemy)
                return
            self.enemy_index += 1
            self._enter("scout")
        elif self.state == "going_home" and age >= self.clouds_s:
            self._enter("village")
        elif self.state == "scout" and age >= self.countdown_s:
            self._enter("battle")

    @property
    def state_age(self) -> float:
        """Seconds since the game entered its state."""
        return self._clock.now - self._since

    @property
    def enemy(self) -> str | None:
        if self.enemy_index < 0:
            return None
        return self._enemies[min(self.enemy_index, len(self._enemies) - 1)]

    def sleep(self, seconds: float) -> None:
        """``sleep`` for the routine: Ctrl+C arrives here when ``interrupt_sleep_in`` is
        the state of the game.
        """
        self._settle()
        if self.interrupt_sleep_in == self.state:
            self.interrupt_sleep_in = None
            raise KeyboardInterrupt
        self._clock.sleep(seconds)

    def screenshot(self) -> Frame:
        self.screenshots += 1
        assert self.screenshots <= MAX_SCREENSHOTS, "the routine does not stop looking"
        if self.fail_screenshot_at == self.screenshots:
            raise BotError("the window is gone")
        self._settle()
        if self.interrupt_screenshot_in == self.state:
            self.interrupt_screenshot_in = None
            raise KeyboardInterrupt
        return shown(_frame(self.state, self.enemy, self._replaced))

    def tap(self, point: Point) -> None:
        self._settle()
        self.taps.append((self.state, point))
        hit = next(
            (name for name in BUTTONS.get(self.state, ()) if contains(RECTS[name], point)), None
        )
        if hit is None:
            if self.state in ("scout", "battle"):
                self.map_taps.append(point)
            return
        self.pressed.append(hit)
        if hit == "next" and self.next_stuck:
            return
        if hit in self.ignore:
            self.ignore.remove(hit)
            return
        if hit == "attack":
            self._enter("attack_menu")
        elif hit == "find_match":
            self._enter("army_window")
        elif hit in ("start_search", "next"):
            self.gold_spent += 1100
            self._enter("searching")
        else:
            self._enter("going_home")

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        assert self.on_swipe is not None, "the scout routine must not swipe here"
        self._settle()
        self.swipes.append((self.state, start, end, duration_ms))
        self.on_swipe()

    def wheel(self, point: Point, notches: int) -> None:
        raise AssertionError("the scout routine never turns the wheel")


class LateSight:
    """``Device`` in front of a ``GameSim``: every new enemy village is hidden behind a
    frame without anchors (a long fade, an effect over the buttons) for ``late_s`` seconds.
    """

    def __init__(self, sim: GameSim, late_s: float) -> None:
        self.sim = sim
        self.size = sim.size
        self.late_s = late_s

    def screenshot(self) -> Frame:
        frame = self.sim.screenshot()
        if self.sim.state == "scout" and self.sim.state_age < self.late_s:
            return frames.texture(5)
        return frame

    def tap(self, point: Point) -> None:
        self.sim.tap(point)

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.sim.swipe(start, end, duration_ms)

    def wheel(self, point: Point, notches: int) -> None:
        self.sim.wheel(point, notches)


class SlowClassifier:
    """A classifier whose ``classify`` takes ``seconds`` of the fake clock, as the real
    one takes a few hundred milliseconds: the frame is that old when the answer is there.
    """

    def __init__(self, inner: CachedClassifier, clock: FakeClock, seconds: float) -> None:
        self._inner = inner
        self._clock = clock
        self._seconds = seconds
        self.has_definitions = inner.has_definitions

    def defines(self, screen: Screen) -> bool:
        return self._inner.defines(screen)

    def classify(self, frame: Frame) -> Classification:
        self._clock.advance(self._seconds)
        return self._inner.classify(frame)

    def shows(self, frame: Frame, screens: Collection[Screen]) -> bool:
        return self._inner.shows(frame, screens)
