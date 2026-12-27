"""The only path from the scout routine to ``device.tap`` and ``device.swipe``.

The one swipe (``ButtonTapper.unstick``): after turns of the mouse wheel the game sometimes
ignores posted taps while its frames go on, and a short drag of the map ended that each time
on 24.12. (seen on the war map). A drag with a selected card could put it down and start the
battle. Two reads of the troop bar that agree are no proof against that: the reader can miss
a selected card without a trace. So the drag is sent only when, besides, the cards stand
without a gap and no picture shows anything like the white line over a selected card.
One was selected in none of 103 pictures of the countdown, and in 15 of 609 of recorded
attacks, all 15 s or later into the recording: the game seems to select none by itself.
The drag also stays in the middle of the map, inside the red line, where the game refuses
troops (but not spells).
"""

import logging
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from itertools import pairwise

from cocbot.device import Device, sends_input
from cocbot.errors import ScoutError
from cocbot.geometry import Frame, MapPoint, Point, Size
from cocbot.handlers import TapLimiter
from cocbot.scout_layout import ScoutLayout, check_button
from cocbot.search_home import home_button
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.troop_bar import CARD_PITCH, CardState, TroopBar, confirm_bar
from cocbot.troop_cards import shows_white_line
from cocbot.vision import Classification, ScreenClassifier

log = logging.getLogger("cocbot.scout")

# The shortest drag that is known to have made taps work again (400 ms), so the view moves
# as little as possible. Far from the buttons and the troop bar.
UNSTICK_DRAGS: Mapping[Size, tuple[Point, Point]] = {
    Size(1200, 750): (Point(600, 400), Point(600, 350)),
}
UNSTICK_MS = 400
# Neighbouring cards are at most 102 pixels apart, 177 or more when one between them is missing.
_MAX_STEP = CARD_PITCH * 3 // 2
_COUNTDOWN = frozenset({Screen.SCOUT})
_CLOUDS = frozenset({Screen.ATTACK_SEARCH})
# "Return Home" of the clouds: so many taps in a run, and the time the game gets for each.
MAX_LEAVES = 3
LEAVE_PAUSE_S = 10.0


def no_effect(button: str) -> str:
    """The reason of a run that ended because the game ignored every tap on ``button``."""
    return f"tapping the button {button!r} had no effect"


@dataclass(frozen=True)
class TapRecord:
    button: str
    point: Point
    screen: Screen
    at: float


def unsafe_to_drag(
    device: Device,
    classifier: ScreenClassifier,
    read_bar: Callable[[Frame], TroopBar | None],
    screens: Collection[Screen] = _COUNTDOWN,
    cards: Collection[CardState] = (CardState.READY,),
) -> str:
    """Why the map must not be dragged now, "" when it may be: one of ``screens`` is shown,
    and every card is in one of the forms ``cards``."""
    first = device.screenshot()
    if classifier.classify(first).screen not in screens:
        return "not_the_countdown" if screens is _COUNTDOWN else "other_screen"
    second = device.screenshot()
    bar = confirm_bar(read_bar(first), read_bar(second))
    if bar is None or not bar.slots:
        return "bar_unclear"
    if any(slot.state not in cards for slot in bar.slots):
        return "card_not_ready"
    places = [slot.rect.x for slot in bar.slots]
    if any(right - left > _MAX_STEP for left, right in pairwise(places)):
        return "card_missing"
    # Reading the bar takes over 100 ms: the countdown may be over by now.
    third = device.screenshot()
    if not classifier.shows(third, screens):
        return "not_the_countdown" if screens is _COUNTDOWN else "other_screen"
    # Also proves the first and the last card, whose absence leaves no gap.
    top = bar.slots[0].rect.y
    if any(shows_white_line(frame, top) for frame in (first, second, third)):
        return "white_line"
    return ""


class ButtonTapper:
    """Sends the input of the scout routine.

    ``press`` takes the name of a button of the layout, never a point. The tap is sent
    only when a fresh frame is classified as a screen of that button, the point passes
    ``check_button``, the tap budget of the run is not used up, a second frame taken right
    before the tap (classifying the first one takes a few hundred milliseconds) still
    shows the anchors of that screen and the button was not tapped within the limiter's
    interval.
    """

    def __init__(
        self,
        device: Device,
        classifier: ScreenClassifier,
        layout: ScoutLayout,
        limiter: TapLimiter,
        clock: Callable[[], float],
        max_taps: int,
        read_bar: Callable[[Frame], TroopBar | None] | None = None,
    ) -> None:
        self._device = device
        self._classifier = classifier
        self._layout = layout
        self._limiter = limiter
        self._clock = clock
        self._max_taps = max_taps
        # Without a reader of the troop bar there is no swipe.
        self._read_bar = read_bar
        self.taps: list[TapRecord] = []

    def press(self, name: str, *, free_only: bool = False) -> tuple[bool, Classification]:
        """Tap button ``name`` if the screen allows it: (tapped, what the frame showed).

        ``free_only`` narrows the screens of the button to the countdown (``scout``): on
        the screen after it the same red button can belong to a battle with troops out.
        """
        button = self._layout.buttons.get(name)
        if button is None:
            raise ScoutError(f"the scout routine has no button {name!r}")
        check_button(button, self._layout.forbidden, self._layout.size)
        screens = button.screens & {Screen.SCOUT} if free_only else button.screens
        seen = self._classifier.classify(self._device.screenshot())
        if seen.screen not in screens:
            return False, seen
        if len(self.taps) >= self._max_taps:
            raise ScoutError(f"the tap budget of this run ({self._max_taps}) is used up")
        if not self._classifier.shows(self._device.screenshot(), screens):
            # The screen changed while the first frame was looked at (the countdown ended).
            log.info(format_event("scout_tap_withheld", button=name, screen=seen.screen.value))
            return False, seen
        now = self._clock()
        if not self._limiter.allow(name, now):
            return False, seen
        self._device.tap(button.tap)
        self.taps.append(TapRecord(name, button.tap, seen.screen, now))
        event = "scout_tap" if sends_input(self._device) else "scout_would_tap"
        log.info(
            format_event(
                event, button=name, x=button.tap.x, y=button.tap.y, screen=seen.screen.value
            )
        )
        return True, seen

    def leave_search(self) -> bool:
        """Tap "Return Home" of the clouds; whether that was sent.

        Two fresh frames in a row, the second right before the tap, must show the clouds with
        the button fully lit at one place.
        """
        sent = [tap.at for tap in self.taps if tap.button == "return_home"]
        if len(sent) >= MAX_LEAVES or (sent and self._clock() - sent[-1] < LEAVE_PAUSE_S):
            return False
        points = []
        for _ in range(2):
            frame = self._device.screenshot()
            point = home_button(frame) if self._classifier.shows(frame, _CLOUDS) else None
            if point is None:
                return False
            points.append(point)
        first, point = points
        if max(abs(first.x - point.x), abs(first.y - point.y)) > 2:
            return False
        if len(self.taps) >= self._max_taps:
            raise ScoutError(f"the tap budget of this run ({self._max_taps}) is used up")
        now = self._clock()
        self._device.tap(point)
        self.taps.append(TapRecord("return_home", point, Screen.ATTACK_SEARCH, now))
        log.warning(format_event("scout_search_left", number=len(sent) + 1, x=point.x, y=point.y))
        return True

    def unstick(self) -> bool:
        """Drag the map a little so that the game takes taps again; whether it was sent.

        Only during the countdown and with no card selected, see the module text.
        """
        drag = UNSTICK_DRAGS.get(self._layout.size)
        if drag is None or self._read_bar is None:
            return False
        why = unsafe_to_drag(self._device, self._classifier, self._read_bar)
        if why:
            log.info(format_event("scout_unstick_withheld", why=why))
            return False
        start, end = drag
        self._device.swipe(MapPoint.of(start), end, UNSTICK_MS)
        log.info(format_event("scout_unstick", x=start.x, y=start.y, to_x=end.x, to_y=end.y))
        return True
