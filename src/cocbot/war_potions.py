"""A Hero Potion and a Power Potion right before a real attack of the war.

There are only two attacks per war, so both are taken for each of them when the bag has them
(29.12.2026: Grand Warden 35 -> 90, Dragon Duke 8 -> 30, Electro Dragon 9 -> 10; 100 % on town hall
19 and in the war). One that was taken less than ``GOOD_S`` ago still helps and is not taken again.

The taps are those of ``items_flow``: only the blue button that costs one potion, never gems.
Whatever goes wrong here does not give the attack up: ``AttackHand`` goes on from the village, and
when that is not shown it stops by itself.
"""

import logging
from collections.abc import Callable

from cocbot.device import Device
from cocbot.events import format_event
from cocbot.items_flow import GOES_ON, ItemsFlow
from cocbot.items_state import PotionLog
from cocbot.night_hand import Saver
from cocbot.state import Screen
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.war")

POTIONS = ("hero_potion", "power_potion")
# They run an hour. The way to the base, its questions and the battle take up to ten minutes.
GOOD_S = 50 * 60.0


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
            lambda frame: classifier.classify(frame).screen is Screen.VILLAGE,
            dry_run=False,
            dump=save,
            sleep=sleep,
            clock=clock,
            before_use=used.record,
        )
        result = flow.use_item(item)
        log.info(
            format_event(
                "war_potion", item=item, status=result.status.value, reason=result.reason or "-"
            )
        )
        if result.status not in GOES_ON:
            return
