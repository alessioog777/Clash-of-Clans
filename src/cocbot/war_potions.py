"""A Hero Potion and a Power Potion right before a real attack of the war.

There are only two attacks per war, so both are taken for each of them when the bag has them
(29.12.2026: Grand Warden 35 -> 90, Dragon Duke 8 -> 30, Electro Dragon 9 -> 10; 100 % on town hall
19 and in the war). One that was taken less than ``GOOD_S`` ago still helps and is not taken again.

The taps are those of ``items_flow``: only the blue button that costs one potion, never gems.
Whatever goes wrong here does not give the attack up: what stands open is closed by its X, and
``AttackHand`` goes on from the village; when that is not shown it stops by itself.
"""

import logging
from collections.abc import Callable, Sequence

from cocbot.device import Device
from cocbot.errors import BotError, SessionLocked, WindowMinimized
from cocbot.events import error_text, format_event
from cocbot.geometry import Frame, Point
from cocbot.items_confirm import confirm_shown
from cocbot.items_flow import GOES_ON, POLL_S, ItemsFlow
from cocbot.items_layout import BAG_X_POINT, CONFIRM_X_POINT, DIALOG_X_POINT
from cocbot.items_state import PotionLog
from cocbot.items_tap import ItemsTapper
from cocbot.items_vision import bag_shown, dialog_shown
from cocbot.night_hand import Saver
from cocbot.state import Screen
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.war")

POTIONS = ("hero_potion", "power_potion")
# They run an hour. The way to the base, its questions and the battle take up to ten minutes.
GOOD_S = 50 * 60.0
# So long the way back to the village may take: the game waits for a slow server.
CLOSE_S = 60.0
# The same X is tapped again only after so long: taps pile up while the game hangs.
AGAIN_S = 10.0


class _Halted(Exception):
    """Asked to stop before "Use"."""


def take_potions(
    device: Device,
    classifier: ScreenClassifier,
    used: PotionLog | None,
    *,
    save: Saver,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    halt: Callable[[], bool],
) -> None:
    """``used``: when the bot took which potion; None: none is to be taken."""
    if used is None:
        return

    def is_village(frame: Frame) -> bool:
        return classifier.classify(frame).screen is Screen.VILLAGE

    def before_use(item: str) -> None:
        if halt():
            raise _Halted
        used.record(item)

    for item in POTIONS:
        if halt():
            return
        now = clock()
        at = used.used_at(now).get(item)
        if at is not None and now - at < GOOD_S:
            log.info(format_event("war_potion", item=item, status="still_running"))
            continue
        flow = ItemsFlow(
            device,
            is_village,
            dry_run=False,
            dump=save,
            sleep=sleep,
            clock=clock,
            before_use=before_use,
        )
        good = False
        try:
            result = flow.use_item(item)
            status, reason, good = result.status.value, result.reason, result.status in GOES_ON
        except (SessionLocked, WindowMinimized):
            raise
        except _Halted:
            status, reason = "halted", "asked to stop"
        except BotError as exc:
            status, reason = "failed", error_text(exc)
        log.info(format_event("war_potion", item=item, status=status, reason=reason or "-"))
        if not good:
            home = _close(device, is_village, flow.tapper.taps[-1:], sleep=sleep, clock=clock)
            log.info(format_event("war_potion_closed", home=home))
            return


def _x_of(frame: Frame) -> tuple[str, Point] | None:
    """The X of what lies on top."""
    if confirm_shown(frame):
        return "confirm_x", CONFIRM_X_POINT
    if dialog_shown(frame):
        return "dialog_x", DIALOG_X_POINT
    return ("bag_x", BAG_X_POINT) if bag_shown(frame) else None


def _close(
    device: Device,
    is_village: Callable[[Frame], bool],
    just: Sequence[str],
    *,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> bool:
    """Close the windows of the backpack, each seen twice in a row, until the village is shown
    twice. ``just``: the tap sent right before. False: not within ``CLOSE_S``. A stop does not end
    it: nothing may stay open."""
    since, last = clock(), ""
    tapped = dict.fromkeys(just, since)
    while clock() - since < CLOSE_S:
        now = ""
        try:
            frame = device.screenshot()
            top = _x_of(frame)
            if top is not None:
                now = top[0]
                if now == last and clock() - tapped.get(now, since - AGAIN_S) >= AGAIN_S:
                    tapped[now] = clock()
                    ItemsTapper(device, sleep).tap(*top)
                    now = ""
            elif is_village(frame):
                now = "village"
                if now == last:
                    return True
        except (SessionLocked, WindowMinimized):
            raise
        except BotError as exc:
            log.info(format_event("war_potion_close", error=error_text(exc)))
        last = now
        sleep(POLL_S)
    return False
