"""The search for an opponent after "Find Now!": the clouds with the words "Searching for
opponents..." and a red "Cancel".

Live 27.12.2026: the game stayed there for more than three minutes; "Cancel" led back to the
night village at once. ``find_base`` waits ``FIND_S`` and then cancels. An opponent may appear
in that very moment: whatever comes after the tap decides, a base that is shown is fought.
"""

import logging

from cocbot.night_hand import NightHand
from cocbot.night_vision import search_page
from cocbot.state import Screen
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.night")

FIND_S = 60.0
# After a tap on "Cancel", or when the page has just gone.
CANCEL_S = 10.0
MAX_CANCELS = 3
# A tap that came too late may have put a troop down: then the battle runs already.
BASES = (Screen.NIGHT_SCOUT, Screen.NIGHT_BATTLE)
VILLAGE = (Screen.NIGHT_VILLAGE, Screen.NIGHT_STAR_BONUS)


def find_base(hand: NightHand) -> bool:
    """True: a base to attack is shown. False: none was found, the search is cancelled and the
    night village is back. Anything else ends the trip."""
    frame, there = hand.wait_screen(Screen.NIGHT_SCOUT, timeout_s=FIND_S)
    if there:
        return True
    cancelled = False
    for _ in range(MAX_CANCELS):
        # Seen on two more fresh frames, the second right before the tap.
        if hand.press("search_cancel", search_page) is not None:
            cancelled = True
            log.warning(format_event("night_search_cancelled", after_s=FIND_S))
        # Without a tap the page has just gone: only a base counts then.
        wanted = (*BASES, *VILLAGE) if cancelled else BASES
        frame, there = hand.wait_screen(*wanted, timeout_s=CANCEL_S)
        if there:
            return hand.screen(frame) in BASES
        if search_page(frame) is None:
            break
    hand.lost(frame, "no village to attack was found")
