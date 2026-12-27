"""A full clan castle before each ranked attack (``[castle] enabled``, ``cocbot run --ranked``).

Asked once per tick, and it never sleeps: between two looks the main loop goes on in the
village, so a stop, a pause, a locked session and a lost connection are handled there as always.
A look opens the army editor, reads the castle, sends the free request when there is one and
goes home (``castle_request.CastleRequest.look``). Whatever is not surely full is waited for, at
most ``ranked_wait_s`` per attack; then the attack is made all the same. Only time in which the
bot could look counts: not a locked session, a minimised window, a pause or a lost connection.
"""

import logging
import time
from collections.abc import Callable

from cocbot.castle_config import CastleConfig
from cocbot.castle_look import Fill
from cocbot.castle_request import CastleRequest, CastleResult, CastleStatus
from cocbot.config import Config
from cocbot.device import Device, sends_input
from cocbot.errors import VisionError
from cocbot.events import format_event
from cocbot.scout_layout import load_scout_layout
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier

log = logging.getLogger("cocbot.castle")

# Looks into the castle, and asks the clan when the second argument is true.
Look = Callable[[Device, bool], CastleResult]
# Why the attack starts, for the log.
FULL, TOO_LONG, NOT_KNOWN = "full", "waited_too_long", "not_known"
# The main loop asks every few seconds. A longer gap, from the end of a look on, was a locked
# session, a pause or a lost connection, and does not count as waited. The looks themselves do.
MAX_GAP_S = 60.0


class CastleWait:
    """One instance lives for the whole run."""

    def __init__(
        self, cfg: CastleConfig, look: Look, clock: Callable[[], float] = time.monotonic
    ) -> None:
        # Only for how long a look takes.
        self._clock = clock
        self._cfg = cfg
        self._look = look
        self.reset()

    def reset(self) -> None:
        """An attack was made: the castle is empty again."""
        # Why the attack may start; "" while it is waited for.
        self.why = ""
        self._began = False
        # When the main loop asked last (or that look ended), and the seconds waited: up to the
        # last look that came back, and since then. After a look that raised nothing counts until
        # one comes back.
        self._asked_at = 0.0
        self._waited = self._since_look = 0.0
        self._blind = False
        self._next_at = 0.0
        self._ask_at = 0.0
        # A request of this wait went out; the look at the limit was made.
        self._sent = self._late = False
        # Looks begun in this wait, and whether the last one ended in the village.
        self.looks = 0
        self.home = False
        # One look of this wait opened the army editor; the game ignored the taps of the last.
        self.reached = self.ignored = False

    def look_soon(self, now: float) -> None:
        """What made the last look fail is gone: do not wait for the next one."""
        self._next_at = now

    @property
    def waiting(self) -> bool:
        return self._began and not self.why

    def ready(self, device: Device, now: float) -> bool:
        """Whether the attack may start, with the game at home."""
        # A dry run opens no editor, so it would only wait.
        if self.why or not sends_input(device):
            return True
        first = not self._began
        if first:
            self._began = True
            self._asked_at = self._next_at = self._ask_at = now
        gap, self._asked_at = now - self._asked_at, now
        if gap <= MAX_GAP_S and not self._blind:
            self._since_look += gap
        total = self._waited + self._since_look
        over = total >= self._cfg.ranked_wait_s
        # One look comes at once when the time is up.
        if now < self._next_at and (self._late or not over):
            return False
        # Before the look: an error that escapes it does not start one on every tick.
        self._next_at = now + self._cfg.ranked_look_s
        self._late = over
        self.looks += 1
        self.home = self.ignored = False
        begun = self._clock()
        try:
            result = self._look(device, now >= self._ask_at)
        except BaseException:
            self._since_look, self._blind = 0.0, True
            raise
        took = max(0.0, self._clock() - begun)
        self._asked_at = now + took
        self.home = result.home
        self.reached = self.reached or result.reached
        self.ignored = result.ignored and result.status is CastleStatus.FAILED
        if result.status is CastleStatus.HALTED:
            # Nothing was decided: look again when the run goes on.
            self._next_at = now
            self._began = not first
            return False
        self._waited, self._since_look, self._blind = total + took, 0.0, False
        if result.asked:
            failed = result.status is CastleStatus.FAILED
            self._ask_at = now + (self._cfg.retry_s if failed else self._cfg.interval_s)
        first_sent = not self._sent and result.status in (CastleStatus.SENT, CastleStatus.UNCLEAR)
        self._sent = self._sent or first_sent
        waited = round(total)
        if result.fill is Fill.FULL:
            self.why = FULL
        # Nobody had time to answer a request that has only just gone out.
        elif over and not (first_sent and self._cfg.ranked_wait_s):
            self.why = TOO_LONG if result.fill is Fill.NOT_FULL else NOT_KNOWN
        else:
            log.info(format_event("castle_wait", fill=result.fill.value, waited_s=waited))
            return False
        log.info(
            format_event("castle_ready", why=self.why, fill=result.fill.value, waited_s=waited)
        )
        return result.home


def make_castle_wait(
    config: Config,
    classifier: ScreenClassifier,
    *,
    halt: Callable[[], bool],
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> CastleWait | None:
    """For ``cocbot run --ranked``: None while ``[castle] enabled`` is false."""
    if not config.castle.enabled:
        return None
    scout = load_scout_layout(config.scout.layout_file, TEMPLATES_DIR, config.size)
    if scout is None:
        raise VisionError("the scout layout has no attack button for these frames")

    def look(device: Device, ask: bool) -> CastleResult:
        return CastleRequest(
            device, classifier, scout, config.scout.tap_min_interval_s,
            sleep=sleep, clock=clock, halt=halt,
        ).look(ask)  # fmt: skip

    return CastleWait(config.castle, look, clock)
