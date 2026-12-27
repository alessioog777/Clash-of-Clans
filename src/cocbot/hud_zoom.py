"""Zoom the village out when the HUD counters a routine needs cannot be read.

The resource bars in the upper right corner are semi-transparent. After a restart the
game may open the village zoomed in; bright walls or buildings behind the bars then wash
out the digits, the dark elixir and gem counters stay unreadable and the farm and the
upgrade wait for counters forever (live 2026-12-18). Zoomed out, the scenery behind the
bars is smaller and darker and every counter reads (``tests/data/hud``).

``HudZoom.check`` is asked by the village routine after each read of the counters. When a
counter of ``needed`` was not readable on the frame of the tick, the village has been on
screen for ``settle_s`` and the last turn is at least ``interval_s`` ago, it turns the
wheel over ``upgrade_layout.ZOOM_POINT`` by ``ZOOM_OUT_NOTCHES`` (the turn the upgrade
routine zooms out with) and returns a fresh frame for a new read. Before the turn two
looks (the frame of the tick and a fresh one) must show the lit village with nothing over
it. A dry run logs the turn and sends nothing. When the counters stay unreadable, the
routines go on waiting as before; the next turn comes ``interval_s`` later at the earliest.
A turn refused for a locked Windows session (``SessionLocked``, raised on to the
supervisor) does not count as one: it is due again after the unlock.
"""

import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from cocbot.collect import CollectLayout, is_covered
from cocbot.device import sends_input
from cocbot.dimming import is_dimmed
from cocbot.errors import SessionLocked
from cocbot.geometry import Frame, MapPoint
from cocbot.state import Screen
from cocbot.supervisor import TickContext, format_event
from cocbot.upgrade_layout import ZOOM_OUT_NOTCHES, ZOOM_POINT, check_point
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.supervisor")


@dataclass(frozen=True)
class ZoomResult:
    sent: bool
    frame: Frame | None = None


NOT_SENT = ZoomResult(False)


class HudZoom:
    """One instance lives for the whole run (inside ``village.VillageRoutine``)."""

    def __init__(
        self,
        needed: Sequence[str],
        interval_s: float,
        settle_s: float,
        after_s: float,
        classifier: ScreenClassifier,
        collect: CollectLayout,
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._needed = tuple(needed)
        self._interval_s = interval_s
        self._settle_s = settle_s
        self._after_s = after_s
        self._classifier = classifier
        self._collect = collect
        self._sleep = sleep
        # When the last turn was tried (frame B taken); None before the first one.
        self.last_at: float | None = None

    def missing(self, current: Mapping[str, int | None]) -> list[str]:
        """The needed counters that the read ``current`` could not read."""
        return [name for name in self._needed if current.get(name) is None]

    def check(self, ctx: TickContext, current: Mapping[str, int | None]) -> ZoomResult:
        """Turn the wheel when it is due. ``sent``: a turn went out, so the frame of the
        tick is stale; ``frame``: the fresh village frame after it (None when the screen
        after the turn is not the village)."""
        missing = self.missing(current)
        if not missing or self._interval_s <= 0:
            return NOT_SENT
        if ctx.classification.screen is not Screen.VILLAGE:
            return NOT_SENT
        if ctx.state.screen_age(ctx.now) < self._settle_s:
            return NOT_SENT
        if self.last_at is not None and ctx.now - self.last_at < self._interval_s:
            return NOT_SENT
        if self._blocked(ctx.frame, look_again=False):
            return NOT_SENT
        previous, self.last_at = self.last_at, ctx.now
        reason = "unreadable:" + ",".join(missing)
        why = self._blocked(ctx.device.screenshot(), look_again=True)
        if why:
            log.info(format_event("hud_zoom_withheld", reason=reason, why=why))
            return NOT_SENT
        point = MapPoint.of(check_point("zoom", ZOOM_POINT))
        fields = {"reason": reason, "x": point.x, "y": point.y, "notches": ZOOM_OUT_NOTCHES}
        if not sends_input(ctx.device):
            log.info(format_event("hud_would_zoom_out", **fields))
            return NOT_SENT
        try:
            ctx.device.wheel(point, ZOOM_OUT_NOTCHES)
        except SessionLocked:
            # No turn went out: the zoom is due again as soon as the session is unlocked.
            self.last_at = previous
            raise
        log.info(format_event("hud_zoom_out", **fields))
        self._sleep(self._after_s)
        frame = ctx.device.screenshot()
        screen = self._classifier.classify(frame).screen
        if screen is not Screen.VILLAGE:
            log.warning(format_event("hud_zoom_left", screen=screen.value))
            return ZoomResult(True, None)
        return ZoomResult(True, frame)

    def _blocked(self, frame: Frame, *, look_again: bool) -> str:
        """ "" when ``frame`` is the lit village with nothing over it; else why not. The
        frame of the tick was classified by the supervisor already."""
        if look_again:
            screen = self._classifier.classify(frame).screen
            if screen is not Screen.VILLAGE:
                return f"the screen is {screen.value}"
        if is_dimmed(frame) is not False:
            return "the frame is dimmed"
        if is_covered(frame, self._collect):
            return "something covers the village"
        return ""
