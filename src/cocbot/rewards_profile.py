"""The achievements behind the profile picture: open, claim, close.

A1 the picture's red badge is on two looks of the plain village: tap it; the profile is
   known by its red X and the tab "My Profile" in front (no other tab is ever tapped);
A2 without a red badge on that tab nothing waits here (the picture also counts messages);
A3 the first whole "Claim Reward", seen twice at the same place: note it, tap it; it worked
   when the button is gone or the number of the tab's badge is another one (the next step
   of the same achievement can wait already);
A4 no button: swipe the list, until it does not move or the badge is gone;
A5 the X, and the village is proven.

What an achievement gives (gems, experience) is received; nothing is ever paid here.
"""

import cv2
import numpy as np

from cocbot.geometry import Frame, Point
from cocbot.rewards_hand import LOOK_S, Hand, near
from cocbot.rewards_layout import PROFILE_BADGE, PROFILE_POINT
from cocbot.rewards_vision import (
    achievement_claims,
    badge,
    list_strip,
    profile_shown,
    tab_badge,
)

KIND = "achievement"
CLAIM_S = 6.0
BUTTON_PX = 12
# Mean difference of the tab's badge from which its number is another one (equal: 0..2).
OTHER_NUMBER = 5.0


def _first_claim(frame: Frame) -> Point | None:
    claims = achievement_claims(frame) if profile_shown(frame) else []
    return claims[0] if claims else None


def _other_number(before: np.ndarray | None, now: np.ndarray | None) -> bool:
    if before is None or now is None:
        return before is not now
    return float(cv2.absdiff(before, now).mean()) >= OTHER_NUMBER


class ProfileVisit:
    def __init__(self, hand: Hand) -> None:
        self._hand = hand

    def waiting(self, frame: Frame) -> bool:
        return badge(frame, PROFILE_BADGE)

    def run(self) -> None:
        hand = self._hand
        if not self.waiting(hand.shot()):
            return

        def picture(frame: Frame) -> Point | None:
            plain = self.waiting(frame) and not hand.village_problem(frame)
            return PROFILE_POINT if plain else None

        if hand.press("profile_open", picture) is None:
            return
        frame, shown = hand.wait(profile_shown)
        if not shown:
            hand.lost(frame, "the profile did not open")
        # The list scrolls to the first reward by itself.
        hand.rest(list_strip)
        self._collect()
        hand.close("profile_x", profile_shown)

    def _collect(self) -> None:
        hand = self._hand
        while hand.left() > 0:
            frame, shown = hand.wait(profile_shown)
            if not shown:
                hand.lost(frame, "the profile is not shown any more")
            number = tab_badge(frame)
            if number is None:
                return
            if hand.dry:
                if self._look_only(frame):
                    return
            else:
                button = hand.press("achievement", _first_claim, claim=KIND)
                if button is not None:
                    self._prove(button, number)
                    continue
            if hand.tapper.left("list_scroll") <= 0 or not self._scroll():
                return

    def _look_only(self, frame: Frame) -> bool:
        count = len(achievement_claims(frame))
        if count:
            self._hand.would_claim(KIND, count)
        return count > 0

    def _prove(self, button: Point, number: np.ndarray) -> None:
        def gone(frame: Frame) -> bool:
            if not profile_shown(frame):
                return False
            stays = any(near(claim, button, BUTTON_PX) for claim in achievement_claims(frame))
            return not stays or _other_number(number, tab_badge(frame))

        frame, done = self._hand.wait(gone, CLAIM_S)
        if not done:
            self._hand.lost(frame, "the achievement was not seen to be claimed")
        self._hand.claimed(KIND)
        self._hand.sleep(LOOK_S)

    def _scroll(self) -> bool:
        hand = self._hand
        frame, shown = hand.wait(profile_shown)
        if not shown:
            hand.lost(frame, "the profile is not shown any more")
        before = list_strip(frame)
        hand.tapper.swipe("list_scroll")
        return not hand.rest(list_strip).same(before)
