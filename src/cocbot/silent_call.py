"""A wall call that sent no input does not stop upgrading while the game is away.

The supervisor deals with the screens of ``AWAY_SCREENS`` on its next tick (it taps a
disconnect's "Reload" or a popup's close, waits out a load, closes a stray upgrade
dialog, ...). A call that met one of them before it sent anything, wherever in the call
(the start's two looks, the zoom-out's home check, a withheld first wheel turn, the end
check of a call that skipped), is kept as ``skipped`` and upgrading goes on (live
19.12.: the "Anyone there?" dialog of an idle game stopped upgrading for the run as
``stuck``).

A call that sent input, or one that left the game anywhere else (an unknown screen, the
village: something there did not go to plan), stops upgrading as before.
"""

import logging
from dataclasses import replace

from cocbot.device import Device
from cocbot.errors import BotError
from cocbot.state import Screen
from cocbot.supervisor import _TRANSIENT_SCREENS, format_event
from cocbot.upgrade import UpgradeResult, UpgradeStatus
from cocbot.vision import ScreenClassifier

log = logging.getLogger(__name__)

# The screens the supervisor handles by itself, besides the village.
AWAY_SCREENS = frozenset(_TRANSIENT_SCREENS) | {Screen.SYSTEM_DIALOG}

# Statuses that stop upgrading unless the call sent nothing and the game is only away.
_RETRIED = frozenset({UpgradeStatus.STUCK, UpgradeStatus.NOT_HOME, UpgradeStatus.ABORTED})


def retry_later(
    result: UpgradeResult, device: Device, classifier: ScreenClassifier
) -> UpgradeResult | None:
    """For a call that sent no input: the result to keep when upgrading goes on (a
    ``skipped`` one; the next tick classifies and settles again), None when the result
    takes its usual way (a stop for these statuses)."""
    if result.taps:
        return None
    if result.status is UpgradeStatus.SKIPPED:
        # Its own end check found the village: no look, no stop.
        return result
    if result.status not in _RETRIED:
        return None
    try:
        screen = classifier.classify(device.screenshot()).screen
    except BotError:
        return None
    if screen not in AWAY_SCREENS:
        return None
    why = f"the screen is {screen.value}, which the supervisor handles"
    log.info(format_event("upgrade_retry_later", status=result.status.value, why=why))
    reason = f"{result.reason or '-'}; no input was sent and {why}"
    return replace(result, status=UpgradeStatus.SKIPPED, reason=reason)
