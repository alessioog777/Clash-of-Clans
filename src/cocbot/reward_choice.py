"""One card per "Pick a Reward!" popup: ``RewardChoice.see`` gets every look of a battle
and of the way home, and taps the card ``reward_cards.choose`` picks, once per popup.

A popup counts as the same popup until a look shows another screen than the popup or an
unknown one (a battle, lit again, or the result screen): unknown frames while it fades
out do not open a second choice. At most ``MAX_CHOICES`` taps per run (the popup during a
battle and the one after it). When no card fits, nothing is tapped and the popup closes
by itself, as before. Every popup is reported once with the event ``reward_choice``: the
cards seen and the one chosen ("-" for none). The tap goes through
``AttackTapper.reward``; nothing here sends input.
"""

import logging
from typing import TYPE_CHECKING

from cocbot.errors import AttackError
from cocbot.geometry import Frame
from cocbot.reward_cards import Card, RewardRules, choose, read_cards
from cocbot.state import Screen
from cocbot.supervisor import format_event

if TYPE_CHECKING:
    from cocbot.attack_tap import AttackTapper, Sight

log = logging.getLogger("cocbot.attack")

MAX_CHOICES = 2
_SAME_POPUP = frozenset({Screen.REWARD_POPUP, Screen.UNKNOWN})


class RewardChoice:
    def __init__(self, tapper: "AttackTapper", rules: RewardRules) -> None:
        self._tapper = tapper
        self._rules = rules
        # This popup is done: chosen, reported without a choice, or refused.
        self._done = False
        self.chosen: list[str] = []

    def _pick(self, frame: Frame) -> Card | None:
        return choose(read_cards(frame, self._rules), self._rules.settings.order)

    def see(self, sight: "Sight") -> None:
        if sight.screen not in _SAME_POPUP:
            self._done = False
            return
        settings = self._rules.settings
        if sight.screen is not Screen.REWARD_POPUP or self._done or not settings.enabled:
            return
        cards = read_cards(sight.frame, self._rules)
        if not cards:
            # Still flying in, or the larger cards after a battle: look again.
            return
        seen = ",".join(card.label() for card in cards)
        card = choose(cards, settings.order)
        if card is None or len(self.chosen) >= MAX_CHOICES:
            self._done = True
            log.info(format_event("reward_choice", mode=settings.mode, cards=seen, chosen="-"))
            return
        try:
            outcome = self._tapper.reward(self._pick)
        except AttackError as exc:
            self._done = True
            log.warning(format_event("reward_choice_refused", error=" ".join(str(exc).split())))
            return
        if outcome.sent:
            self._done = True
            name = self._tapper.taps[-1].target
            self.chosen.append(name)
            log.info(format_event("reward_choice", mode=settings.mode, cards=seen, chosen=name))
