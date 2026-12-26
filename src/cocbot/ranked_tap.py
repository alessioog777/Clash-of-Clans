"""The only path from the way into a ranked battle to ``device.tap``.

Seven buttons, by name. Each is sent only when two fresh frames in a row, the second one taken
right before the tap, show its screen and pass its own proof: "Find a Match" of the ranked card
needs that card with attacks left (never "Sign Up!", which stands at the same place), "Attack!"
needs the army window titled "Ranked Battle" with a full army; the question "Confirm Attack"
behind it, which is no screen of the classifier, is its own proof. There is no button on an enemy
village here: neither "next" nor the red one that ends or surrenders a battle.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from cocbot.device import Device, sends_input
from cocbot.errors import BotError, SessionLocked
from cocbot.geometry import Frame, Point, Region
from cocbot.handlers import TapLimiter
from cocbot.ranked_look import CardState, confirm_shown, ranked_army, ranked_card
from cocbot.scout_layout import ScoutLayout, contains
from cocbot.scout_tap import TapRecord
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.vision import Classification, ScreenClassifier

log = logging.getLogger("cocbot.ranked")

Proof = Callable[[Frame], bool]
# The tap that starts a battle that counts.
START = "ranked_start"
# The green "Attack!" of the question behind it, which really starts it, and its "Cancel".
CONFIRM, CANCEL = "ranked_confirm", "ranked_cancel"
# Never tapped: what stands beside the buttons of this module.
FORBIDDEN: Mapping[str, Region] = {
    "Find a Match of the farm": Region(45, 487, 253, 79),
    "badge, ranking, defense and rules": Region(340, 160, 286, 60),
    "price in medals": Region(905, 536, 110, 50),
    "troops for the clan castle": Region(1016, 536, 106, 50),
}


class RankedError(BotError):
    """An input was refused: a mistake of the routine, or its budget is used up."""

    exit_code = 3


@dataclass(frozen=True)
class RankedButton:
    screen: Screen
    tap: Point
    rect: Region
    most: int
    proof: Proof = lambda _frame: True


def card_is_open(frame: Frame) -> bool:
    card = ranked_card(frame)
    return card is not None and card.state is CardState.OPEN


def army_is_full(frame: Frame) -> bool:
    army = ranked_army(frame)
    return army is not None and army.full


def asks_to_confirm(frame: Frame) -> bool:
    return confirm_shown(frame)


def ranked_buttons(scout: ScoutLayout) -> Mapping[str, RankedButton]:
    """The attack button and "Attack!" stand where the farm taps them, too."""
    attack, start = scout.buttons["attack"], scout.buttons["start_search"]
    menu, window = Screen.ATTACK_MENU, Screen.ARMY_WINDOW
    buttons = {
        "attack": RankedButton(Screen.VILLAGE, attack.tap, attack.rect, 3),
        "ranked_match": RankedButton(
            menu, Point(484, 527), Region(360, 486, 248, 82), 3, card_is_open
        ),
        START: RankedButton(window, start.tap, start.rect, 2, army_is_full),
        CONFIRM: RankedButton(
            Screen.UNKNOWN, Point(707, 477), Region(618, 440, 180, 74), 4, asks_to_confirm
        ),
        CANCEL: RankedButton(
            Screen.UNKNOWN, Point(490, 477), Region(400, 440, 180, 74), 4, asks_to_confirm
        ),
        # The red X of the window, and the village beside the menu.
        "close_window": RankedButton(window, Point(1106, 126), Region(1088, 108, 36, 36), 4),
        "close_menu": RankedButton(menu, Point(1000, 520), Region(940, 470, 120, 100), 4),
    }
    for name, button in buttons.items():
        on = [what for what, region in FORBIDDEN.items() if contains(region, button.tap)]
        if on or not contains(button.rect, button.tap):
            raise RankedError(f"button {name!r}: ({button.tap.x}, {button.tap.y}) is not on it")
    return buttons


class RankedTapper:
    """One instance per way in; ``taps`` is what it sent."""

    def __init__(
        self,
        device: Device,
        classifier: ScreenClassifier,
        buttons: Mapping[str, RankedButton],
        clock: Callable[[], float],
        tap_min_interval_s: float,
    ) -> None:
        self._device = device
        self._classifier = classifier
        self._buttons = buttons
        self._clock = clock
        self._limiter = TapLimiter(tap_min_interval_s)
        self.taps: list[TapRecord] = []

    def screen_of(self, name: str) -> Screen:
        return self._buttons[name].screen

    def left(self, name: str) -> int:
        return self._buttons[name].most - sum(1 for tap in self.taps if tap.button == name)

    def press(
        self, name: str, before: Callable[[], None] = lambda: None
    ) -> tuple[bool, Classification]:
        """Tap ``name`` if two frames allow it: (tapped, what the first one showed). ``before``
        runs right before the tap is sent."""
        button = self._buttons[name]
        frame = self._device.screenshot()
        seen = self._classifier.classify(frame)
        if seen.screen is not button.screen or not button.proof(frame):
            return False, seen
        if self.left(name) <= 0:
            raise RankedError(f"the button {name!r} was tapped {button.most} times already")
        frame = self._device.screenshot()
        # No anchor belongs to "unknown": there the proof alone decides.
        known = button.screen is not Screen.UNKNOWN
        if (known and not self._classifier.shows(frame, {button.screen})) or not button.proof(
            frame
        ):
            log.info(format_event("ranked_tap_withheld", button=name))
            return False, seen
        now = self._clock()
        if not self._limiter.allow(name, now):
            return False, seen
        if sends_input(self._device):
            before()
        self.taps.append(TapRecord(name, button.tap, seen.screen, now))
        try:
            self._device.tap(button.tap)
        except SessionLocked:
            self.taps.pop()  # a locked session: nothing was sent
            raise
        event = "ranked_tap" if sends_input(self._device) else "ranked_would_tap"
        log.info(format_event(event, button=name, x=button.tap.x, y=button.tap.y))
        return True, seen
