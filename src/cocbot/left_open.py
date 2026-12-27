"""The attack menu, the army window or the army editor that was open when a run took over.

Seen live on 28.12.: a run that starts on the attack menu had no handler for it and stood
there until the watchdog restarted the game after 300 s. ``LeftOpen`` closes them as the
ranked and the army routines do: a tap on the village beside the menu, the red X of the
window. Nothing is searched, fought or changed by that. A screen that stays after
``MAX_TAPS`` taps gets the game restarted like a dialog that stays (``dialog_restart``).
"""

import logging

from cocbot.events import format_event
from cocbot.geometry import Point, Size
from cocbot.state import Screen
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.supervisor")

FRAME = Size(1200, 750)
# The user or a routine may be busy with it for a moment.
STAY_S = 6.0
MAX_TAPS = 3
# The village right of the menu's cards; the red X, which both army windows have in one place.
CLOSE_AT = {
    Screen.ATTACK_MENU: Point(1000, 520),
    Screen.ARMY_WINDOW: Point(1106, 126),
    Screen.ARMY_EDITOR: Point(1106, 126),
}


class LeftOpen:
    """The handler of the screens of ``CLOSE_AT``."""

    def __init__(self, classifier: ScreenClassifier, interval_s: float) -> None:
        self._classifier = classifier
        self._interval_s = interval_s
        self._last: float | None = None

    def handle(self, ctx) -> None:
        """``ctx``: the ``supervisor.TickContext`` (that module comes after this one)."""
        state, screen = ctx.state, ctx.classification.screen
        if state.screen_age(ctx.now) < STAY_S or state.dialog_taps >= MAX_TAPS:
            return
        if self._last is not None and ctx.now - self._last < self._interval_s:
            return
        if self._classifier.classify(ctx.device.screenshot()).screen is not screen:
            return  # it is closing, or a search has begun
        point = CLOSE_AT[screen]
        self._last = ctx.now
        count = f"{state.dialog_taps + 1}/{MAX_TAPS}"
        log.warning(
            format_event("left_open_tap", screen=screen.value, x=point.x, y=point.y, tap=count)
        )
        ctx.device.tap(point)
        state.note_dialog_tap(ctx.now)  # a screen that stays gets the game restarted
