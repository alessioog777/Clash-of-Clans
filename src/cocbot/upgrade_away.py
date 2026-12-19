"""A wall call that finds the game away from the village before it sent any input.

The supervisor deals with these screens on its next tick (it taps a disconnect's
"Reload" or a popup's close, waits out a load, closes a stray upgrade dialog, ...): the
call ends ``skipped`` and upgrading goes on (live 19.12.: the "Anyone there?" dialog of
an idle game stopped upgrading for the run as ``stuck``). An unknown screen, or any
screen after input was sent, stays ``stuck``.
"""

from collections.abc import Sequence

from cocbot.state import Screen
from cocbot.supervisor import _TRANSIENT_SCREENS

# The screens the supervisor handles by itself, besides the village.
AWAY_SCREENS = frozenset(_TRANSIENT_SCREENS) | {Screen.SYSTEM_DIALOG}


class Away(Exception):
    """The game is on a screen the supervisor handles, and nothing was sent yet."""


def check_away(screen: Screen, sent: Sequence[object]) -> None:
    """Raise ``Away`` for a screen of ``AWAY_SCREENS`` while ``sent`` (the call's input
    so far) is empty; return otherwise (the caller treats the screen as stuck)."""
    if screen in AWAY_SCREENS and not sent:
        raise Away(f"the screen is {screen.value}, not the village (no input was sent)")
