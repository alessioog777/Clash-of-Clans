"""Collecting in the night village: the bubbles, the elixir cart, the free boost.

Everything here is free. A storage that is known to be full keeps its kind from being
collected, never the others. After every tap the bubble must be gone (the cart empty) and
no counter may have fallen: one that did ends the trip as ``UNVERIFIED``.
"""

import logging

from cocbot import scaled
from cocbot.geometry import Frame, Point
from cocbot.night_bubbles import CLOCK, ELIXIR, GEM, night_bubbles
from cocbot.night_hand import NightHand, near
from cocbot.night_result import NightEnd, NightStatus
from cocbot.night_travel import NightTravel
from cocbot.night_view import find_cart, outpost_shown
from cocbot.night_vision import (
    boost_close,
    boost_dialog,
    builders_free,
    cart_window,
    clock_bar,
    lab_free,
    night_resources,
    night_village_shown,
)
from cocbot.state import Resources, Screen
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.night")

# Finding bubbles takes a while: time for two looks.
BUBBLE_AIM_S = 10.0
GONE_S = 6.0
REST_S = 1.2
# One tap collects every building of a kind; a second one for a building out of its reach.
TAPS_PER_KIND = 2
OUTPOST_SWIPES = 2
SAME_BUBBLE_PX = 12
KINDS_IN_ORDER = (ELIXIR, "gold", GEM)


def fell(before: Resources, after: Resources) -> str:
    """The counter that is lower than before ("" when none is known to be)."""
    for name in ("gold", "elixir", "gems"):
        old, new = getattr(before, name), getattr(after, name)
        if old is not None and new is not None and new < old:
            return name
    return ""


class NightCollector:
    def __init__(self, hand: NightHand, travel: NightTravel) -> None:
        self.hand = hand
        self.travel = travel

    def _watch(self, before: Resources, what: str) -> None:
        after = night_resources(self.hand.frame())
        name = fell(before, after)
        if name:
            self.hand.save(self.hand.frame(), "night_counter_fell")
            raise NightEnd(NightStatus.UNVERIFIED, f"{name} fell while collecting {what}")

    def _collected(self, what: str) -> None:
        self.hand.result.collected.append(what)
        log.info(format_event("night_collected", kind=what))

    # -- bubbles ---------------------------------------------------------------------------
    def bubbles(self) -> None:
        """Both parts of the map. The view of the first part is back afterwards."""
        if not self.travel.restore_view():
            self.hand.note("bubbles: the view of the village was not found")
            return
        self._visible()
        self.outpost()

    def outpost(self) -> None:
        hand = self.hand
        if hand.tapper.left("to_outpost") <= 0 or hand.tapper.left("to_village") <= 0:
            return
        shown = False
        # One swipe is enough from some views only (live 24.12.).
        for _ in range(OUTPOST_SWIPES):
            if shown or hand.tapper.left("to_outpost") <= 0:
                break
            hand.tapper.swipe("to_outpost")
            hand.sleep(REST_S)
            frame = hand.frame()
            shown = outpost_shown(frame)
            if hand.screen(frame) is not Screen.NIGHT_VILLAGE:
                break  # never drag across a window
        if shown:
            self._visible()
        else:
            hand.note("bubbles: the outpost was not recognised")
        if not self.travel.restore_view():
            hand.lost(hand.frame(), "the view did not come back from the outpost")

    def _visible(self) -> None:
        amounts = night_resources(self.hand.frame())
        for kind in KINDS_IN_ORDER:
            if self.hand.config.full(kind, getattr(amounts, kind, None)):
                self.hand.note(f"bubbles: the {kind} storage is full")
                continue
            for _ in range(TAPS_PER_KIND):
                if not self._tap(kind):
                    break

    def _tap(self, kind: str) -> bool:
        """One bubble of ``kind``. False when there is none, or its tap did nothing."""
        hand = self.hand

        def find(frame: Frame) -> Point | None:
            if not night_village_shown(frame):
                return None
            return next((b.at for b in night_bubbles(frame, (kind,))), None)

        if hand.tapper.left("bubble") <= 0 or find(hand.frame()) is None:
            return False
        before = night_resources(hand.frame())
        at = hand.press("bubble", find, timeout_s=BUBBLE_AIM_S)
        if at is None:
            return False

        def gone(frame: Frame) -> bool:
            return night_village_shown(frame) and not any(
                near(bubble.at, at, SAME_BUBBLE_PX) for bubble in night_bubbles(frame, (kind,))
            )

        frame, done = hand.wait(gone, GONE_S)
        if hand.screen(frame) is not Screen.NIGHT_VILLAGE:
            hand.lost(frame, f"a tap on a {kind} bubble opened something")
        self._watch(before, kind)
        if not done:
            hand.note(f"bubbles: the {kind} bubble stayed")
            return False
        self._collected(kind)
        return True

    # -- the elixir cart -------------------------------------------------------------------
    def cart(self) -> None:
        hand = self.hand
        before = night_resources(hand.frame())
        if hand.config.full(ELIXIR, before.elixir):
            hand.note("elixir cart: the elixir storage is full")
            return
        if hand.tapper.left("cart") <= 0 or not self.travel.restore_view(find_cart):
            hand.note("elixir cart: not found")
            return
        if hand.press("cart", find_cart) is None:
            hand.note("elixir cart: not found")
            return
        frame, opened = hand.wait_screen(Screen.NIGHT_CART)
        if not opened:
            hand.lost(frame, "the elixir cart did not open")
        ready = lambda frame: seen.collect if (seen := cart_window(frame)) else None  # noqa: E731
        close = lambda frame: seen.close if (seen := cart_window(frame)) else None  # noqa: E731
        emptied = False
        if ready(hand.frame()) is not None and hand.press("cart_collect", ready) is not None:
            _, emptied = hand.wait(
                lambda frame: cart_window(frame) is None or ready(frame) is None, GONE_S
            )
        if hand.screen(hand.frame()) is Screen.NIGHT_CART:
            hand.close("x_cart", close, Screen.NIGHT_VILLAGE)
        frame, home = hand.wait_screen(Screen.NIGHT_VILLAGE)
        if not home:
            hand.lost(frame, "the elixir cart did not close")
        after = night_resources(hand.frame())
        self._watch(before, "the elixir cart")
        known = before.elixir is not None and after.elixir is not None
        # The button may stay green when it is empty: the counter is the better witness.
        if (known and after.elixir > before.elixir) or (not known and emptied):
            self._collected("cart")

    # -- the clock tower -------------------------------------------------------------------
    def clock_tower(self) -> None:
        """The free boost, while a builder or the laboratory works. Never a hammer or a
        potion: the one button tapped is found by its words "Free Boost!"."""
        hand = self.hand
        if not hand.memory.boost_due() or not self.travel.restore_view():
            return

        def works(frame: Frame) -> bool:
            builders, lab = builders_free(frame), lab_free(frame)
            return (builders is not None and builders[0] < builders[1]) or (
                lab is not None and lab[0] < lab[1]
            )

        if not hand.wait(works, 1.0)[1]:
            hand.note("clock tower: nothing is being built")
            return
        clock = lambda frame: next(  # noqa: E731
            (b.at for b in night_bubbles(frame, (CLOCK,))), None
        )
        if clock(hand.frame()) is None:
            hand.note("clock tower: no free boost waits")
            return
        before = night_resources(hand.frame())
        if hand.press("clock", clock, timeout_s=BUBBLE_AIM_S) is None:
            return
        free = lambda frame: seen.free_boost if (seen := clock_bar(frame)) else None  # noqa: E731
        kind = "free_boost_wide" if scaled.wide() else "free_boost"
        if hand.press(kind, free) is None:
            hand.note("clock tower: its button Free Boost was not seen")
            return
        frame, opened = hand.wait_screen(Screen.NIGHT_BOOST_DIALOG)
        if not opened:
            hand.lost(frame, "the window Free Boost did not open")
        if hand.press("boost_go", boost_dialog, before=hand.memory.boosted) is None:
            hand.close("x_boost", boost_close, Screen.NIGHT_VILLAGE)
            return
        frame, done = hand.wait_screen(Screen.NIGHT_VILLAGE)
        if not done:
            hand.lost(frame, "the window Free Boost stayed")
        self._watch(before, "the boost")
        self._collected("boost")
