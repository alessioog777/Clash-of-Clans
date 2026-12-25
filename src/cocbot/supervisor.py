"""Main loop of the bot: screenshot -> classify -> dispatch, guarded by the watchdog."""

import hashlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from cocbot.config import Config
from cocbot.control import PAUSE_POLL_S, RunControl, Step
from cocbot.device import Device
from cocbot.dialog_restart import DialogRestart
from cocbot.errors import (
    BotError,
    DeviceNotFound,
    GameNotInstalled,
    ScreenshotError,
    SessionLocked,
    WatchdogGaveUp,
    WindowMinimized,
    WindowResizing,
    WrongResolutionError,
)
from cocbot.events import error_text as _error_text
from cocbot.events import format_event, is_fatal
from cocbot.game import GameApp
from cocbot.geometry import Frame
from cocbot.screen_groups import TRANSIENT_SCREENS as _TRANSIENT_SCREENS
from cocbot.screen_groups import UNATTENDED_SCREENS as _UNATTENDED_SCREENS
from cocbot.screen_wait import ScreenWait, require_way_back, start_unlocked
from cocbot.session_lock import LockState
from cocbot.state import GameState, Screen
from cocbot.unknown_dump import UnknownDump
from cocbot.vision import Classification, ScreenClassifier
from cocbot.watchdog import Action, Decision, Symptom, Watchdog
from cocbot.window_pause import MinimizedPause

log = logging.getLogger("cocbot.supervisor")


class EmulatorControl(Protocol):
    """What the supervisor needs from the emulator. ``EmulatorSession`` satisfies it."""

    def start(self) -> object: ...

    def stop(self) -> None: ...

    def connect(self) -> Device: ...


@dataclass(frozen=True)
class TickContext:
    """Everything a screen handler may use during one tick."""

    device: Device
    game: GameApp
    state: GameState
    frame: Frame
    classification: Classification
    now: float


Handler = Callable[[TickContext], None]


def handle_unknown(ctx: TickContext) -> None:
    """Default behaviour for an unrecognised screen: wait.

    Nothing is ever tapped blindly; the watchdog owns the timeout for this situation.
    """
    log.debug(
        format_event(
            "unknown_screen",
            score=float(ctx.classification.score),
            age_s=ctx.state.screen_age(ctx.now),
        )
    )


class HandlerRegistry:
    """Maps a screen to the handler that acts on it."""

    def __init__(self, default: Handler = handle_unknown) -> None:
        if not callable(default):
            raise ValueError("the default handler must be callable")
        self._default = default
        self._handlers: dict[Screen, Handler] = {}

    def register(self, screen: Screen, handler: Handler) -> None:
        screen = Screen(screen)
        if not callable(handler):
            raise ValueError(f"handler for screen {screen.value!r} must be callable")
        if screen in self._handlers:
            raise ValueError(f"screen {screen.value!r} already has a handler")
        self._handlers[screen] = handler

    def get(self, screen: Screen) -> Handler:
        """Return the handler registered for ``screen``, else the default handler."""
        return self._handlers.get(Screen(screen), self._default)


def default_registry() -> HandlerRegistry:
    """The registry of this stage: handlers for real game screens are added later."""
    registry = HandlerRegistry()
    registry.register(Screen.UNKNOWN, handle_unknown)
    return registry


class Supervisor:
    def __init__(
        self,
        config: Config,
        session: EmulatorControl,
        classifier: ScreenClassifier,
        registry: HandlerRegistry,
        *,
        game_factory: Callable[[Device], GameApp],
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        dry_run: bool = False,
        unknown_dump: UnknownDump | None = None,
        lock_state: Callable[[], LockState] | None = None,
        control: RunControl | None = None,
    ) -> None:
        self._config = config
        # Saves a few frames of unknown screens (captures/unknown) to cut templates from.
        self._unknown_dump = unknown_dump
        # Asks whether the Windows session is locked (window backend); None: never is.
        self._lock_state = lock_state
        # Pause and stop requests of `cocbot panel`; None: there are none.
        self._control = control
        # When the session was found locked; None while it is not.
        self.locked_since: float | None = None
        # A dry run only logs what the watchdog would do: nothing is restarted or stopped.
        self._dry_run = dry_run
        self._session = session
        self._classifier = classifier
        self._registry = registry
        self._game_factory = game_factory
        self._sleep = sleep
        self._clock = clock
        self._device: Device | None = None
        self._game: GameApp | None = None
        self._last_digest: bytes | None = None
        self._last_screen: Screen | None = None
        self.state = GameState()
        # Without screen definitions every frame is "unknown": that check would be noise.
        self.watchdog = Watchdog(config.watchdog, check_unknown=classifier.has_definitions)
        self.dialog_restart = DialogRestart(config.watchdog)
        self.ticks = 0
        # Recovery attempts (successful or not) since the counters were last reset.
        self._attempted_game_restarts = 0
        self._attempted_emulator_restarts = 0
        self.minimized = MinimizedPause()
        self.screen_wait = ScreenWait()

    def startup(self) -> None:
        """Start the emulator, connect and bring the game to the foreground.

        Errors propagate unchanged: nothing is escalated during start-up.
        """
        package = self._config.game.package
        start_unlocked(self._session.start, self._lock_state, self._sleep, self._config)
        self._connect()
        assert self._game is not None
        log.info(
            format_event("start", package=package, serial=getattr(self._session, "serial", None))
        )
        if not self._classifier.has_definitions:
            log.warning(
                format_event(
                    "unknown_check_disabled", reason="no screen definitions are configured"
                )
            )
        if not self._game.is_installed():
            raise GameNotInstalled(
                f"{package} is not installed in the instance; install the game by hand"
            )
        if not self._game.is_foreground():
            self._game.launch()

    def _connect(self) -> None:
        device = self._session.connect()
        self._game = self._game_factory(device)
        self._device = device

    def _drop_device(self) -> None:
        self._device = None
        self._game = None
        self._last_digest = None
        self.state.foreground = None

    def _observe_device(self, symptoms: set[Symptom]) -> Frame | None:
        """Check the foreground app and take a frame; add the symptoms that were seen."""
        assert self._device is not None and self._game is not None
        try:
            foreground = self._game.is_foreground()
        except WindowMinimized as exc:
            self.minimized.enter(self._clock(), exc)
            return None
        now = self._clock()
        if self.minimized.leave(now, getattr(self._game, "window_restores", 0)):
            self._look_afresh(now)
        self.state.foreground = foreground
        if not foreground:
            symptoms.add(Symptom.NOT_FOREGROUND)
            return None
        try:
            return self._device.screenshot()
        except (ScreenshotError, WindowResizing, WrongResolutionError) as exc:
            # Blank, corrupt or rotated frame: the device answers but shows nothing usable.
            log.debug(format_event("no_frame", error=_error_text(exc)))
            symptoms.add(Symptom.NO_FRAME)
            return None

    def tick(self) -> Decision:
        """Run one iteration of the loop and return what the watchdog decided."""
        now = self._clock()
        if self._paused_by_lock(now):
            return Decision(Action.NONE)
        symptoms: set[Symptom] = set()
        frame: Frame | None = None
        classification: Classification | None = None
        if self._device is None:
            try:
                self._connect()
            except BotError as exc:
                if is_fatal(exc):
                    raise
                if isinstance(exc, WindowMinimized):
                    self.minimized.enter(now, exc)
                log.debug(format_event("reconnect_failed", error=_error_text(exc)))
                symptoms = {Symptom.DEVICE_LOST}
            else:
                log.info(format_event("device_reconnected"))
        if self._device is not None:
            try:
                frame = self._observe_device(symptoms)
            except BotError as exc:
                if is_fatal(exc):
                    raise
                log.warning(format_event("device_error", error=_error_text(exc)))
                self._drop_device()
                symptoms = {Symptom.DEVICE_LOST}
                frame = None
        if self.minimized.active:  # nothing is sent and no symptom ages meanwhile
            return Decision(Action.NONE)
        if frame is None:
            self._last_digest = None
        else:
            # SHA-256 is hardware-accelerated: about four times faster than BLAKE2b here.
            digest = hashlib.sha256(frame.tobytes()).digest()
            if digest == self._last_digest:
                symptoms.add(Symptom.FROZEN)
            self._last_digest = digest
            classification = self._classifier.classify(frame)
            self.state.update_screen(classification.screen, classification.score, now)
            if self._unknown_dump is not None:
                self._unknown_dump.observe(frame, classification.screen, now)
            if classification.screen is not self._last_screen:
                self._last_screen = classification.screen
                log.info(
                    format_event(
                        "screen",
                        screen=classification.screen.value,
                        score=float(classification.score),
                    )
                )
            if (
                classification.screen is Screen.UNKNOWN
                or classification.screen in _UNATTENDED_SCREENS
            ):
                symptoms.add(Symptom.UNKNOWN_SCREEN)
            elif classification.screen in _TRANSIENT_SCREENS:
                symptoms.add(Symptom.STUCK_SCREEN)

        decision = self.watchdog.observe(symptoms, now)
        self._mirror_counters()
        if decision.counters_reset:
            self._attempted_game_restarts = 0
            self._attempted_emulator_restarts = 0
            log.info(format_event("counters_reset"))
        if decision.action is not Action.NONE:
            self._recover(decision)
        elif frame is not None and classification is not None:
            if not symptoms:
                self.screen_wait.calm(now)
            if self.dialog_restart.due(self.state, now):
                self._restart_for_dialog(now)
            elif self._control is None or not self._control.holds(classification.screen):
                self._dispatch(frame, classification, now)
        return decision

    def _dispatch(self, frame: Frame, classification: Classification, now: float) -> None:
        assert self._device is not None and self._game is not None
        handler = self._registry.get(classification.screen)
        context = TickContext(self._device, self._game, self.state, frame, classification, now)
        try:
            handler(context)
        except SessionLocked as exc:
            # The lock came while a routine was on its way: its step ends here, its state
            # stays, and the screen is looked at afresh after the unlock.
            log.warning(
                format_event(
                    "routine_interrupted",
                    screen=classification.screen.value,
                    reason="session_locked",
                )
            )
            self._enter_lock(self._clock(), _error_text(exc))
        except BotError as exc:
            if isinstance(exc, WindowMinimized):  # the step ends before its input
                self.minimized.enter(self._clock(), exc)
                return
            if is_fatal(exc):
                raise
            log.warning(
                format_event(
                    "handler_error", screen=classification.screen.value, error=_error_text(exc)
                )
            )

    def _paused_by_lock(self, now: float) -> bool:
        """Whether this tick is skipped because the Windows session is locked.

        While it is locked nothing is captured, sent or restarted, and the watchdog sees
        no tick, so no symptom ages: its observation starts afresh after the unlock.
        """
        state = None if self._lock_state is None else self._lock_state()
        if state is not None and state.locked:
            self._enter_lock(now, state.detail)
            return True
        if self.locked_since is not None:
            log.info(format_event("session_unlocked", locked_s=float(now - self.locked_since)))
            self.locked_since = None
            self._look_afresh(now)
        return False

    def _look_afresh(self, now: float) -> None:
        """Nothing seen before a pause counts: frame, screen and its age, symptoms."""
        self._last_digest = self._last_screen = self.state.screen_since = None
        self.watchdog.settle(now)
        self.screen_wait.afresh(now)

    def _enter_lock(self, now: float, detail: str) -> None:
        if self.locked_since is None:
            self.locked_since = now
            log.warning(format_event("session_locked", detail=detail))

    def _mirror_counters(self) -> None:
        self.state.consecutive_game_restarts = self.watchdog.game_restarts
        self.state.consecutive_emulator_restarts = self.watchdog.emulator_restarts

    def _restart_game(self) -> None:
        if self._game is None:
            raise DeviceNotFound("the game cannot be restarted without an adb device")
        self._game.restart()

    def _restart_emulator(self) -> None:
        require_way_back(self._session)  # before the device is dropped: the game may stay open
        self._drop_device()
        self._session.stop()
        self._session.start()
        self._connect()
        assert self._game is not None
        self._game.launch()

    def _restart_for_dialog(self, now: float) -> None:
        """Close and start the game again for a tapped dialog that stays (``dialog_restart``):
        the window backend like ``cocbot stop`` + ``cocbot start`` (a session restart), the
        emulator backend the game app. Past the hourly cap ``WatchdogGaveUp``."""
        if not self.dialog_restart.begin(self.state, now, dry_run=self._dry_run):
            return  # a dry run only logs it; the watchdog goes on as without it
        try:
            window = self._config.bot.backend == "window"
            (self._restart_emulator if window else self._restart_game)()
        except BotError as exc:
            if is_fatal(exc):
                raise
            if self.screen_wait.enter(self._clock(), exc):
                self.dialog_restart.take_back()
            else:
                log.warning(format_event("game_restart_failed", error=_error_text(exc)))
        else:
            self.state.total_game_restarts += 1
            self.state.last_recovery_at = self._clock()
        self._last_digest = None
        self.watchdog.settle(self._clock())

    def _recover(self, decision: Decision) -> None:
        """Carry out ``decision``; a failed step escalates at once to the next one."""
        limits = self._config.watchdog
        if self.screen_wait.holds(self._clock()):
            self.watchdog.take_back(self._clock())
            return
        while True:
            assert decision.symptom is not None
            symptom = decision.symptom
            self._mirror_counters()
            log.warning(
                format_event(
                    "escalation",
                    symptom=symptom.value,
                    duration_s=float(decision.duration_s),
                    action=decision.action.value,
                    game_restarts=f"{decision.game_restarts}/{limits.max_game_restarts}",
                    emulator_restarts=(
                        f"{decision.emulator_restarts}/{limits.max_emulator_restarts}"
                    ),
                )
            )
            if self._dry_run and decision.action is not Action.GIVE_UP:
                if decision.action is Action.RESTART_GAME:
                    self._attempted_game_restarts += 1
                else:
                    self._attempted_emulator_restarts += 1
                self.watchdog.settle(self._clock())
                log.info(format_event("dry_recovery", action=decision.action.value))
                return
            if decision.action is Action.GIVE_UP:
                # Nothing is stopped or changed here: game and emulator stay as they are.
                message = (
                    f"watchdog gave up: {symptom.value} persisted after "
                    f"{self._attempted_game_restarts} game restart(s) and "
                    f"{self._attempted_emulator_restarts} emulator restart(s)"
                )
                if self._dry_run:
                    message += " (dry run: none of them was carried out)"
                log.error(format_event("give_up", symptom=symptom.value, error=message))
                raise WatchdogGaveUp(message)
            started = self._clock()
            try:
                if decision.action is Action.RESTART_GAME:
                    self._attempted_game_restarts += 1
                    self._restart_game()
                else:
                    self._attempted_emulator_restarts += 1
                    self._restart_emulator()
            except BotError as exc:
                if isinstance(exc, WindowMinimized):  # no further restart would help
                    self.minimized.enter(self._clock(), exc)
                    return
                if is_fatal(exc):
                    raise
                if self.screen_wait.enter(self._clock(), exc):
                    self.watchdog.take_back(self._clock())
                    return
                log.warning(
                    format_event(
                        "recovery_failed", action=decision.action.value, error=_error_text(exc)
                    )
                )
                if self._device is None:
                    # Without a device a game restart cannot work: go on with the emulator.
                    symptom = Symptom.DEVICE_LOST
                elif symptom is Symptom.DEVICE_LOST:
                    # The device is back (the emulator restart got that far) and only the
                    # game failed to come up: that is a matter for a game restart.
                    symptom = Symptom.NOT_FOREGROUND
                decision = self.watchdog.escalate(symptom, self._clock(), decision.duration_s)
                continue
            finished = self._clock()
            self.screen_wait.leave()
            if decision.action is Action.RESTART_GAME:
                self.state.total_game_restarts += 1
            else:
                self.state.total_emulator_restarts += 1
            self.state.last_recovery_at = finished
            self._last_digest = None
            self.watchdog.settle(finished)
            log.info(
                format_event("recovered", action=decision.action.value, took_s=finished - started)
            )
            return

    def log_stop(self, reason: str) -> None:
        log.info(format_event("stop", reason=reason, ticks=self.ticks))

    def run(self, max_ticks: int | None = None) -> None:
        """Start up and loop until ``max_ticks`` is reached. Ctrl+C is left to the caller."""
        self.startup()
        cfg = self._config.supervisor
        while max_ticks is None or self.ticks < max_ticks:
            if self._control is not None:
                idle = self.locked_since is not None or self.minimized.active
                step = self._control.step(self._clock(), idle=idle)
                if step is Step.STOP:
                    self.log_stop("control")
                    return
                if step is Step.PAUSED:
                    self._sleep(PAUSE_POLL_S)
                    continue
                if step is Step.RESUMED:
                    self._look_afresh(self._clock())
            self.tick()
            self.ticks += 1
            self._sleep(cfg.tick_interval_s if self.locked_since is None else cfg.lock_poll_s)
        self.log_stop("max_ticks")
