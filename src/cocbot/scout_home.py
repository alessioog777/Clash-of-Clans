"""The way home of the scout routine after it gave up, and out of clouds nobody waits in.

``ScoutHome.go`` waits for the home village. On the way it ends a battle that is on screen
where that is known to be free, and it leaves a search that finds nobody with "Return Home"
of the clouds (``ButtonTapper.leave_search``). An opponent may appear in that very moment:
that village is left like any other, by "End Battle", whatever the late tap has selected.

``StrayClouds`` is for ``cocbot run --attack``: the game stood in the clouds when the run
began, or was left there. Neither is used in a run with ranked battles.
"""

import logging
import time
from collections.abc import Callable

from cocbot.config import Config, ScoutConfig
from cocbot.device import Device, sends_input
from cocbot.errors import BotError, SessionLocked
from cocbot.handlers import TapLimiter
from cocbot.scout_layout import ENEMY_SCREENS, ScoutLayout, load_scout_layout
from cocbot.scout_tap import MAX_LEAVES, ButtonTapper
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.vision import TEMPLATES_DIR, Classification, ScreenClassifier

log = logging.getLogger("cocbot.scout")

# Taps on the end-battle button while the routine finds its way home after giving up.
MAX_HOME_END_TAPS = 3
# While the clouds or an enemy village are on screen the way home is not given up before
# this many seconds: a search that is still running ends on an enemy village, whose battle
# would start with nobody there to end it.
MAX_HOME_WAIT_S = 600.0
# Screens on which leaving means that a battle can start by itself.
UNATTENDED = ENEMY_SCREENS | {Screen.ATTACK_SEARCH}
# Clouds that the main loop has seen for so long are nobody's: of 1984 searches of the farm
# the longest took 22 s. Above ``search_timeout_s``, in case the user searches by hand.
STRAY_S = 60.0


class ScoutHome:
    """One way home per run of the routine; ``go`` may be called again after a Ctrl+C."""

    def __init__(
        self,
        cfg: ScoutConfig,
        device: Device,
        tapper: ButtonTapper,
        look: Callable[[], Classification],
        sleep: Callable[[float], None],
        clock: Callable[[], float],
    ) -> None:
        self._cfg = cfg
        self._device = device
        self._tapper = tapper
        self._look = look
        self._sleep = sleep
        self._clock = clock
        self._end_taps = 0
        # It found a battle that this run did not start and left it alone.
        self.foreign = False

    def go(self) -> tuple[bool, Screen | None]:
        """Wait for the home village and end a battle that is on screen while ending it is
        known to be free.

        That is known during the countdown (the "next" button is there: a deployment
        ends the countdown) and, after it, on a village this run itself searched for:
        the scout routine deploys nothing. A battle somebody else started shows the same red
        button once it has a star, with troops out: there nothing is sent, the battle
        ends by itself. In the clouds "Return Home" is tapped. Any other screen is left
        alone. Returns whether the village was reached and, if not, the last screen that was
        seen. The wait ends ``home_timeout_s`` after the last frame with clouds or an enemy
        village, but while those are on screen only after ``MAX_HOME_WAIT_S``: a search that
        is still running ends on an enemy village.
        """
        start = self._clock()
        deadline = start + self._cfg.home_timeout_s
        self._end_taps = 0
        last: Screen | None = None
        while True:
            try:
                last = self._look().screen
                if last is Screen.VILLAGE:
                    return True, None
                if sends_input(self._device):
                    self._act(last)
            except SessionLocked:
                raise
            except BotError as exc:
                log.warning(format_event("scout_home_error", error=" ".join(str(exc).split())))
            now = self._clock()
            if last in UNATTENDED and sends_input(self._device):
                extended = min(now + self._cfg.home_timeout_s, start + MAX_HOME_WAIT_S)
                deadline = max(deadline, extended)
            if now >= deadline:
                if last in UNATTENDED:
                    log.warning(format_event("scout_left_unattended", screen=last.value))
                return False, last
            self._sleep(self._cfg.poll_interval_s)

    def _act(self, screen: Screen) -> None:
        if screen is Screen.ATTACK_SEARCH:
            self._tapper.leave_search()
        elif screen in ENEMY_SCREENS:
            searched = any(tap.button == "start_search" for tap in self._tapper.taps)
            if screen is not Screen.SCOUT and not searched:
                if not self.foreign:
                    log.warning(format_event("scout_end_withheld", screen=screen.value))
                self.foreign = True
            elif self._end_taps < MAX_HOME_END_TAPS:
                tapped, _ = self._tapper.press("end_battle", free_only=not searched)
                self._end_taps += int(tapped)


class StrayClouds:
    """The handler of the clouds in the main loop. One way home per time in the clouds; when
    it does not lead out, the watchdog restarts the game as before."""

    def __init__(
        self,
        cfg: ScoutConfig,
        layout: ScoutLayout,
        classifier: ScreenClassifier,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
    ) -> None:
        self._cfg = cfg
        self._layout = layout
        self._classifier = classifier
        self._sleep = sleep
        self._clock = clock
        self._tried: float | None = None

    def handle(self, ctx: TickContext) -> None:
        since = ctx.state.screen_since
        if ctx.state.screen_age(ctx.now) < STRAY_S or since == self._tried:
            return
        if not sends_input(ctx.device):
            return
        self._tried = since
        device = ctx.device
        tapper = ButtonTapper(
            device,
            self._classifier,
            self._layout,
            TapLimiter(self._cfg.tap_min_interval_s),
            self._clock,
            MAX_LEAVES + MAX_HOME_END_TAPS,
        )

        def look() -> Classification:
            return self._classifier.classify(device.screenshot())

        log.warning(format_event("scout_stray_clouds"))
        way = ScoutHome(self._cfg, device, tapper, look, self._sleep, self._clock)
        home, left_on = way.go()
        screen = "-" if left_on is None else left_on.value
        log.info(format_event("scout_stray_end", home=home, left_on=screen))


def stray_clouds(
    config: Config,
    classifier: ScreenClassifier,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[Screen, Handler]:
    """For the closers of ``handlers.build_registry``, in a run that farms."""
    layout = load_scout_layout(config.scout.layout_file, TEMPLATES_DIR, config.size)
    if layout is None:
        return {}
    clouds = StrayClouds(config.scout, layout, classifier, sleep, clock)
    return {Screen.ATTACK_SEARCH: clouds.handle}
