"""The season or event pass: open it, claim the green cards of the lower row, close it.

P1 the button (its shield) with a red badge is on two looks of the plain village: tap it;
   the pass is known by its red X and its tab "Pass Rewards", never by the season's name;
P2 the first whole "Claim!" on a green card, seen twice at the same place: note it, tap it;
P3 until the card is seen without its "Claim!": tap a chest while hammers are left under
   it, tap the green "Continue" of what it held; anything else is waited for;
P4 no whole "Claim!" left: swipe to the earlier cards, until the track does not move;
P5 the X, and the village is proven.

A card half under the panel on the left has no whole word: it comes free with the swipe.
A full storage is no reason to wait: rewards of the pass go over the capacity.
"""

from cocbot import scaled
from cocbot.geometry import Frame, Point
from cocbot.rewards_hand import LOOK_S, Hand, near
from cocbot.rewards_layout import CHEST_POINT, CONTINUE_POINT, PASS_CLAIM_MORE, PASS_POINT
from cocbot.rewards_vision import (
    chest_shown,
    continue_shown,
    pass_claims,
    pass_shown,
    pass_waits,
    track_strip,
)

KIND = "pass_card"
# From the last input until something known must show, in seconds.
QUIET_S = 10.0
# Chest and "Continue" taps for one card.
MAX_CHEST_TAPS = 12
# Looks in a row that show the pass without the card: a chest opens a moment later.
CLEAR_LOOKS = 3
CARD_PX = 40


def _claims(frame: Frame, more: bool) -> list[Point]:
    """The claims of the row, or (``more``) of its right end shown below it on 16:9."""
    claims = pass_claims(frame) if pass_shown(frame) else []
    return [claim for claim in claims if (claim.y >= PASS_CLAIM_MORE.y) is more]


def _first_claim(frame: Frame) -> Point | None:
    return next(iter(_claims(frame, False)), None)


def _first_more(frame: Frame) -> Point | None:
    return next(iter(_claims(frame, True)), None)


class PassVisit:
    def __init__(self, hand: Hand) -> None:
        self._hand = hand

    def waiting(self, frame: Frame) -> bool:
        return pass_waits(frame)

    def run(self) -> None:
        hand = self._hand
        if not self.waiting(hand.shot()):
            return

        def button(frame: Frame) -> Point | None:
            return PASS_POINT if self.waiting(frame) and not hand.village_problem(frame) else None

        if hand.press("pass_open", button) is None:
            return
        frame, shown = hand.wait(pass_shown)
        if not shown:
            hand.lost(frame, "the pass did not open")
        if hand.dry:
            count = len(pass_claims(frame))
            if count:
                hand.would_claim(KIND, count)
        else:
            self._collect()
        hand.close("pass_x", pass_shown)

    def _collect(self) -> None:
        hand = self._hand
        while hand.left() > 0:
            self._settle(None)  # a chest that opened late
            card = hand.press("pass_claim", _first_claim, claim=KIND)
            if card is None and scaled.wide():
                card = hand.press("pass_claim_more", _first_more, claim=KIND)
            if card is not None:
                self._settle(card)
                hand.claimed(KIND)
            elif hand.tapper.left("pass_scroll") <= 0 or not self._scroll():
                break
        self._settle(None)

    def _settle(self, card: Point | None) -> None:
        """P3: until the pass is shown without a "Claim!" at ``card``."""
        hand = self._hand
        taps = clear = 0
        deadline = hand.clock() + QUIET_S
        while True:
            frame = hand.shot()
            kind = ""
            if pass_shown(frame):
                stays = card is not None and any(
                    near(claim, card, CARD_PX) for claim in pass_claims(frame)
                )
                clear = 0 if stays else clear + 1
                if clear >= CLEAR_LOOKS:
                    return
            else:
                clear = 0
                kind = "chest" if chest_shown(frame) else "continue" * continue_shown(frame)
            if kind and taps < MAX_CHEST_TAPS and self._forward(kind):
                taps += 1
                deadline = hand.clock() + QUIET_S
            if hand.clock() >= deadline:
                hand.lost(frame, "the card was not seen to be claimed")
            hand.sleep(LOOK_S)

    def _forward(self, kind: str) -> bool:
        def chest(frame: Frame) -> Point | None:
            return CHEST_POINT if chest_shown(frame) else None

        def go_on(frame: Frame) -> Point | None:
            return CONTINUE_POINT if continue_shown(frame) else None

        return self._hand.press(kind, chest if kind == "chest" else go_on) is not None

    def _scroll(self) -> bool:
        """P4: whether the track moved."""
        hand = self._hand
        frame, shown = hand.wait(pass_shown)
        if not shown:
            hand.lost(frame, "the pass is not shown any more")
        before = track_strip(frame)
        hand.tapper.swipe("pass_scroll")
        return not hand.rest(track_strip).same(before)
