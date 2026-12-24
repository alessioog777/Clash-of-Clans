"""The loot cart above the village: select it, "Collect" when it is worth it, deselect.

C1 gold and elixir are read; with both storages full (``farm.full_fraction``) nothing is
   tapped. Without a capacity in ``[farm]`` nobody knows what room there is: no cart;
C2 the cart is where the view says it is (``view_fit``; without a view the village is zoomed
   out once), with its label "Collect", on two looks: tap it;
C3 its bar shows "Loot Cart" and one "Collect"; the label shows what is in it;
C4 worth it (``cart_worth``): gold or elixir is low, or everything fits. What does not fit
   stays in the cart, but each time counts as one of the uses of a running treat;
C5 the button, seen twice: note it, tap it; a storage must grow;
C6 open grass is tapped until no bar is shown.
"""

import logging
from collections.abc import Mapping

from cocbot.collect import CollectLayout
from cocbot.config import Config
from cocbot.errors import UpgradeError
from cocbot.farm_config import STORAGE_NAMES, FarmConfig
from cocbot.geometry import Frame, Point
from cocbot.rewards_amount import cart_amounts
from cocbot.rewards_hand import LOOK_S, Hand
from cocbot.rewards_result import Refused, RewardEnd, RewardStatus
from cocbot.rewards_vision import cart_button, cart_place, find_cart
from cocbot.supervisor import format_event
from cocbot.upgrade_free_grass import free_at, free_grass
from cocbot.upgrade_layout import map_point_problem
from cocbot.upgrade_zoom import NotZoomed, Passing, ZoomOut

log = logging.getLogger("cocbot.rewards")

KIND = "loot_cart"
GROW_S = 8.0
DESELECT_TRIES = 3
LOOT = ("gold", "elixir")

Hud = Mapping[str, int | None]


def cart_possible(hud: Hud, farm: FarmConfig) -> str:
    """ "" when looking into the cart can pay; else why not."""
    known = [name for name in LOOT if farm.capacity(name) > 0]
    if not known:
        return "no capacity of gold or elixir in [farm]"
    unread = [name for name in known if hud.get(name) is None]
    if unread:
        return f"not readable: {', '.join(unread)}"
    if all((hud[name] or 0) >= farm.full_fraction * farm.capacity(name) for name in known):
        return "the storages are full"
    return ""


def cart_worth(
    hud: Hud, amounts: Mapping[str, int] | None, farm: FarmConfig, max_share: float
) -> str:
    """Why the cart is worth emptying now; "" when it is not. ``amounts``: what it holds
    at most (None: not read, then only a low storage counts)."""
    for name in LOOT:
        capacity, value = farm.capacity(name), hud.get(name)
        inside = amounts is None or amounts.get(name, 0) > 0
        if capacity > 0 and value is not None and inside and value <= max_share * capacity:
            return f"{name} is low"
    if not amounts:
        return ""
    for name, amount in amounts.items():
        value = hud.get(name)
        if value is None or value + amount > farm.capacity(name):
            return ""
    return "everything fits"


class CartVisit:
    def __init__(self, hand: Hand, config: Config, collect: CollectLayout) -> None:
        self._hand = hand
        self._farm = config.farm
        self._share = config.rewards.cart_max_share
        self._collect = collect

    def run(self) -> None:
        hand = self._hand
        frame = hand.shot()
        why = hand.village_problem(frame) or cart_possible(hand.read_hud(frame), self._farm)
        if why:
            log.info(format_event("rewards_cart_skipped", why=why))
            return
        fit = hand.eyes.view(frame)
        if not fit.ok:
            frame = self._zoom_out()
            fit = hand.eyes.view(frame)
            if not fit.ok:
                log.info(format_event("rewards_cart_skipped", why=fit.reason))
                return
        place = cart_place(fit)

        def cart(shot: Frame) -> Point | None:
            return None if hand.village_problem(shot) else find_cart(shot, place)

        seen = cart(frame)
        if seen is None:
            log.info(format_event("rewards_cart_skipped", why="no cart"))
            return
        problem = self._out_of_reach(seen)
        if problem:
            log.info(format_event("rewards_cart_skipped", why=problem))
            return
        # Set before the tap: an error out of it may leave the bar open.
        hand.selected = True
        tapped = hand.press("cart", cart)
        if tapped is None:
            hand.selected = False
            return
        self._bar(tapped)
        self.deselect()

    def _out_of_reach(self, point: Point) -> str:
        return map_point_problem(
            point, self._collect.safe_region, self._collect.exclusions, nothing_selected=True
        )

    def _zoom_out(self) -> Frame:
        hand = self._hand

        def stuck(frame: Frame, why: str) -> None:
            hand.lost(frame, why)

        zoom = ZoomOut(
            hand.eyes, hand.device, hand.device.size, hand.sleep, hand.clock, stuck  # type: ignore[arg-type]
        )  # fmt: skip
        try:
            why = zoom.run()
        except (NotZoomed, Passing, UpgradeError) as exc:
            raise Refused(f"zoom-out: {exc}") from exc
        finally:
            hand.tapper.zoomed(len(hand.eyes.taps))
        if why:
            raise Refused(f"zoom-out: {why}")
        return hand.shot()

    def _button(self, frame: Frame) -> Point | None:
        return None if self._hand.village_problem(frame, selected=True) else cart_button(frame)

    def _bar(self, cart: Point) -> None:
        """C3 to C5."""
        hand = self._hand
        frame, shown = hand.wait(lambda shot: self._button(shot) is not None)
        if not shown:
            self.deselect()
            hand.save(frame, "rewards_unexpected")
            raise Refused("the bar of the loot cart is not shown")
        amounts, before = cart_amounts(frame, cart), hand.read_hud(frame)
        worth = cart_worth(before, amounts, self._farm, self._share)
        shown_amounts = {name: (amounts or {}).get(name, "?") for name in STORAGE_NAMES}
        log.info(format_event("rewards_cart", worth=worth or "no", **shown_amounts))
        if not worth:
            return
        if hand.dry:
            hand.would_claim(KIND)
            return
        if hand.press("cart_collect", self._button, claim=KIND) is None:
            return

        def grew(shot: Frame) -> bool:
            now = hand.read_hud(shot)
            pairs = [(before.get(name), now.get(name)) for name in STORAGE_NAMES]
            return any(a is not None and b is not None and b > a for a, b in pairs)

        frame, done = hand.wait(grew, GROW_S)
        if not done:
            self.deselect()
            hand.save(frame, "rewards_unexpected")
            raise Refused("no storage grew after Collect")
        hand.claimed(KIND)

    def deselect(self) -> None:
        """C6. ``stuck`` when a bar stays: other routines must not meet it. ``skipped`` when a
        popup is over it."""
        if not self.tidy():
            self._hand.passing("something came over the selected cart")
            frame = self._hand.shot()
            self._hand.save(frame, "rewards_unexpected")
            why = self._hand.village_problem(frame) or "not at rest"
            raise RewardEnd(RewardStatus.STUCK, f"the selection stayed: {why}")

    def tidy(self) -> bool:
        """Tap open grass until no bar is shown; whether the plain village is shown."""
        hand = self._hand
        safe, exclusions = self._collect.safe_region, self._collect.exclusions
        for _ in range(DESELECT_TRIES):
            frame, plain = hand.wait(lambda shot: not hand.village_problem(shot), 2 * LOOK_S)
            if plain:
                hand.selected = False
                return True
            spot = free_grass(frame, safe, exclusions)
            if spot is None:
                continue

            def grass(shot: Frame, spot: Point = spot) -> Point | None:
                barred = not hand.village_problem(shot, selected=True)
                return spot if barred and free_at(shot, spot) else None

            hand.press("deselect", grass)
        _, plain = hand.wait(lambda shot: not hand.village_problem(shot), 2 * LOOK_S)
        hand.selected = not plain
        return plain
