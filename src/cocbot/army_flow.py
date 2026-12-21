"""The army routine: select a cookbook recipe as the army ("Use") and go home again.

From the home village: attack button, attack menu, "Edit Army", army editor, tab
"Cookbook". The list is read page by page (two looks in a row must agree on the cards and
the list must stand still) and swiped down until the best wanted recipe shows, or until
it stops moving (its end); then up to its top. If the best one is not in the list, the
best one that was seen is looked for again from the top. Its "Use" is tapped through
``ArmyTapper.use`` (or only logged: ``dry_run``).

"Use" switches the editor to its My Army tab at once, with the new army (seen on the real
game; no dialog). Any other screen, or no known screen within ``open_timeout_s``, is saved
(``captures/unknown``) and ends the call; nothing is tapped on it (``ArmyResult.danger``).
An editor that stays on another tab gets its My Army tab opened. The frame is saved once
and ``army_selected`` is logged. A hero of the recipe that is being upgraded is then
swapped for an idle one (``army_heroes.HeroFix``). However the call ends, it then closes
what it opened, by the X of the editor and by the village beside the attack menu, and only
on those screens.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from cocbot.army_config import ArmyConfig
from cocbot.army_cookbook import Card, CookbookVision, list_moved, read_cards, read_tab, same_cards
from cocbot.army_heroes import HeroFix, HeroOutcome, HeroVision
from cocbot.army_layout import BUTTONS, ArmyButton
from cocbot.army_tap import COOKBOOK, MY_ARMY, ArmyTap, ArmyTapper, find_card
from cocbot.config import ScoutConfig
from cocbot.device import Device, sends_input
from cocbot.errors import BotError, SessionLocked
from cocbot.geometry import Frame
from cocbot.handlers import TapLimiter
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.vision import Classification, ScreenClassifier

log = logging.getLogger("cocbot.army")

# Saves a frame under a label; returns the file (None: not saved).
Saver = Callable[[Frame, str], Path | None]
# Taps of the way back after the call (X, the village beside the menu, a repeat each).
MAX_LEAVE_TAPS = 4
# Looks at one page of the list before it counts as not standing still.
MAX_PAGE_LOOKS = 6
# Tries of the "Use" tap on a page that showed the card.
MAX_USE_TRIES = 3
# The taps of the heroes: a column, a hero of the popover, the point that closes it.
HERO_TAPS = 3


class ArmyStatus(StrEnum):
    # "Use" was tapped and the army editor came back.
    SELECTED = "selected"
    # The "Use" tap was logged, not sent (dry_run), or a dry device logged the first tap.
    DRY_RUN = "dry_run"
    ABORTED = "aborted"


@dataclass
class ArmyResult:
    status: ArmyStatus = ArmyStatus.ABORTED
    reason: str = ""
    recipe: str | None = None
    # Whether the home village was on screen when the call returned.
    home: bool = False
    # Every recipe the list showed, in the order seen.
    seen: list[str] = field(default_factory=list)
    taps: list[ArmyTap] = field(default_factory=list)
    saved: list[Path] = field(default_factory=list)
    # After "Use" the game showed something else than the army editor.
    danger: bool = False
    # What the heroes needed (``HeroOutcome``; None: not looked at) and the hero ticked.
    heroes: str | None = None
    hero: str | None = None


class _Stop(Exception):
    def __init__(self, status: ArmyStatus, reason: str, *, danger: bool = False) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason
        self.danger = danger


class ArmySelect:
    """One call selects one recipe on one device."""

    def __init__(
        self,
        cfg: ArmyConfig,
        timing: ScoutConfig,
        classifier: ScreenClassifier,
        vision: CookbookVision,
        attack: ArmyButton,
        device: Device,
        *,
        save: Saver,
        heroes: HeroVision | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._cfg = cfg
        self._timing = timing
        self._classifier = classifier
        self._device = device
        self._save = save
        self._heroes = heroes
        self._sleep = sleep
        self._clock = clock
        retries = 1 + timing.tap_retries
        budget = (len(BUTTONS) + 1 + HERO_TAPS) * retries + 3 * (cfg.max_swipes + 1)
        budget += MAX_LEAVE_TAPS + 4
        limiter = TapLimiter(timing.tap_min_interval_s)
        self._tapper = ArmyTapper(
            device, classifier, vision, attack, limiter, clock, budget, dry_use=cfg.dry_run
        )
        self._vision = vision
        self._result = ArmyResult(taps=self._tapper.taps)

    def run(self, wanted: tuple[str, ...]) -> ArmyResult:
        result = self._result
        log.info(format_event("army_start", wanted=",".join(wanted) or "-"))
        try:
            try:
                self._walk(wanted)
            except _Stop as stop:
                result.status, result.reason, result.danger = stop.status, stop.reason, stop.danger
            except SessionLocked:
                raise
            except BotError as exc:
                result.status, result.reason = ArmyStatus.ABORTED, " ".join(str(exc).split())
            if sends_input(self._device):
                result.home = self._leave()
        except SessionLocked:
            log.warning(format_event("army_interrupted", error="SessionLocked"))
            raise
        except BaseException as exc:
            log.warning(format_event("army_interrupted", error=type(exc).__name__))
            try:
                if sends_input(self._device):
                    self._leave()
            except Exception:
                log.exception("the way back after an interruption failed")
            raise
        log.info(
            format_event(
                "army_end",
                status=result.status.value,
                recipe=result.recipe or "-",
                home=result.home,
                reason=result.reason or "-",
            )
        )
        return result

    def _look(self) -> tuple[Frame, Classification]:
        return self._tapper.look()

    def _walk(self, wanted: tuple[str, ...]) -> None:
        if not wanted:
            raise _Stop(ArmyStatus.ABORTED, "no recipe is configured for this town hall")
        _, seen = self._look()
        if seen.screen is not Screen.VILLAGE:
            raise _Stop(
                ArmyStatus.ABORTED, f"the game is not on the home village ({seen.screen.value})"
            )
        self._advance("attack", {Screen.ATTACK_MENU})
        self._advance("edit_army", {Screen.ARMY_EDITOR})
        self._open_tab(COOKBOOK)
        card = self._find(wanted)
        self._result.recipe = card.recipe
        self._use(card.recipe)
        if self._cfg.dry_run:
            raise _Stop(ArmyStatus.DRY_RUN, f"dry run: Use of {card.recipe} was not sent")
        frame = self._after_use(card.recipe)
        if read_tab(frame) != MY_ARMY:
            log.warning(format_event("army_after_use_tab", tab=read_tab(frame) or "unknown"))
            frame = self._open_tab(MY_ARMY)
        self._keep(frame, "army_selected")
        log.info(format_event("army_selected", recipe=card.recipe, tab=MY_ARMY))
        self._result.status = ArmyStatus.SELECTED
        self._fix_heroes()

    def _fix_heroes(self) -> None:
        """Swap a hero that is being upgraded; its failure leaves the army selected."""
        if self._heroes is None:
            return
        fix = HeroFix(
            self._tapper, self._heroes, self._timing, sleep=self._sleep, clock=self._clock
        )
        try:
            outcome = fix.run()
        except SessionLocked:
            raise
        except BotError as exc:
            log.warning(format_event("army_hero_error", error=" ".join(str(exc).split())))
            outcome = HeroOutcome.FAILED
        self._result.heroes, self._result.hero = outcome.value, fix.hero
        log.info(format_event("army_heroes", outcome=outcome.value, hero=fix.hero or "-"))

    def _keep(self, frame: Frame, label: str) -> None:
        path = self._save(frame, label)
        if path is not None:
            self._result.saved.append(path)

    def _tapped(self, name: str) -> None:
        if not sends_input(self._device):
            raise _Stop(ArmyStatus.DRY_RUN, f"dry run: the button {name!r} would be tapped")

    def _press(self, name: str, targets: set[Screen]) -> Classification | None:
        """Tap ``name``; None after the tap, or what a fresh frame showed when that already
        is one of ``targets``."""
        give_up = self._clock() + self._timing.tap_min_interval_s + 2 * self._timing.poll_interval_s
        screens = BUTTONS[name].screens if name in BUTTONS else {Screen.VILLAGE}
        while True:
            tapped, seen = self._tapper.press(name)
            if tapped:
                self._tapped(name)
                return None
            if seen.screen in targets:
                return seen
            waiting = seen.screen in screens or seen.screen is Screen.UNKNOWN
            if not waiting or self._clock() >= give_up:
                raise _Stop(ArmyStatus.ABORTED, f"{name!r} cannot be tapped ({seen.screen.value})")
            self._sleep(self._timing.poll_interval_s)

    def _watch(
        self, done: Callable[[Frame, Classification], bool], passing: set[Screen], timeout: float
    ) -> Frame | None:
        """Look until ``done`` (the frame) or the time is over (None); a screen that is
        not in ``passing`` ends the call."""
        deadline = self._clock() + timeout
        while True:
            self._sleep(self._timing.poll_interval_s)
            frame, seen = self._look()
            if done(frame, seen):
                return frame
            if seen.screen not in passing:
                raise _Stop(ArmyStatus.ABORTED, f"unexpected screen: {seen.screen.value}")
            if self._clock() >= deadline:
                return None

    def _advance(self, name: str, targets: set[Screen]) -> None:
        screens = BUTTONS[name].screens if name in BUTTONS else frozenset({Screen.VILLAGE})
        passing = {*screens, Screen.UNKNOWN}
        for _ in range(1 + self._timing.tap_retries):
            if self._press(name, targets) is not None:
                return
            done = self._watch(
                lambda _f, s: s.screen in targets, passing, self._timing.open_timeout_s
            )
            if done is not None:
                return
            log.warning(format_event("army_tap_ignored", button=name))
        raise _Stop(ArmyStatus.ABORTED, f"tapping {name!r} had no effect")

    def _open_tab(self, tab: str) -> Frame:
        def shown(frame: Frame, seen: Classification) -> bool:
            return seen.screen is Screen.ARMY_EDITOR and read_tab(frame) == tab

        frame, seen = self._look()
        if shown(frame, seen):
            return frame
        passing = {Screen.ARMY_EDITOR, Screen.UNKNOWN}
        for _ in range(1 + self._timing.tap_retries):
            if self._press(f"tab_{tab}", set()) is None:
                frame = self._watch(shown, passing, self._timing.react_timeout_s)
                if frame is not None:
                    return frame
            log.warning(format_event("army_tap_ignored", button=f"tab_{tab}"))
        raise _Stop(ArmyStatus.ABORTED, f"the tab {tab!r} did not open")

    def _page(self) -> tuple[Frame, tuple[Card, ...]]:
        """One page of the list on which two looks in a row agree and nothing moves."""
        previous: tuple[Frame, tuple[Card, ...]] | None = None
        for _ in range(MAX_PAGE_LOOKS):
            frame, seen = self._look()
            if seen.screen is not Screen.ARMY_EDITOR or read_tab(frame) != COOKBOOK:
                if seen.screen not in (Screen.ARMY_EDITOR, Screen.UNKNOWN):
                    raise _Stop(ArmyStatus.ABORTED, f"unexpected screen: {seen.screen.value}")
                previous = None
            else:
                cards = read_cards(frame, self._vision)
                if (
                    previous is not None
                    and same_cards(previous[1], cards)
                    and not list_moved(previous[0], frame)
                ):
                    for card in cards:
                        if card.recipe not in self._result.seen:
                            self._result.seen.append(card.recipe)
                    return frame, cards
                previous = frame, cards
            self._sleep(self._timing.poll_interval_s)
        raise _Stop(ArmyStatus.ABORTED, "the cookbook list did not stand still")

    def _sweep(self, recipe: str, down: bool) -> Card | None:
        """Swipe the list until ``recipe`` shows tappable (returned) or it stops moving."""
        frame, cards = self._page()
        for _ in range(self._cfg.max_swipes):
            card = find_card(cards, recipe)
            if card is not None:
                return card
            if self._tapper.swipe(down) is None:
                raise _Stop(ArmyStatus.ABORTED, "the cookbook tab is gone")
            self._sleep(self._timing.poll_interval_s)
            before = frame
            frame, cards = self._page()
            if not list_moved(before, frame):
                break
        return find_card(cards, recipe)

    def _find(self, wanted: tuple[str, ...]) -> Card:
        best = wanted[0]
        card = self._sweep(best, down=True) or self._sweep(best, down=False)
        if card is None:
            others = [recipe for recipe in wanted[1:] if recipe in self._result.seen]
            log.info(format_event("army_cookbook", seen=",".join(self._result.seen) or "-"))
            if not others:
                raise _Stop(
                    ArmyStatus.ABORTED,
                    f"none of {', '.join(wanted)} is in the cookbook "
                    f"(seen: {', '.join(self._result.seen) or 'nothing'})",
                )
            # The list is at its top now: one sweep down passes every card.
            card = self._sweep(others[0], down=True)
            if card is None:
                raise _Stop(ArmyStatus.ABORTED, f"{others[0]} was not found again")
        return card

    def _use(self, recipe: str) -> None:
        for _ in range(MAX_USE_TRIES):
            card, tapped, seen = self._tapper.use(recipe)
            if tapped:
                self._tapped("use")
                return
            if seen.screen not in (Screen.ARMY_EDITOR, Screen.UNKNOWN):
                raise _Stop(ArmyStatus.ABORTED, f"unexpected screen: {seen.screen.value}")
            self._sleep(self._timing.poll_interval_s)
        raise _Stop(ArmyStatus.ABORTED, f"the Use button of {recipe} was not confirmed")

    def _after_use(self, recipe: str) -> Frame:
        """The frame of the army editor on My Army after "Use" (on another tab when it
        stays there until ``open_timeout_s``); anything else is saved and ends the call
        with ``danger``."""
        deadline = self._clock() + self._timing.open_timeout_s
        while True:
            self._sleep(self._timing.poll_interval_s)
            frame, seen = self._look()
            waiting = self._clock() < deadline
            if seen.screen is Screen.ARMY_EDITOR and (read_tab(frame) == MY_ARMY or not waiting):
                return frame
            if seen.screen in (Screen.UNKNOWN, Screen.ARMY_EDITOR) and waiting:
                continue
            self._keep(frame, "army_after_use")
            raise _Stop(
                ArmyStatus.ABORTED,
                f"after Use of {recipe} the game shows {seen.screen.value}, not the army editor",
                danger=True,
            )

    def _leave(self) -> bool:
        """Close the editor and the attack menu; True when the village is on screen."""
        deadline = self._clock() + self._timing.home_timeout_s
        taps = 0
        while True:
            try:
                _, seen = self._look()
                if seen.screen is Screen.VILLAGE:
                    return True
                name = {Screen.ARMY_EDITOR: "close_x", Screen.ATTACK_MENU: "close_menu"}.get(
                    seen.screen
                )
                if name is None and seen.screen is not Screen.UNKNOWN:
                    log.warning(format_event("army_left_on", screen=seen.screen.value))
                    return False
                if name is not None and taps < MAX_LEAVE_TAPS:
                    tapped, _ = self._tapper.press(name)
                    taps += int(tapped)
            except SessionLocked:
                raise
            except BotError as exc:
                log.warning(format_event("army_leave_error", error=" ".join(str(exc).split())))
            if self._clock() >= deadline:
                return False
            self._sleep(self._timing.poll_interval_s)
