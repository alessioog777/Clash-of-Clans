"""The way into one ranked battle, and back out of it while nothing is committed.

From the home village: attack button, the card "Ranked Battle" (read twice), its "Find a
Match", the army window (titled "Ranked Battle", its army read twice and full), "Attack!", the
question "Confirm Attack" with an "Attack!" of its own, the clouds, the enemy village.
``RankedSearch.run`` takes the place of ``scout.Scout.run`` in ``attack.Attack``; it accepts the
village it gets, because an opponent cannot be skipped.

Until "Attack!" is sent (``begun``) nothing counts: whatever is not as expected closes the
window and the menu and goes home. From then on an attack of the tournament may be used up, so
nothing here taps any more, except to answer that question. The ranked enemy village was never
seen. It is taken for one when the red button of a battle is where it always is, on two looks in a
row. Whatever else shows is saved and waited out, for longer than the clouds and a battle can
last. When this module gives up all the same, the caller goes on watching
(``attack_home.WayHome``, which also answers a lost connection) and still plays the battle if it
shows then.
"""

import logging
import time
from collections.abc import Callable

from cocbot.attack_home import CLOUDS_S
from cocbot.battle_layout import MAP_SCREENS
from cocbot.config import ScoutConfig
from cocbot.device import Device, sends_input
from cocbot.errors import BotError, SessionLocked
from cocbot.geometry import Frame
from cocbot.loot import Loot
from cocbot.night_hand import Saver
from cocbot.ranked_look import (
    CardState,
    RankedArmy,
    RankedCard,
    confirm_shown,
    ranked_army,
    ranked_card,
)
from cocbot.ranked_tap import CANCEL, CONFIRM, START, RankedTapper, TapRecord, ranked_buttons
from cocbot.scout import Decision, ScoutedEnemy, ScoutResult, ScoutStatus, always_skip
from cocbot.scout_layout import ScoutLayout
from cocbot.scout_tap import no_effect
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.vision import Classification, ScreenClassifier

log = logging.getLogger("cocbot.ranked")

# So long two equal reads of the card or of the army are waited for, in seconds.
READ_S = 5.0
# Anything unknown after the clouds gets the time of a whole battle: it may be the opponent.
BLIND_S = 300.0
# The army window after "Attack!" gets this long before it is closed: a slow server may still
# begin the battle, and nobody would play it.
WINDOW_S = 60.0
# An unknown screen after "Attack!" is saved once it has stayed so long.
UNKNOWN_S = 4.0
HOME_S = 20.0


class _Stop(Exception):
    def __init__(self, reason: str, status: ScoutStatus = ScoutStatus.ABORTED) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


class RankedSearch:
    """One instance per battle; ``look_only`` reads the card and goes home."""

    def __init__(
        self,
        cfg: ScoutConfig,
        layout: ScoutLayout,
        classifier: ScreenClassifier,
        device: Device,
        *,
        save: Saver,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        halt: Callable[[], bool] = lambda: False,
        expected: int | None = None,
        look_only: bool = False,
        began: Callable[[], None] = lambda: None,
    ) -> None:
        self._cfg = cfg
        self._classifier = classifier
        self._device = device
        self._save = save
        self._sleep = sleep
        self._clock = clock
        # A stop or a pause that waits is obeyed as long as nothing has begun.
        self._halt = halt
        # So many attacks must be used according to the card: those before this run and those it
        # has made. None: the card was not read yet.
        self._expected = expected
        self._look_only = look_only
        # Told right before "Attack!" is sent.
        self._began = began
        self._tapper = RankedTapper(
            device, classifier, ranked_buttons(layout), clock, cfg.tap_min_interval_s
        )
        # "Attack!" is about to be sent, or was: an attack may be used up.
        self.begun = False
        # When that was: the clouds may last ``CLOUDS_S`` from then on, whoever waits in them.
        self.begun_at: float | None = None
        self._ignored = False
        self.halted = False
        # The user can do something about it: what the card or the army says forbids the battle.
        self.refused = False
        self.card: RankedCard | None = None
        self.army: RankedArmy | None = None

    def run(self, max_next: int | None = None, decide: Decision = always_skip) -> ScoutResult:
        """``max_next`` and ``decide`` are those of ``Scout.run``: there is no choice here."""
        result = ScoutResult(taps=self._tapper.taps)
        log.info(format_event("ranked_start"))
        try:
            try:
                self._walk(result)
            except _Stop as stop:
                result.status, result.reason = stop.status, stop.reason
            except SessionLocked:
                raise
            except BotError as exc:
                result.status, result.reason = ScoutStatus.ABORTED, " ".join(str(exc).split())
            if (self._ignored or not self.begun) and sends_input(self._device):
                result.home, result.left_on = self._leave()
                # "Attack!" was ignored, as it seemed. The village after it is the proof.
                self.begun = self._ignored and not result.home
        except SessionLocked:
            self.begun = self.begun and not self._unanswered()
            raise
        except BaseException:
            self.begun = self.begun and not self._unanswered()
            if not self.begun and sends_input(self._device):
                self._leave_quietly()
            raise
        log.info(
            format_event(
                "ranked_search_end",
                status=result.status.value,
                begun=self.begun,
                home=result.home,
                reason=result.reason or "-",
            )
        )
        return result

    # -- looking -----------------------------------------------------------------------
    def _look(self) -> tuple[Frame, Classification]:
        frame = self._device.screenshot()
        return frame, self._classifier.classify(frame)

    def _look_on(self, before: Frame | None = None) -> tuple[Frame | None, Classification]:
        """The same; once something has begun, a picture that fails is only an unknown screen:
        nobody else plays the battle that may be there."""
        try:
            return self._look()
        except SessionLocked:
            raise
        except BotError as exc:
            if not self.begun:
                raise
            log.warning(format_event("ranked_look_failed", error=" ".join(str(exc).split())))
            return before, Classification(Screen.UNKNOWN, 0.0, ())

    def _twice[T](self, read: Callable[[Frame], T | None], good: Callable[[T], bool]) -> T | None:
        """What two frames in a row say alike; one that is not ``good`` gets ``READ_S``."""
        deadline = self._clock() + READ_S
        last: T | None = None
        while True:
            now = read(self._device.screenshot())
            late = self._clock() >= deadline
            if now is not None and now == last and (good(now) or late):
                return now
            if late and self._clock() >= deadline + READ_S:
                return None
            last = now
            self._sleep(self._cfg.poll_interval_s)

    # -- the way in --------------------------------------------------------------------
    def _walk(self, result: ScoutResult) -> None:
        _, seen = self._look()
        if seen.screen is not Screen.VILLAGE:
            raise _Stop(f"the game is not on the home village (screen: {seen.screen.value})")
        self._advance("attack", frozenset({Screen.ATTACK_MENU}), self._cfg.open_timeout_s)
        self._read_card()
        if self._look_only:
            raise _Stop("", ScoutStatus.DONE)
        self._advance("ranked_match", frozenset({Screen.ARMY_WINDOW}), self._cfg.open_timeout_s)
        self._read_army()
        if self._halt():
            self.halted = True
            raise _Stop("asked to stop")
        there = MAP_SCREENS | {Screen.ATTACK_SEARCH}
        seen = self._advance(START, there, self._cfg.react_timeout_s)
        self._begin()  # also when somebody else has tapped it
        self._await_enemy(seen)
        enemy = ScoutedEnemy(1, Loot(), True)
        result.enemies.append(enemy)
        raise _Stop("the opponent of a ranked battle cannot be chosen", ScoutStatus.ACCEPTED)

    def _read_card(self) -> None:
        card = self.card = self._twice(ranked_card, lambda c: c.state is not CardState.UNKNOWN)
        said = "-" if card is None else card.state.value
        used, total = (None, None) if card is None else (card.used, card.total)
        log.info(format_event("ranked_card", state=said, used=used, total=total))
        if card is None or card.state is CardState.UNKNOWN:
            self._save(self._device.screenshot(), "ranked_card")
            raise self._refuse("the card of the ranked battles could not be read")
        if self._look_only:
            return
        if card.state is CardState.SIGN_UP:
            raise self._refuse("not signed up for the ranked battles: sign up in the game first")
        if self._expected is not None and (card.used or 0) != self._expected:
            raise self._refuse(
                f"the game counts {card.used} used attacks, not {self._expected} as expected: "
                "no further attack"
            )
        if card.state is CardState.NONE_LEFT:
            raise self._refuse(f"every ranked attack is used ({card.used}/{card.total})")

    def _read_army(self) -> None:
        army = self.army = self._twice(ranked_army, lambda a: a.full)
        if army is None:
            self._save(self._device.screenshot(), "ranked_army")
            raise self._refuse("the army window is not the one of the ranked battles")
        log.info(
            format_event(
                "ranked_army", full=army.full, heroes=army.heroes, troops=army.camps,
                spells=army.spells,
            )
        )  # fmt: skip
        if army.missing:
            raise self._refuse(f"the army is not full: {army.missing}")
        if not army.full:
            self._save(self._device.screenshot(), "ranked_army")
            raise self._refuse("it could not be read whether the army is full")

    def _refuse(self, reason: str) -> _Stop:
        self.refused = True
        return _Stop(reason)

    def _begin(self) -> None:
        if not self.begun and not self._tapped_start():
            self._began()
        if self.begun_at is None:
            self.begun_at = self._clock()
        self.begun = True

    def _tapped_start(self) -> bool:
        return any(tap.button == START for tap in self._tapper.taps)

    def _press(self, name: str, targets: frozenset[Screen]) -> Classification | None:
        """None after the tap, or what a fresh frame showed when that already is a target."""
        give_up = self._clock() + self._cfg.tap_min_interval_s + 2 * self._cfg.poll_interval_s
        before = self._begin if name == START else (lambda: None)
        while True:
            try:
                tapped, seen = self._tapper.press(name, before)
            except SessionLocked:
                raise
            except BotError as exc:
                if name != START or not self.begun:
                    raise
                # The tap may have arrived all the same: the next look tells.
                log.warning(format_event("ranked_tap_failed", error=" ".join(str(exc).split())))
                return None
            if tapped:
                if not sends_input(self._device):
                    raise _Stop(f"dry run: {name!r} would be tapped", ScoutStatus.DRY_RUN)
                return None
            if seen.screen in targets:
                return seen
            if name == START and self.begun and self._asked(*self._look_on()):
                return Classification(Screen.UNKNOWN, 0.0, ())  # that tap did arrive
            waiting = seen.screen in (self._tapper.screen_of(name), Screen.UNKNOWN)
            if not waiting or self._clock() >= give_up:
                # Tapped before, and the window still stands there: that tap was ignored.
                same = seen.screen is self._tapper.screen_of(name)
                self._ignored = name == START and self.begun and same
                raise _Stop(f"{name!r} cannot be tapped (screen: {seen.screen.value})")
            self._sleep(self._cfg.poll_interval_s)

    def _advance(self, name: str, targets: frozenset[Screen], timeout_s: float) -> Classification:
        """Press until a target shows; a tap without effect is repeated ``tap_retries`` times."""
        passing = {self._tapper.screen_of(name), Screen.UNKNOWN}
        for _ in range(1 + self._cfg.tap_retries):
            if self._tapper.left(name) <= 0:
                break
            seen = self._press(name, targets)
            if seen is not None:
                return seen
            deadline = self._clock() + timeout_s
            last = Screen.UNKNOWN
            while self._clock() < deadline:
                self._sleep(self._cfg.poll_interval_s)
                frame, now = self._look_on()
                last = now.screen
                if last in targets or (name == START and self._asked(frame, now)):
                    return now
                if last not in passing and name == START and self.begun:
                    return now  # whatever it is, a battle may follow: ``_await_enemy``
                if last not in passing:
                    if frame is not None:
                        self._save(frame, "ranked_unexpected")
                    raise _Stop(f"unexpected screen after {name!r}: {last.value}")
            if name == START and last is Screen.UNKNOWN:
                return now  # the window is gone: something has begun
            log.warning(format_event("ranked_tap_ignored", button=name))
        # The window is still there, lit: ``run`` closes it.
        self._ignored = name == START
        raise _Stop(no_effect(name))

    def _await_enemy(self, seen: Classification) -> None:
        """Until a battle shows on two looks in a row. Something else than clouds or an unknown
        screen must show twice in a row, too, before the caller takes over."""
        start = clouds = self._clock()
        frame: Frame | None = None
        unknown: float | None = None
        saved = asked = False
        hits = odd = 0
        odd_since = start
        while True:
            now = self._clock()
            waiting = seen.screen in (Screen.UNKNOWN, Screen.ATTACK_SEARCH)
            hits = hits + 1 if seen.screen in MAP_SCREENS else 0
            odd = 0 if hits or waiting else odd + 1
            odd_since = now if odd <= 1 else odd_since
            if hits >= 2:
                if frame is not None:
                    self._save(frame, "ranked_scout")
                return
            if seen.screen is not Screen.UNKNOWN:
                unknown = None
            elif unknown is None:
                unknown = now
            if seen.screen is Screen.ATTACK_SEARCH:
                clouds = now
            # The army window may show when the question closes. If it stays, the game has begun
            # nothing: ``run`` closes it.
            window = seen.screen is Screen.ARMY_WINDOW
            if odd >= 2 and (not window or now - odd_since >= WINDOW_S):
                self._ignored = window
                if frame is not None:
                    self._save(frame, "ranked_unexpected")
                raise _Stop(f"unexpected screen instead of the opponent: {seen.screen.value}")
            searching = seen.screen is Screen.ATTACK_SEARCH
            most = CLOUDS_S if searching else CLOUDS_S + BLIND_S
            if now - clouds >= BLIND_S or now - start >= most:
                self._ignored = asked
                raise _Stop("no battle was recognised after the search")
            self._sleep(self._cfg.poll_interval_s)
            before = frame
            frame, seen = self._look_on(before)
            asked = frame is not before and self._asked(frame, seen)  # not an old picture
            if asked:
                if self._confirm():
                    # Nothing had begun before: the time counts from here.
                    start = clouds = self.begun_at = self._clock()
                unknown = None
                continue
            if (
                frame is not None
                and not saved
                and unknown is not None
                and self._clock() - unknown >= UNKNOWN_S
            ):
                saved = True
                self._save(frame, "ranked_scout")

    def _asked(self, frame: Frame | None, seen: Classification) -> bool:
        return frame is not None and seen.screen is Screen.UNKNOWN and confirm_shown(frame)

    def _unanswered(self) -> bool:
        """The question stands there and was never answered: no attack is used up."""
        try:
            return self._asked(*self._look()) and not self._answers()
        except Exception:
            return False

    def _answers(self) -> list[TapRecord]:
        """The taps on "Attack!" of the question that stands there."""
        return [tap for tap in self._tapper.taps if tap.button == CONFIRM]

    def _confirm(self) -> bool:
        """Answer the question with "Attack!"; one that stays all the same is closed."""
        if self._halt() and not self._answers():
            self.halted = self._ignored = True
            raise _Stop("asked to stop")
        if self._tapper.left(CONFIRM) <= 0:
            self._ignored = True  # the question is still there: ``run`` cancels it
            raise _Stop(no_effect(CONFIRM))
        left = self._tapper.left(CONFIRM)
        try:
            self._tapper.press(CONFIRM)
        except SessionLocked:
            raise
        except BotError as exc:
            log.warning(format_event("ranked_tap_failed", error=" ".join(str(exc).split())))
        return self._tapper.left(CONFIRM) < left  # sent, whether it failed or not

    # -- the way out, before anything has begun ------------------------------------------
    def _leave(self) -> tuple[bool, Screen | None]:
        """Close the window and the menu: (the village is shown, else the last screen)."""
        deadline = self._clock() + HOME_S
        last: Screen | None = None
        while True:
            try:
                frame, seen = self._look()
                last = seen.screen
                if self._is_out(frame, seen):
                    return True, None
                if self._asked(frame, seen) and self._tapper.left(CANCEL) > 0:
                    self._tapper.press(CANCEL)
                name = {
                    Screen.ARMY_WINDOW: "close_window",
                    Screen.ATTACK_MENU: "close_menu",
                }.get(last)
                if name is not None and self._tapper.left(name) > 0:
                    self._tapper.press(name)
                elif last is not Screen.UNKNOWN:
                    return False, last
            except SessionLocked:
                raise
            except BotError as exc:
                log.warning(format_event("ranked_leave_error", error=" ".join(str(exc).split())))
            if self._clock() >= deadline:
                return False, last
            self._sleep(self._cfg.poll_interval_s)

    def _is_out(self, _frame: Frame, seen: Classification) -> bool:
        """Whether everything this way in has opened is closed again."""
        return seen.screen is Screen.VILLAGE

    def _leave_quietly(self) -> None:
        try:
            self._leave()
        except Exception:
            log.exception("the way back after an interruption failed")
