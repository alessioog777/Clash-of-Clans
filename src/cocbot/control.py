"""``cocbot run`` obeys the panel: pause, resume and stop between two routines.

A request (``control_files``) is read before every tick and carried out only when no
routine is in the middle of something: a fresh frame shows a screen on which nothing of the
bot is open (``SAFE_SCREENS``), and the handler of that screen is not called any more. On
any other screen the handlers go on (a stray menu is closed, a battle comes home); after
``GRACE_S`` the request is carried out anyway, because such a screen is stuck. While the
Windows session is locked or the window is minimized nothing can be sent: no waiting then.

A paused run captures and sends nothing and gives the watchdog no tick, so the game is not
restarted for it. Problems with the files are logged and never end the run.
"""

import argparse
import logging
import os
import time
from collections.abc import Callable
from dataclasses import replace
from enum import Enum
from pathlib import Path
from types import TracebackType

from cocbot.control_files import (
    ONCE_REASON,
    RUN_SWITCHES,
    ControlAction,
    ControlRequest,
    Phase,
    RunState,
    new_id,
    read_request,
    write_state,
)
from cocbot.events import error_text, format_event
from cocbot.state import Screen

log = logging.getLogger("cocbot.control")

# Pause between two looks at the control file while the run is paused, in seconds.
PAUSE_POLL_S = 1.0
# So long a request waits for a screen on which nothing is open, in seconds. A battle ends
# by itself in less.
GRACE_S = 300.0
SAFE_SCREENS = frozenset(
    {
        Screen.VILLAGE,
        Screen.LOADING,
        Screen.DISCONNECTED,
        Screen.CONNECTION_LOST,
        Screen.SYSTEM_DIALOG,
    }
)


class Step(Enum):
    """What the main loop does next."""

    TICK = "tick"
    # The first tick after a pause: everything seen before it is out of date.
    RESUMED = "resumed"
    PAUSED = "paused"
    STOP = "stop"


class RunControl:
    """One instance lives for one run; a context manager around ``Supervisor.run``."""

    def __init__(
        self,
        directory: Path,
        *,
        attack: bool = False,
        night: bool = False,
        dry_run: bool = False,
        war: bool = False,
        args: str | None = None,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self._directory = directory
        self.state = RunState(
            run_id=new_id(),
            pid=os.getpid(),
            since=wall_clock(),
            attack=attack,
            night=night,
            dry_run=dry_run,
            phase=Phase.STARTING,
            war=war,
            args=args,
        )
        self._reason = ""
        # ``cocbot run --once``: how the one attack ended, "" while it is still to come.
        self.ended: Callable[[], str] = lambda: ""
        # What the reason of such an end begins with (``--ranked`` has its own).
        self.end_reason = ONCE_REASON
        self._pending: ControlRequest | None = None
        self._pending_since = 0.0
        self._stop = False
        self._unsaved = False

    def __enter__(self) -> "RunControl":
        self._save()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if exc is None:
            reason = self._reason or ("control" if self._stop else "max_ticks")
        elif isinstance(exc, KeyboardInterrupt):
            reason = "interrupt"
        else:
            reason = f"{type(exc).__name__}: {error_text(exc)}"
        self._update(phase=Phase.STOPPED, reason=reason)

    def step(self, now: float, *, idle: bool = False) -> Step:
        """Called before every tick. ``idle``: no input is possible at the moment."""
        paused = self.state.phase is Phase.PAUSED
        self._read(now)
        if self.state.phase is Phase.STARTING:
            self._update(phase=Phase.RUNNING)
        elif self._unsaved:
            self._save()
        if self._pending is not None:
            waited = now - self._pending_since
            if paused or idle or waited >= GRACE_S:
                self._carry_out(forced=not paused and not idle)
        if self._stop:
            return Step.STOP
        if self.state.phase is Phase.PAUSED:
            return Step.PAUSED
        return Step.RESUMED if paused else Step.TICK

    def holds(self, screen: Screen) -> bool:
        """Whether a request takes effect on this fresh ``screen``: no handler is called. A run
        with ``--once`` ends here too, once its attack is over and the village is shown."""
        if self._pending is None:
            return screen is Screen.VILLAGE and self._is_over()
        if screen not in SAFE_SCREENS:
            return False
        self._carry_out(forced=False)
        return self._stop or self.state.phase is Phase.PAUSED

    def _is_over(self) -> bool:
        end = self.ended()
        if end:
            self._reason, self._stop = f"{self.end_reason}{end}", True
        return bool(end)

    def asked_to_halt(self) -> bool:
        """Whether a pause or a stop waits for this run. For a routine in the middle of a
        long tick: it may end early. The request is carried out by ``step`` and ``holds``."""
        request = read_request(self._directory)
        if request is None or request.run_id != self.state.run_id:
            return False
        done = request.id == self.state.request_id and self.state.request_done
        return not done and request.action is not ControlAction.RESUME

    def finish(self, reason: str, now: float) -> None:
        """For a job that ends by itself (``cocbot war``): why it ended. A request that still
        waits is carried out by the end."""
        self.step(now, idle=True)
        self._reason = reason

    def _read(self, now: float) -> None:
        request = read_request(self._directory)
        if (
            request is None
            or request.run_id != self.state.run_id
            or request.id == self.state.request_id
        ):
            return
        log.info(
            format_event("control", action=request.action.value, status="received", id=request.id)
        )
        # The latest request counts: "resume" also takes back a stop that still waits.
        self._pending, self._pending_since = request, now
        self._update(request_id=request.id, request_done=False)
        if request.action is ControlAction.RESUME:
            self._carry_out(forced=False)

    def _carry_out(self, *, forced: bool) -> None:
        request, self._pending = self._pending, None
        assert request is not None
        self._stop = request.action is ControlAction.STOP
        paused = request.action is ControlAction.PAUSE
        log.info(
            format_event(
                "control",
                action=request.action.value,
                status="done",
                id=request.id,
                forced=forced,
            )
        )
        self._update(phase=Phase.PAUSED if paused else Phase.RUNNING, request_done=True)

    def _update(self, **changes: object) -> None:
        self.state = replace(self.state, **changes)  # type: ignore[arg-type]
        self._save()

    def _save(self) -> None:
        try:
            write_state(self._directory, self.state)
        except OSError as exc:
            if not self._unsaved:
                log.warning(format_event("control_state_failed", error=error_text(exc)))
            self._unsaved = True
        else:
            self._unsaved = False


def make_control(directory: Path, args: argparse.Namespace) -> RunControl:
    """The control of a ``cocbot run`` with these arguments."""
    given = [flag for flag in RUN_SWITCHES if getattr(args, flag[2:].replace("-", "_"), False)]
    return RunControl(
        directory,
        attack=bool(args.attack),
        night=bool(args.night),
        dry_run=bool(args.dry_run),
        args=" ".join(given),
    )
