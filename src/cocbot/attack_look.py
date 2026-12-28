"""How the attack routine looks at the game (``Looks``, the base of ``AttackTapper``).

A full look classifies the frame against every known screen, about 0.25 s, and reads the
troop bar, about 0.1 s. With three or four full looks per troop the army of 23 December
took 66 s to go out and the heroes 28 s instead of 4 (live). Two things make it quick, and
neither takes away a check of the frames right before an input (``_again``):

* while the last look was a lit enemy village, the next one only asks whether that screen
  still shows with no window and no result over it (``_still``); anything else, and every
  FULL_LOOK_S, gets the full classification;
* a look that is at most RECENT_S old, with no input sent since, is the first of the two
  looks of the next card or map tap (``first_look``), once: a tap that was refused looks anew.

Whether the village is lit is told by the resource counters (``dimming``). The scout view of a
clan war has none, so its battle may have none either: there (``by_button``) the red button
tells, without which no frame is an enemy village. Its picture fits only at 0.95 of its
brightness and more.
"""

from collections.abc import Callable
from dataclasses import dataclass

from cocbot.battle_layout import MAP_SCREENS
from cocbot.device import Device
from cocbot.dialog_restart import DIALOG_SCREENS
from cocbot.dimming import is_dimmed
from cocbot.geometry import Frame
from cocbot.state import Screen
from cocbot.troop_bar import TroopBar, with_known_units
from cocbot.vision import Classification, ScreenClassifier

FULL_LOOK_S = 3.0
RECENT_S = 1.0
# Screens that are a window over another screen, whose anchors may stay visible under it:
# the second look refuses a frame that shows one of them.
OVERLAYS = frozenset(
    {
        *DIALOG_SCREENS,
        Screen.SYSTEM_DIALOG,
        Screen.REWARD_POPUP,
        Screen.NOTIFICATION_POPUP,
        Screen.STAR_BONUS,
    }
)
_AFTER = frozenset({Screen.BATTLE_RESULT})

BarReader = Callable[[Frame], TroopBar | None]


@dataclass(frozen=True)
class Sight:
    """One look at the game."""

    frame: Frame
    at: float
    seen: Classification
    dimmed: bool | None
    # The troop bar with the units of the reference bar; None when it is not readable.
    bar: TroopBar | None

    @property
    def screen(self) -> Screen:
        return self.seen.screen

    @property
    def clear(self) -> bool:
        """An enemy village, lit: the only kind of frame a battle tap is sent on."""
        return self.screen in MAP_SCREENS and self.dimmed is False


class Looks:
    def __init__(
        self,
        device: Device,
        classifier: ScreenClassifier,
        read_bar: BarReader,
        clock: Callable[[], float],
        *,
        by_button: bool = False,
    ) -> None:
        self._device = device
        self._classifier = classifier
        self._read_bar = read_bar
        self._clock = clock
        self.by_button = by_button
        # The troop bar before the first tap, confirmed: the names of the cards.
        self.reference: TroopBar | None = None
        self._last: Sight | None = None
        self._sent_since = False
        # The frame of the last ``_again`` whose bar was read.
        self._second: Frame | None = None
        self._classified_at = 0.0

    def _dimmed(self, frame: Frame, button: bool) -> bool | None:
        """``button``: the lit red button of an enemy village was just found on ``frame``."""
        return False if button and self.by_button else is_dimmed(frame)

    def _bar(self, frame: Frame) -> TroopBar | None:
        bar = self._read_bar(frame)
        if self.reference is None or bar is None:
            return bar
        return with_known_units(bar, self.reference)

    def look(self) -> Sight:
        at = self._clock()
        frame = self._device.screenshot()
        seen = self._still(frame, at)
        if seen is None:
            seen, self._classified_at = self._classifier.classify(frame), at
        dimmed = self._dimmed(frame, seen.screen in MAP_SCREENS)
        bar = self._bar(frame) if seen.screen in MAP_SCREENS and dimmed is False else None
        self._last, self._sent_since = Sight(frame, at, seen, dimmed, bar), False
        return self._last

    def _still(self, frame: Frame, at: float) -> Classification | None:
        """What the last look saw when that was a lit enemy village, at most FULL_LOOK_S
        after a full classification, and ``frame`` still shows it with nothing over it."""
        last = self._last
        if last is None or not last.clear or at - self._classified_at >= FULL_LOOK_S:
            return None
        if not self._holds(frame, frozenset({last.screen}), True):
            return None
        return None if self._classifier.shows(frame, _AFTER) else last.seen

    def recent(self) -> Sight | None:
        """The last look while it is new, a lit enemy village, and nothing was sent since."""
        last = self._last
        if self._sent_since or last is None or not last.clear:
            return None
        return last if self._clock() - last.at <= RECENT_S else None

    def first_look(self) -> Sight:
        """The first of the two looks of an input: the recent one, once, else a new one."""
        sight = self.recent() or self.look()
        self.forget()
        return sight

    def forget(self) -> None:
        """An input goes out: no look before it is recent."""
        self._sent_since = True

    def _holds(self, frame: Frame, screens: frozenset[Screen], lit: bool) -> bool:
        """Whether ``frame`` still shows one of ``screens`` with no window over it (and,
        for ``lit``, undimmed). Cheap: only these definitions are scored."""
        if not self._classifier.shows(frame, screens):
            return False
        if self._classifier.shows(frame, OVERLAYS - screens):
            return False
        return not lit or self._dimmed(frame, screens <= MAP_SCREENS) is False

    def _again(self, screens: frozenset[Screen], *, lit: bool) -> tuple[bool, TroopBar | None]:
        """The second look right before a tap: (still the same kind of frame, its bar).

        On an enemy village (``lit``) the bar is read from the second frame, which takes
        long enough for a reward popup to open; a last frame, taken after that, gets the
        cheap checks only, and the input follows it at once.
        """
        frame = self._second = self._device.screenshot()
        if not self._holds(frame, screens, lit):
            return False, None
        if not lit:
            return True, None
        bar = self._bar(frame)
        if not self._holds(self._device.screenshot(), screens, lit):
            return False, None
        return True, bar
