"""Restart of the game when a dialog that the bot taps stays.

Seen live: the "Anyone there? You have been disconnected due to inactivity" dialog stayed
for minutes while its RELOAD GAME button was tapped again and again; only closing the game
window and starting it again (``cocbot stop`` + ``cocbot start``) brought the village
back. ``DialogRestart.due`` is asked on every tick before the screen's handler runs: the
screen is still the dialog that already got ``watchdog.dialog_restart_taps`` taps, the
first at least ``watchdog.dialog_restart_s`` ago. ``DialogRestart.begin`` logs
``event=game_restart why=dialog_stuck`` and keeps the cap of
``watchdog.max_dialog_restarts_per_hour``: a restart beyond it stops the run with
``WatchdogGaveUp``. The supervisor carries the restart out.
"""

import logging
from collections import deque

from cocbot.errors import WatchdogGaveUp
from cocbot.left_open import CLOSE_AT
from cocbot.state import GameState, Screen
from cocbot.watchdog_config import WatchdogConfig

log = logging.getLogger("cocbot.supervisor")

# The screens whose one button a dialog handler taps (``handlers.make_dialog_tap_handler``).
DIALOG_SCREENS = (
    Screen.DISCONNECTED,
    Screen.CONNECTION_LOST,
    Screen.RATE_DIALOG,
    Screen.NOTIFICATION_POPUP,
    Screen.WELCOME_BACK,
    Screen.ATTACKED,
    Screen.POPUP,
)
# On the unknown screen only ``stray_window`` taps, and only the X of a window; the
# others are closed by ``left_open``.
_TAPPED_SCREENS = (*DIALOG_SCREENS, Screen.UNKNOWN, *CLOSE_AT)
HOUR_S = 3600.0


class DialogRestart:
    """When a tapped dialog that stays gets the game restarted, and how often it may."""

    def __init__(self, cfg: WatchdogConfig) -> None:
        self._cfg = cfg
        # When the restarts of the last hour began.
        self._restarts: deque[float] = deque()

    def due(self, state: GameState, now: float) -> bool:
        """Whether the dialog on screen stayed after enough taps over enough time."""
        taps = self._cfg.dialog_restart_taps
        first = state.dialog_first_tap_at
        return (
            taps > 0
            and state.screen in _TAPPED_SCREENS
            and state.dialog_taps >= taps
            and first is not None
            and now - first >= self._cfg.dialog_restart_s
        )

    def take_back(self) -> None:
        """The last restart was not carried out."""
        self._restarts.pop()

    def begin(self, state: GameState, now: float, *, dry_run: bool = False) -> bool:
        """Log the restart that is due; return whether it is to be carried out.

        It is counted against the hourly cap, and one past the cap raises
        ``WatchdogGaveUp``. A dry run only logs it: nothing is counted or carried out. The
        taps of the dialog are forgotten either way: a dialog that comes back after the
        restart gets taps of its own before the next one.
        """
        from cocbot.supervisor import format_event  # the supervisor imports this module

        while self._restarts and now - self._restarts[0] >= HOUR_S:
            self._restarts.popleft()
        cap = self._cfg.max_dialog_restarts_per_hour
        screen = state.screen.value
        first = state.dialog_first_tap_at
        age_s = 0.0 if first is None else float(now - first)
        if not dry_run and len(self._restarts) >= cap:
            message = (
                f"the {screen} dialog stayed after {state.dialog_taps} tap(s) in {age_s:.0f} s "
                f"and the game was already restarted {cap} time(s) in the last hour for a "
                "dialog that stayed; stopping the run: look at the game window by hand"
            )
            log.error(format_event("give_up", symptom="dialog_stuck", error=message))
            raise WatchdogGaveUp(message)
        if not dry_run:
            self._restarts.append(float(now))
        log.warning(
            format_event(
                "game_restart",
                why="dialog_stuck",
                screen=screen,
                taps=state.dialog_taps,
                age_s=age_s,
                restarts=f"{len(self._restarts)}/{cap}",
                dry_run=dry_run,
            )
        )
        state.forget_dialog_taps()
        return not dry_run
