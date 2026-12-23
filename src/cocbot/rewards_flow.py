"""One call of the rewards routine: loot cart, pass, achievements, from village to village.

R1 the plain village with nothing selected (else ``not_ready``, nothing sent) and its gems;
R2 each source that is switched on, while the limits leave a claim; one that met something
   unexpected and got back to the village (``Refused``) does not keep the others from
   running. The cart comes first: only its loot has to fit;
R3 the plain village again, and no gem less than before (``danger``: the routine stops).
"""

import logging

from cocbot.collect import CollectLayout
from cocbot.config import Config
from cocbot.rewards_cart import CartVisit
from cocbot.rewards_hand import LOOK_S, OPEN_S, Hand
from cocbot.rewards_pass import PassVisit
from cocbot.rewards_profile import ProfileVisit
from cocbot.rewards_result import Refused, RewardEnd, RewardResult, RewardStatus
from cocbot.rewards_tap import DryStop
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.rewards")

START_S = 3 * LOOK_S


class RewardFlow:
    def __init__(self, hand: Hand, config: Config, collect: CollectLayout) -> None:
        self._hand = hand
        self._cart = CartVisit(hand, config, collect)
        cfg = config.rewards
        sources = (
            ("loot_cart", cfg.loot_cart, self._cart),
            ("season_pass", cfg.season_pass, PassVisit(hand)),
            ("achievements", cfg.achievements, ProfileVisit(hand)),
        )
        self._sources = [(name, visit) for name, on, visit in sources if on]
        self._refused: list[str] = []

    @property
    def selected(self) -> bool:
        """Whether the bar of the cart may still be open."""
        return self._hand.selected

    @property
    def taps(self) -> tuple[str, ...]:
        """What was sent so far (also after an error)."""
        return tuple(self._hand.tapper.sent)

    def run(self) -> RewardResult:
        result = self._hand.result
        try:
            self._call()
            result.status = self._verdict()
            result.reason = "; ".join(self._refused)
        except RewardEnd as end:
            result.status, result.reason = end.status, end.reason
        except DryStop as stop:
            self._hand.selected = False
            result.status = RewardStatus.DRY_RUN
            result.reason = f"dry run: {stop} was not sent"
        result.taps = list(self.taps)
        log.info(
            format_event(
                "rewards_end",
                status=result.status.value,
                claimed=",".join(result.claimed) or "-",
                would=",".join(result.would) or "-",
                taps=len(result.taps),
                reason=result.reason or "-",
            )
        )
        return result

    def tidy(self) -> bool:
        """After a call that was cut off: take away the cart's bar it may have left."""
        self._hand.selected = True
        return self._cart.tidy()

    def _call(self) -> None:
        hand = self._hand
        frame, plain = hand.wait(lambda shot: not hand.village_problem(shot), START_S)
        if not plain:
            raise RewardEnd(RewardStatus.NOT_READY, hand.village_problem(frame) or "not at rest")
        gems = hand.read_hud(frame).get("gems")
        for name, visit in self._sources:
            if hand.left() <= 0:
                log.info(format_event("rewards_limit", left_out=name))
                break
            try:
                visit.run()
            except Refused as exc:
                self._refused.append(f"{name}: {exc}")
                if hand.selected:
                    self._cart.deselect()
        frame, plain = hand.wait(lambda shot: not hand.village_problem(shot), OPEN_S)
        if not plain:
            hand.passing("something came over the village at the end")
            raise RewardEnd(RewardStatus.STUCK, f"at the end: {hand.village_problem(frame)}")
        reads = [hand.read_hud(shot).get("gems") for shot in (frame, hand.shot())]
        if gems is not None and all(now is not None and now < gems for now in reads):
            raise RewardEnd(RewardStatus.DANGER, f"gems fell from {gems} to {reads[-1]}")

    def _verdict(self) -> RewardStatus:
        if self._refused:
            return RewardStatus.REFUSED
        result = self._hand.result
        if result.claimed:
            return RewardStatus.CLAIMED
        return RewardStatus.DRY_RUN if result.would else RewardStatus.NOTHING
