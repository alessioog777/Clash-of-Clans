"""The only path from the scout routine to ``device.tap``."""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from cocbot.device import Device, sends_input
from cocbot.errors import ScoutError
from cocbot.geometry import Point
from cocbot.handlers import TapLimiter
from cocbot.scout_layout import ScoutLayout, check_button
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.vision import Classification, ScreenClassifier

log = logging.getLogger("cocbot.scout")


@dataclass(frozen=True)
class TapRecord:
    button: str
    point: Point
    screen: Screen
    at: float


class ButtonTapper:
    """The only path from the scout routine to ``device.tap``.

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
    ) -> None:
        self._device = device
        self._classifier = classifier
        self._layout = layout
        self._limiter = limiter
        self._clock = clock
        self._max_taps = max_taps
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
