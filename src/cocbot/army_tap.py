"""The only path from the army routine to ``device.tap`` and ``device.swipe``.

``press`` takes the name of a button of ``army_layout.BUTTONS`` (or the attack button of
the village), never a point: the tap is sent only when a fresh frame is classified as a
screen of that button, a second frame taken right before the tap still shows that screen,
the point lies on no forbidden button, the budget of the call is not used up and the
button was not tapped within the limiter's interval.

``use`` taps the green "Use" button of the card of one recipe, and only when two fresh
frames in a row show the army editor on its Cookbook tab with that card at the same
place, the button lies in the Use column and inside its card and on no forbidden button.
With ``dry_use`` the tap is logged (``army_would_tap``) and not sent.

``tap_hero`` taps a point of the heroes on the My Army tab (a hero column, a hero of the
"Select Hero" popover, the empty point that closes it), only inside the army window and on
no forbidden button, and only when two fresh frames in a row pass the caller's check and
show the editor on My Army, or (``popover``) a frame no screen claims: the popover dims
the window below it, so the editor is not recognised while it is open; the caller's check
then finds the popover. With ``dry_use`` it is logged and not sent either.

``swipe`` scrolls the cookbook list, only while a fresh frame shows the Cookbook tab.
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from cocbot.army_cookbook import Card, CookbookVision, read_cards, read_tab
from cocbot.army_layout import (
    BUTTONS,
    SWIPE_DOWN,
    SWIPE_MS,
    SWIPE_UP,
    USE_AREA,
    ArmyButton,
    ArmyError,
    check_button,
    check_hero,
    check_use,
    contains,
)
from cocbot.device import Device, sends_input
from cocbot.geometry import Frame, Point
from cocbot.handlers import TapLimiter
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.vision import Classification, ScreenClassifier

log = logging.getLogger("cocbot.army")

COOKBOOK = "cookbook"
MY_ARMY = "my_army"


@dataclass(frozen=True)
class ArmyTap:
    button: str
    point: Point
    screen: Screen
    at: float
    # False: logged only (a dry device, or the "Use" of a dry run).
    sent: bool


def tappable(card: Card) -> bool:
    """Whether the "Use" of ``card`` lies where it may be tapped."""
    return contains(USE_AREA, card.use_point) and contains(card.card, card.use_point)


def find_card(cards: tuple[Card, ...], recipe: str) -> Card | None:
    """The one tappable card of ``recipe`` (None: none, or more than one)."""
    found = [card for card in cards if card.recipe == recipe and tappable(card)]
    return found[0] if len(found) == 1 else None


class ArmyTapper:
    def __init__(
        self,
        device: Device,
        classifier: ScreenClassifier,
        vision: CookbookVision,
        attack: ArmyButton,
        limiter: TapLimiter,
        clock: Callable[[], float],
        max_inputs: int,
        *,
        dry_use: bool,
    ) -> None:
        self._device = device
        self._classifier = classifier
        self._vision = vision
        self._buttons: Mapping[str, ArmyButton] = {**BUTTONS, "attack": attack}
        for button in self._buttons.values():
            check_button(button)
        self._limiter = limiter
        self._clock = clock
        self._max_inputs = max_inputs
        self._dry_use = dry_use
        self.taps: list[ArmyTap] = []
        self.swipes = 0

    def look(self) -> tuple[Frame, Classification]:
        frame = self._device.screenshot()
        return frame, self._classifier.classify(frame)

    def _spend(self) -> None:
        if len(self.taps) + self.swipes >= self._max_inputs:
            raise ArmyError(f"the input budget of this call ({self._max_inputs}) is used up")

    def _record(self, name: str, point: Point, screen: Screen, sent: bool, **extra: object) -> None:
        self.taps.append(ArmyTap(name, point, screen, self._clock(), sent))
        event = "army_tap" if sent else "army_would_tap"
        log.info(format_event(event, button=name, x=point.x, y=point.y, **extra))

    def press(self, name: str) -> tuple[bool, Classification]:
        """Tap button ``name`` if the screen allows it: (tapped, what the frame showed)."""
        button = self._buttons.get(name)
        if button is None:
            raise ArmyError(f"the army routine has no button {name!r}")
        check_button(button)
        _, seen = self.look()
        if seen.screen not in button.screens:
            return False, seen
        self._spend()
        if not self._classifier.shows(self._device.screenshot(), button.screens):
            log.info(format_event("army_tap_withheld", button=name, screen=seen.screen.value))
            return False, seen
        if not self._limiter.allow(name, self._clock()):
            return False, seen
        self._device.tap(button.tap)
        self._record(name, button.tap, seen.screen, sends_input(self._device))
        return True, seen

    def _cookbook_card(self, frame: Frame, recipe: str) -> Card | None:
        if read_tab(frame) != COOKBOOK:
            return None
        return find_card(read_cards(frame, self._vision), recipe)

    def use(self, recipe: str) -> tuple[Card | None, bool, Classification]:
        """Tap "Use" of ``recipe``'s card: (the card, whether it was tapped or logged, what
        the first frame showed). The card is None when two looks did not agree on it."""
        first, seen = self.look()
        if seen.screen is not Screen.ARMY_EDITOR:
            return None, False, seen
        card = self._cookbook_card(first, recipe)
        if card is None:
            return None, False, seen
        self._spend()
        second = self._device.screenshot()
        again = None
        if self._classifier.shows(second, {Screen.ARMY_EDITOR}):
            again = self._cookbook_card(second, recipe)
        if again is None or again.use != card.use:
            log.info(format_event("army_tap_withheld", button="use", recipe=recipe))
            return None, False, seen
        point = again.use_point
        check_use(point, again.card)
        if not self._limiter.allow("use", self._clock()):
            return again, False, seen
        sent = sends_input(self._device) and not self._dry_use
        if not self._dry_use:
            self._device.tap(point)
        self._record("use", point, seen.screen, sent, recipe=recipe)
        return again, True, seen

    def _heroes_shown(self, frame: Frame, screen: Screen, popover: bool) -> bool:
        if popover:
            return screen is Screen.UNKNOWN
        return screen is Screen.ARMY_EDITOR and read_tab(frame) == MY_ARMY

    def tap_hero(
        self, name: str, point: Point, still: Callable[[Frame], bool], *, popover: bool = False
    ) -> bool:
        """Tap ``point`` when two fresh frames show My Army (or ``popover``) and ``still``
        holds for both; True when it was tapped or logged."""
        check_hero(name, point)
        frame, seen = self.look()
        if not (self._heroes_shown(frame, seen.screen, popover) and still(frame)):
            return False
        self._spend()
        second = self._device.screenshot()
        again = self._classifier.classify(second).screen
        if not (self._heroes_shown(second, again, popover) and still(second)):
            log.info(format_event("army_tap_withheld", button=name))
            return False
        if not self._limiter.allow(name, self._clock()):
            return False
        sent = sends_input(self._device) and not self._dry_use
        if not self._dry_use:
            self._device.tap(point)
        self._record(name, point, seen.screen, sent)
        return True

    def swipe(self, down: bool) -> Frame | None:
        """Scroll the cookbook list; returns the frame before the swipe (None: the
        Cookbook tab was not on screen, nothing was sent)."""
        frame, seen = self.look()
        if seen.screen is not Screen.ARMY_EDITOR or read_tab(frame) != COOKBOOK:
            return None
        self._spend()
        start, end = SWIPE_DOWN if down else SWIPE_UP
        self._device.swipe(start, end, SWIPE_MS)
        self.swipes += 1
        log.debug(format_event("army_swipe", down=down))
        return frame
