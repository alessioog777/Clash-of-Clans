"""The two questions a war can ask between "Attack!" of the base and the battle.

Seen live on 29.12.2026: "Your Clan has already won 1 star from this Village. Do you want to try
for a better score?" right behind the base, and "Proceeding will use one of your remaining
attacks." behind the army window. The second one is another question: it is answered at once, and
with taps of its own.
"""

from collections.abc import Sequence
from dataclasses import replace

from cocbot.geometry import Frame
from cocbot.ranked_look import stars_question
from cocbot.ranked_tap import CONFIRM, RankedButton, TapRecord


class WarQuestions:
    """Which question stands there, and the answers it got. ``buttons`` are those of the tapper."""

    def __init__(self, buttons: dict[str, RankedButton]) -> None:
        self._buttons = buttons
        self._stars = False
        # Whether the first question that stood there is ``stars_question``; False from the
        # moment the other one did. None: there was none yet.
        self._first: bool | None = None
        self._before = 0

    def look(self, frame: Frame | None) -> bool:
        """``frame`` shows one of them. Always True."""
        self._stars = frame is not None and stars_question(frame)
        if self._first is None:
            self._first = self._stars
        return True

    def answers(self, taps: Sequence[TapRecord]) -> list[TapRecord]:
        """The taps on the question that stands there."""
        sent = [tap for tap in taps if tap.button == CONFIRM]
        if self._first and not self._stars:
            self._first, self._before = False, len(sent)
            known = self._buttons[CONFIRM]
            self._buttons[CONFIRM] = replace(known, most=len(sent) + known.most)
        return sent[self._before :]
