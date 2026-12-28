"""Ask the clan for troops, without a word (``[castle] enabled``, in ``cocbot run``).

From the home village: attack button, "Edit Army", the green castle button, "Send", home again.
What is asked for is the wish list the player has set in the game. Every tap goes through
``RankedTapper``: two fresh frames must show its screen and pass its proof. The castle button
costs gems as long as an earlier request waits, so only its green look "+" is tapped
(``castle_look.request_ready``), at most once per call. A tap into the field empties the text of
the last request, so it always comes first; a window whose field still shows a text is
cancelled, never sent.

``look`` is the same way for the ranked battles (``castle_wait``): it reads how full the castle
is, and asks only when it is not full.
"""

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from cocbot.army_layout import BUTTONS, FORBIDDEN
from cocbot.castle_config import CastleConfig
from cocbot.castle_look import (
    Fill,
    castle_fill,
    field_taken,
    request_free,
    request_ready,
    request_window,
    text_empty,
    window_top,
)
from cocbot.config import Config
from cocbot.device import Device, sends_input
from cocbot.errors import BotError, SessionLocked, VisionError, WindowMinimized
from cocbot.geometry import Frame, Point, Region
from cocbot.ranked_tap import RankedButton, RankedTapper
from cocbot.scout_layout import ScoutLayout, load_scout_layout
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier

log = logging.getLogger("cocbot.castle")

ASK, FIELD, SEND, CANCEL = "castle_ask", "castle_text", "castle_send", "castle_cancel"
# How long the next screen is waited for after a tap, and the whole way home.
WAIT_S, HOME_S, POLL_S = 6.0, 30.0, 0.4
# So long two frames in a row are waited for that both show a full castle.
FILL_S = 4.0
# After so many failures in a row the clan is left alone for a while.
MAX_FAILURES = 3
PAUSE_S = 3 * 3600


class CastleStatus(StrEnum):
    SENT = "sent"
    # An earlier request still waits, the castle is full, or there is no clan.
    NOT_FREE = "not_free"
    # "Send" was tapped, but the game did not show that it took the request.
    UNCLEAR = "unclear"
    FAILED = "failed"
    # A stop or a pause was asked for on the way (``look``).
    HALTED = "halted"


@dataclass(frozen=True)
class CastleResult:
    status: CastleStatus
    reason: str = ""
    home: bool = False
    # ``look`` only: what the castle holds, and whether the castle button was tapped.
    fill: Fill = Fill.UNKNOWN
    asked: bool = False
    # The army editor opened; the game ignored every tap on a button.
    reached: bool = False
    ignored: bool = False


def castle_buttons(scout: ScoutLayout) -> Mapping[str, RankedButton]:
    attack, edit, menu, close = (
        scout.buttons["attack"], BUTTONS["edit_army"], BUTTONS["close_menu"], BUTTONS["close_x"],
    )  # fmt: skip
    ask = FORBIDDEN["cc_request"]
    return {
        "attack": RankedButton(Screen.VILLAGE, attack.tap, attack.rect, 3),
        "edit_army": RankedButton(Screen.ATTACK_MENU, edit.tap, edit.rect, 3),
        ASK: RankedButton(Screen.ARMY_EDITOR, Point(1050, 565), ask, 1, request_ready),
        # No screen of the classifier: the window is its own proof.
        FIELD: RankedButton(
            Screen.UNKNOWN, Point(600, 380), Region(352, 330, 494, 90), 2, request_window
        ),
        SEND: RankedButton(
            Screen.UNKNOWN, Point(733, 500), Region(634, 462, 200, 74), 1, text_empty
        ),
        CANCEL: RankedButton(
            Screen.UNKNOWN, Point(467, 500), Region(368, 462, 200, 74), 3, request_window
        ),
        "close_x": RankedButton(Screen.ARMY_EDITOR, close.tap, close.rect, 4),
        "close_menu": RankedButton(Screen.ATTACK_MENU, menu.tap, menu.rect, 4),
    }


class _Stop(Exception):
    def __init__(self, status: CastleStatus, reason: str, ignored: bool = False) -> None:
        super().__init__(reason)
        self.ignored = ignored
        self.status = status
        self.reason = reason


class CastleRequest:
    """One call asks once."""

    # Buttons a subclass has no use for: it cannot tap them.
    without: frozenset[str] = frozenset()

    def __init__(
        self,
        device: Device,
        classifier: ScreenClassifier,
        scout: ScoutLayout,
        tap_min_interval_s: float,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        halt: Callable[[], bool] = lambda: False,
    ) -> None:
        self._device = device
        # Obeyed before every tap but those on the way home, and while the castle is read.
        self._halt = halt
        self._fill = Fill.UNKNOWN
        self._reached = self._ignored = False
        self._classifier = classifier
        self._sleep = sleep
        self._clock = clock
        buttons = {n: b for n, b in castle_buttons(scout).items() if n not in self.without}
        self._tapper = RankedTapper(device, classifier, buttons, clock, tap_min_interval_s)

    @property
    def taps(self) -> list[str]:
        return [tap.button for tap in self._tapper.taps]

    def run(self) -> CastleResult:
        return self._go(self._ask)

    def look(self, ask: bool) -> CastleResult:
        """How full is the castle? ``ask``: send the free request when it is not full."""
        result = self._go(lambda: self._look(ask))
        return replace(
            result, fill=self._fill, asked=ASK in self.taps, reached=self._reached,
            ignored=self._ignored,
        )  # fmt: skip

    def _go(self, way: Callable[[], None]) -> CastleResult:
        status, reason = CastleStatus.SENT, ""
        try:
            way()
        except _Stop as stop:
            status, reason, self._ignored = stop.status, stop.reason, stop.ignored
        except (SessionLocked, WindowMinimized):
            raise
        except BotError as exc:
            status, reason = CastleStatus.FAILED, " ".join(str(exc).split())
        if status is CastleStatus.FAILED and SEND in self.taps:
            status = CastleStatus.UNCLEAR
        home = self._leave() if sends_input(self._device) else False
        log.info(
            format_event("castle_request", status=status.value, home=home, reason=reason or "-")
        )
        return CastleResult(status, reason, home)

    def _open(self) -> None:
        self._press("attack", lambda f: self._is(f, Screen.ATTACK_MENU))
        self._press("edit_army", lambda f: self._is(f, Screen.ARMY_EDITOR))
        self._reached = True

    def _look(self, ask: bool) -> None:
        self._open()
        self._fill = self._read_fill()
        if self._fill is Fill.FULL:
            raise _Stop(CastleStatus.NOT_FREE, "the castle is full")
        if not ask:
            raise _Stop(CastleStatus.NOT_FREE, "asked a short time ago")
        self._send()

    def _read_fill(self) -> Fill:
        """The last look, after two in a row that said "full" or ``FILL_S``: the editor fades
        in, and what covers it is gone soon."""
        until = self._clock() + FILL_S
        last = Fill.UNKNOWN
        while True:
            self._obey()
            frame = self._device.screenshot()
            now = castle_fill(frame) if self._is(frame, Screen.ARMY_EDITOR) else Fill.UNKNOWN
            if now is last and (now is Fill.FULL or self._clock() >= until):
                return now
            if self._clock() >= until + FILL_S:
                return Fill.UNKNOWN
            last = now
            self._sleep(POLL_S)

    def _ask(self) -> None:
        self._open()
        self._send()

    def _send(self) -> None:
        if not self._wait(request_ready, 2 * POLL_S):
            raise _Stop(CastleStatus.NOT_FREE, "no free request")
        self._press(ASK, request_window)
        # Always: a text may show late, and a single thin letter looks like the caret. So an
        # empty field is no proof that the tap arrived; the window that rises is.
        before = window_top(self._device.screenshot())
        if before is None:
            raise _Stop(CastleStatus.FAILED, "the window closed by itself")
        self._press(FIELD, lambda f: field_taken(f, before))
        self._press(SEND, lambda f: self._is(f, Screen.ARMY_EDITOR))
        # Sent: the button shows how long the next request has to wait.
        if not self._wait(self._waits, WAIT_S):
            raise _Stop(CastleStatus.FAILED, "the game still offers a free request")

    def _waits(self, frame: Frame) -> bool:
        """The editor with a castle button that offers no free request."""
        return self._is(frame, Screen.ARMY_EDITOR) and not request_free(frame)

    def _is(self, frame: Frame, screen: Screen) -> bool:
        return self._classifier.shows(frame, {screen})

    def _wait(self, shows: Callable[[Frame], bool], seconds: float) -> bool:
        until = self._clock() + seconds
        while True:
            if shows(self._device.screenshot()):
                return True
            if self._clock() >= until:
                return False
            self._sleep(POLL_S)

    def _obey(self) -> None:
        if self._halt():
            raise _Stop(CastleStatus.HALTED, "asked to stop")

    def _press(self, name: str, then: Callable[[Frame], bool]) -> None:
        """Tap ``name`` until ``then`` shows, as often as the button allows."""
        while self._tapper.left(name) > 0:
            tapped = False
            until = self._clock() + WAIT_S
            while not tapped and self._clock() < until:
                self._obey()
                tapped, _ = self._tapper.press(name)
                if not tapped:
                    self._sleep(POLL_S)
            if not tapped:
                raise _Stop(CastleStatus.FAILED, f"{name!r} cannot be tapped")
            if not sends_input(self._device):
                raise _Stop(CastleStatus.FAILED, "dry run: nothing was sent")
            if self._wait(then, WAIT_S):
                return
        raise _Stop(CastleStatus.FAILED, f"the tap on {name!r} had no effect", ignored=True)

    def _leave(self) -> bool:
        """Close what is open: whether the village is shown."""
        until = self._clock() + HOME_S
        while self._clock() < until:
            try:
                frame = self._device.screenshot()
                if self._is(frame, Screen.VILLAGE):
                    return True
                for name in (CANCEL, "close_x", "close_menu"):
                    if self._tapper.left(name) > 0 and self._tapper.press(name)[0]:
                        break
            except (SessionLocked, WindowMinimized):
                raise
            except BotError as exc:
                log.warning(format_event("castle_leave", error=" ".join(str(exc).split())))
            self._sleep(2 * POLL_S)
        return False


class CastleRoutine:
    """One instance lives for the whole run."""

    def __init__(
        self, cfg: CastleConfig, settle_s: float, start: Callable[[Device], CastleResult]
    ) -> None:
        self._cfg = cfg
        self._settle_s = settle_s
        self._start = start
        self.next_at: float | None = None
        self.failures = 0

    def wrap(self, village: Handler) -> Handler:
        def handle(ctx: TickContext) -> None:
            village(ctx)
            self.handle(ctx)

        return handle

    def due(self, ctx: TickContext) -> bool:
        return (
            ctx.classification.screen is Screen.VILLAGE
            and ctx.state.screen_age(ctx.now) >= self._settle_s
            and ctx.state.last_collect_at != ctx.now
            and (self.next_at is None or ctx.now >= self.next_at)
        )

    def handle(self, ctx: TickContext) -> None:
        if not self.due(ctx):
            return
        # Before the call: an error that escapes it does not start one on every tick.
        self.next_at = ctx.now + self._cfg.retry_s
        result = self._start(ctx.device)
        if result.status is CastleStatus.FAILED:
            self.failures += 1
            if self.failures >= MAX_FAILURES:
                self.failures = 0
                self.next_at = ctx.now + PAUSE_S
                log.warning(format_event("castle_pause", s=PAUSE_S, reason=result.reason))
            return
        self.failures = 0
        # Unclear counts as sent: another try could only ask twice.
        if result.status in (CastleStatus.SENT, CastleStatus.UNCLEAR):
            self.next_at = ctx.now + self._cfg.interval_s


def make_castle_routine(
    config: Config,
    classifier: ScreenClassifier,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> CastleRoutine | None:
    """For ``cocbot run``: None while ``[castle] enabled`` is false."""
    if not config.castle.enabled:
        return None
    scout = load_scout_layout(config.scout.layout_file, TEMPLATES_DIR, config.size)
    if scout is None:
        raise VisionError("the scout layout has no attack button for these frames")

    def start(device: Device) -> CastleResult:
        interval = config.scout.tap_min_interval_s
        return CastleRequest(device, classifier, scout, interval, sleep=sleep, clock=clock).run()

    return CastleRoutine(config.castle, config.village.settle_s, start)
