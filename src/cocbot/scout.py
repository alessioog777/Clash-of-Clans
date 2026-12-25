"""The scout routine: search for an opponent, read the loot, go to the next one, go home.

From the home village: attack button, "find a match", the green button of the army window
(this starts the search), clouds, enemy village. There the loot is read (every value twice
in a row) and a decision callback is asked; by default every village is skipped. After the
last "next" the battle is ended, which costs nothing while no troop is deployed, and the
routine waits for the home village.

Nothing is ever deployed. The routine cannot tap a point: it can only press one of the five
buttons of the layout file by name, and ``ButtonTapper`` sends that tap only when a frame
shows the screen the button belongs to and a second frame, taken right before the tap,
still shows the anchors of that screen. The buttons of the enemy screens are checked
against the forbidden regions (map and troop bar) and against their areas in the code when
the layout is loaded and again before every tap. The one other input is a short drag of the
map after an ignored "next", with no card selected (``ButtonTapper.unstick``).

However a run ends (also by Ctrl+C), the routine first ends a battle that is on screen,
where that is known to be free (see ``_return_home``), and waits for the home village.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from cocbot.config import MAX_SCOUT_NEXT, ScoutConfig
from cocbot.device import Device, sends_input
from cocbot.errors import BotError, InputError, SessionLocked
from cocbot.geometry import Frame
from cocbot.handlers import TapLimiter
from cocbot.loot import LOOT_NAMES, Loot, confirm, differs, read_loot, value_text
from cocbot.scout_layout import ENEMY_SCREENS, ScoutLayout
from cocbot.scout_tap import ButtonTapper, TapRecord
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.troop_bar import TroopBar
from cocbot.vision import Classification, ScreenClassifier

log = logging.getLogger("cocbot.scout")

# Taps on the end-battle button while the routine finds its way home after giving up.
MAX_HOME_END_TAPS = 3
# While the clouds or an enemy village are on screen the way home is not given up before
# this many seconds: a search that is still running ends on an enemy village, whose battle
# would start with nobody there to end it.
MAX_HOME_WAIT_S = 600.0
# Screens on which leaving means that a battle can start by itself.
_UNATTENDED = ENEMY_SCREENS | {Screen.ATTACK_SEARCH}
# Screens that pass by themselves between two steps.
_IN_BETWEEN = frozenset({Screen.ATTACK_SEARCH, Screen.UNKNOWN})
# A new village can show before its "next" button: like a battle, but only for a moment.
BRIEF_BATTLE_S = 3.0


class ScoutStatus(StrEnum):
    # Every step worked and the game is back on the home village.
    DONE = "done"
    # The decision callback chose a village: the game stays on it.
    ACCEPTED = "accepted"
    # A dry run ends at the first tap, which is logged instead of sent.
    DRY_RUN = "dry_run"
    # Something unexpected happened; ``reason`` says what.
    ABORTED = "aborted"


@dataclass(frozen=True)
class ScoutedEnemy:
    number: int
    loot: Loot
    accepted: bool


@dataclass
class ScoutResult:
    status: ScoutStatus = ScoutStatus.ABORTED
    reason: str = ""
    # Whether the home village was on screen when the routine returned.
    home: bool = False
    # The last screen the way home saw when it did not reach the village.
    left_on: Screen | None = None
    enemies: list[ScoutedEnemy] = field(default_factory=list)
    taps: list[TapRecord] = field(default_factory=list)

    @property
    def next_taps(self) -> int:
        return sum(1 for tap in self.taps if tap.button == "next")


# Called with the loot of an enemy village; True = stay on this village. A decision with a
# method ``last_resort`` is asked again through it when it skipped a village and no "next"
# is possible any more (no tap left, or too late for one).
Decision = Callable[[Loot], bool]


def always_skip(_loot: Loot) -> bool:
    """The default decision: no village is good enough."""
    return False


class _Stop(Exception):
    """Ends the walk early with a status and a reason."""

    def __init__(self, status: ScoutStatus, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason


class Scout:
    """One instance scouts on one device; ``run`` may be called again."""

    def __init__(
        self,
        cfg: ScoutConfig,
        layout: ScoutLayout,
        classifier: ScreenClassifier,
        device: Device,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        on_enemy: Callable[[ScoutedEnemy], None] | None = None,
        read_bar: Callable[[Frame], TroopBar | None] | None = None,
    ) -> None:
        self._cfg = cfg
        self._layout = layout
        self._classifier = classifier
        self._device = device
        self._sleep = sleep
        self._clock = clock
        self._on_enemy = on_enemy
        self._read_bar = read_bar
        self._frame: Frame | None = None
        # When ``_frame`` was taken, and when the first of the battle frames seen in a row.
        self._frame_at = 0.0
        self._battle_at: float | None = None
        self._tapper: ButtonTapper | None = None
        # The way home found a battle that this run did not start and left it alone.
        self._foreign = False

    def run(self, max_next: int | None = None, decide: Decision = always_skip) -> ScoutResult:
        """Scout up to ``max_next`` + 1 villages. ``max_next`` counts the taps on "next",
        also those the game ignored: the gold a run can cost is bounded by it.
        """
        limit = self._cfg.max_next if max_next is None else max_next
        if type(limit) is not int or not 0 <= limit <= MAX_SCOUT_NEXT:
            raise InputError(f"max_next must be an integer between 0 and {MAX_SCOUT_NEXT}")
        # Four buttons that may be repeated, the "next" taps, the way home after a failure.
        budget = 4 * (1 + self._cfg.tap_retries) + limit + MAX_HOME_END_TAPS
        self._tapper = ButtonTapper(
            self._device,
            self._classifier,
            self._layout,
            TapLimiter(self._cfg.tap_min_interval_s),
            self._clock,
            budget,
            self._read_bar,
        )
        self._foreign = False
        result = ScoutResult(taps=self._tapper.taps)
        log.info(format_event("scout_start", max_next=limit))
        try:
            try:
                self._walk(result, limit, decide)
                result.status, result.home = ScoutStatus.DONE, True
            except _Stop as stop:
                result.status, result.reason = stop.status, stop.reason
            except SessionLocked:
                raise
            except BotError as exc:
                # A device or vision error, or a tap the tapper refused.
                result.status, result.reason = ScoutStatus.ABORTED, " ".join(str(exc).split())
            if result.status is ScoutStatus.ABORTED:
                result.home, result.left_on = self._return_home()
        except SessionLocked:
            # Nothing can be sent while the session is locked, not even the way home.
            log.warning(format_event("scout_interrupted", error="SessionLocked"))
            raise
        except BaseException as exc:
            # Ctrl+C or a bug, on the walk or on the way home after giving up: the game is
            # not left on an enemy village for that.
            self._interrupted(exc)
            raise
        if result.status is ScoutStatus.ABORTED:
            if result.left_on in _UNATTENDED and self._foreign:
                result.reason += (
                    f"; WARNING: the game was left on the screen {result.left_on.value!r}, "
                    "in a battle this run did not start: troops may be out, so nothing "
                    "was tapped and the battle ends by itself"
                )
            elif result.left_on in _UNATTENDED:
                result.reason += (
                    f"; WARNING: the game was left on the screen {result.left_on.value!r}: "
                    "a battle can start by itself, end it by hand"
                )
        elif result.status is ScoutStatus.DRY_RUN:
            result.home = self._look().screen is Screen.VILLAGE
        log.info(
            format_event(
                "scout_end",
                status=result.status.value,
                enemies=len(result.enemies),
                next_taps=result.next_taps,
                home=result.home,
                reason=result.reason or "-",
            )
        )
        return result

    def _interrupted(self, exc: BaseException) -> None:
        """The way home after Ctrl+C or a bug; raises nothing itself but a second Ctrl+C."""
        log.warning(
            format_event("scout_interrupted", error=type(exc).__name__)
            + " - going home first; Ctrl+C again stops at once"
        )
        try:
            home, left_on = self._return_home()
        except Exception:
            log.exception("the way home after an interruption failed")
            return
        screen = "-" if left_on is None else left_on.value
        log.log(
            logging.WARNING if left_on in _UNATTENDED else logging.INFO,
            format_event("scout_end", status="interrupted", home=home, left_on=screen),
        )

    def _look(self) -> Classification:
        self._frame_at = self._clock()
        self._frame = self._device.screenshot()
        seen = self._classifier.classify(self._frame)
        if seen.screen is not Screen.BATTLE:
            self._battle_at = None
        elif self._battle_at is None:
            self._battle_at = self._frame_at
        return seen

    def _unexpected(self, seen: Classification) -> None:
        """End the walk, but look again while a battle has shown only for a moment."""
        if self._battle_at is None or self._frame_at - self._battle_at >= BRIEF_BATTLE_S:
            raise _Stop(ScoutStatus.ABORTED, f"unexpected screen: {seen.screen.value}")

    def _walk(self, result: ScoutResult, limit: int, decide: Decision) -> None:
        seen = self._look()
        if seen.screen is not Screen.VILLAGE:
            raise _Stop(
                ScoutStatus.ABORTED,
                f"the game is not on the home village (screen: {seen.screen.value})",
            )
        cfg = self._cfg
        self._advance("attack", {Screen.ATTACK_MENU}, cfg.open_timeout_s)
        self._advance("find_match", {Screen.ARMY_WINDOW}, cfg.open_timeout_s)
        seen = self._advance(
            "start_search", {Screen.ATTACK_SEARCH, Screen.SCOUT}, cfg.react_timeout_s
        )
        assert self._tapper is not None
        # The countdown of the next enemy village cannot have started before this time:
        # the tap that started the search, then every look that still showed the clouds.
        since = self._tapper.taps[-1].at
        while True:
            since = self._await_enemy(seen, since)
            loot = self._confirmed_loot()
            try:
                accepted = bool(decide(loot))
            except SessionLocked:
                raise
            except Exception as exc:
                log.exception("the decision callback failed")
                raise _Stop(ScoutStatus.ABORTED, f"the decision callback failed: {exc}") from exc
            enemy = ScoutedEnemy(len(result.enemies) + 1, loot, accepted)
            result.enemies.append(enemy)
            fields = {name: value_text(getattr(loot, name)) for name in LOOT_NAMES}
            log.info(format_event("scout_enemy", number=enemy.number, accepted=accepted, **fields))
            if self._on_enemy is not None:
                try:
                    self._on_enemy(enemy)
                except Exception as exc:
                    log.exception("the enemy callback failed")
                    raise _Stop(ScoutStatus.ABORTED, f"the enemy callback failed: {exc}") from exc
            if accepted:
                raise _Stop(ScoutStatus.ACCEPTED, "the decision callback accepted this village")
            step = self._next(since, limit, loot)
            if step is None:
                if self._stay_after_all(loot, decide):
                    raise _Stop(ScoutStatus.ACCEPTED, "the last village of the search is taken")
                break
            seen, since = step
        seen = self._advance(
            "end_battle", {Screen.ATTACK_SEARCH, Screen.VILLAGE}, cfg.react_timeout_s
        )
        if seen.screen is not Screen.VILLAGE and (
            self._watch({Screen.VILLAGE}, cfg.home_timeout_s, _IN_BETWEEN | {Screen.LOADING})
            is None
        ):
            raise _Stop(ScoutStatus.ABORTED, "the home village did not appear in time")

    def _stay_after_all(self, loot: Loot, decide: Decision) -> bool:
        """Whether the village just skipped is still on screen and good enough at last."""
        last_resort = getattr(decide, "last_resort", None)
        if last_resort is None or not last_resort(loot):
            return False
        if self._look().screen not in ENEMY_SCREENS or self._frame is None:
            return False
        stays = not differs(read_loot(self._frame, self._layout.loot), loot)
        log.info(format_event("scout_last_resort", accepted=stays))
        return stays

    def _press(self, name: str, targets: set[Screen]) -> Classification | None:
        """Tap button ``name``. Returns None after the tap, or what the fresh frame showed
        when that already was one of ``targets`` (an earlier tap worked late: no tap).
        """
        assert self._tapper is not None
        button = self._layout.buttons[name]
        give_up = self._clock() + self._cfg.tap_min_interval_s + 2 * self._cfg.poll_interval_s
        while True:
            tapped, seen = self._tapper.press(name)
            if tapped:
                if not sends_input(self._device):
                    raise _Stop(
                        ScoutStatus.DRY_RUN,
                        f"dry run: the button {name!r} would be tapped; nothing was sent",
                    )
                return None
            if seen.screen in targets:
                return seen
            # A single unrecognised frame (an animation over an anchor) is looked at again.
            waiting = seen.screen in button.screens or seen.screen is Screen.UNKNOWN
            if not waiting or self._clock() >= give_up:
                raise _Stop(
                    ScoutStatus.ABORTED,
                    f"button {name!r} cannot be tapped (screen: {seen.screen.value})",
                )
            self._sleep(self._cfg.poll_interval_s)

    def _watch(
        self, targets: set[Screen], timeout_s: float, passing: frozenset[Screen] | set[Screen]
    ) -> Classification | None:
        """Look until one of ``targets`` shows (returned) or the time is over (None).

        Another screen ends the walk (a battle after a moment).
        """
        deadline = self._clock() + timeout_s
        while True:
            self._sleep(self._cfg.poll_interval_s)
            seen = self._look()
            if seen.screen in targets:
                return seen
            if seen.screen not in passing:
                self._unexpected(seen)
            if self._clock() >= deadline:
                return None

    def _advance(self, name: str, targets: set[Screen], timeout_s: float) -> Classification:
        """Press a button until one of ``targets`` shows; a tap without effect is repeated
        ``tap_retries`` times.
        """
        passing = self._layout.buttons[name].screens | {Screen.UNKNOWN}
        for _ in range(1 + self._cfg.tap_retries):
            seen = self._press(name, targets)
            if seen is None:
                seen = self._watch(targets, timeout_s, passing)
            if seen is not None:
                return seen
            log.warning(format_event("scout_tap_ignored", button=name))
        raise _Stop(ScoutStatus.ABORTED, f"tapping the button {name!r} had no effect")

    def _await_enemy(self, seen: Classification, since: float) -> float:
        """Wait through the clouds for the enemy village. Returns the time the last frame
        with clouds was taken (``since`` if there was none): the countdown of the village
        started after it.
        """
        timeout_s = self._cfg.search_timeout_s
        deadline = self._clock() + timeout_s
        while seen.screen is not Screen.SCOUT:
            if seen.screen is Screen.ATTACK_SEARCH:
                since = self._frame_at
            elif seen.screen not in _IN_BETWEEN:
                self._unexpected(seen)
            if self._clock() >= deadline:
                raise _Stop(
                    ScoutStatus.ABORTED, f"no enemy village appeared within {timeout_s:g} s"
                )
            self._sleep(self._cfg.poll_interval_s)
            seen = self._look()
        return since

    def _confirmed_loot(self) -> Loot:
        """The loot of the village on screen: every value that two reads in a row agree on.

        Only frames that show the scout screen are read. What is not confirmed within
        ``loot_timeout_s`` stays None.
        """
        assert self._frame is not None
        confirmed, previous = Loot(), None
        deadline = self._clock() + self._cfg.loot_timeout_s
        while True:
            current = read_loot(self._frame, self._layout.loot)
            confirmed = confirm(previous, current, confirmed)
            previous = current
            if confirmed.complete or self._clock() >= deadline:
                return confirmed
            self._sleep(self._cfg.poll_interval_s)
            if self._look().screen is not Screen.SCOUT:
                return confirmed

    def _next(self, since: float, limit: int, loot: Loot) -> tuple[Classification, float] | None:
        """Tap "next" until the game goes on: (what was seen, the earliest time the next
        countdown can have started). None = no tap is left, or it is too late for one: the
        caller ends the battle.

        ``since`` is the earliest time the countdown of the village on screen can have
        started, ``loot`` its confirmed loot. The game went on when the clouds show, or
        when they were missed and an enemy village with other loot is on screen. An ignored
        tap is followed by one drag of the map per village.
        """
        assert self._tapper is not None
        ignored = dragged = False
        while sum(1 for tap in self._tapper.taps if tap.button == "next") < limit:
            if self._clock() - since > self._cfg.next_deadline_s:
                log.warning(format_event("scout_next_too_late"))
                return None
            seen = None
            if ignored:
                dragged = dragged or self._tapper.unstick()
                seen = self._went_on(loot, 0.0)  # The ignored tap may have worked late.
            if seen is None:
                seen = self._press("next", {Screen.ATTACK_SEARCH} if ignored else set())
            if seen is None:
                seen = self._went_on(loot, self._cfg.react_timeout_s)
            if seen is not None:
                return seen, self._tapper.taps[-1].at
            ignored = True
            log.warning(format_event("scout_tap_ignored", button="next"))
        return None

    def _went_on(self, loot: Loot, timeout_s: float) -> Classification | None:
        """The clouds or a village with other loot than ``loot``; None = not in time."""
        deadline = self._clock() + timeout_s
        while True:
            self._sleep(self._cfg.poll_interval_s)
            seen = self._look()
            if seen.screen is Screen.ATTACK_SEARCH:
                return seen
            if seen.screen is Screen.SCOUT:
                assert self._frame is not None
                if differs(read_loot(self._frame, self._layout.loot), loot):
                    log.info(format_event("scout_clouds_missed"))
                    return seen
            elif seen.screen is not Screen.UNKNOWN:
                self._unexpected(seen)
            if self._battle_at is None and self._clock() >= deadline:
                return None

    def _return_home(self) -> tuple[bool, Screen | None]:
        """After giving up: wait for the home village and end a battle that is on screen
        while ending it is known to be free.

        That is known during the countdown (the "next" button is there: a deployment
        ends the countdown) and, after it, on a village this run itself searched for:
        this routine deploys nothing. A battle somebody else started shows the same red
        button once it has a star, with troops out: there nothing is sent, the battle
        ends by itself. Any other screen is left alone. Returns whether the village was
        reached and, if not, the last screen that was seen. The wait ends
        ``home_timeout_s`` after the last frame with clouds or an enemy village, but
        while those are on screen only after ``MAX_HOME_WAIT_S``: a search that is still
        running ends on an enemy village.
        """
        assert self._tapper is not None
        start = self._clock()
        deadline = start + self._cfg.home_timeout_s
        end_taps = 0
        last: Screen | None = None
        while True:
            try:
                seen = self._look()
                last = seen.screen
                if seen.screen is Screen.VILLAGE:
                    return True, None
                if seen.screen in ENEMY_SCREENS and sends_input(self._device):
                    searched = any(tap.button == "start_search" for tap in self._tapper.taps)
                    if seen.screen is not Screen.SCOUT and not searched:
                        if not self._foreign:
                            log.warning(format_event("scout_end_withheld", screen=last.value))
                        self._foreign = True
                    elif end_taps < MAX_HOME_END_TAPS:
                        tapped, _ = self._tapper.press("end_battle", free_only=not searched)
                        end_taps += int(tapped)
            except SessionLocked:
                raise
            except BotError as exc:
                log.warning(format_event("scout_home_error", error=" ".join(str(exc).split())))
            now = self._clock()
            if last in _UNATTENDED and sends_input(self._device):
                extended = min(now + self._cfg.home_timeout_s, start + MAX_HOME_WAIT_S)
                deadline = max(deadline, extended)
            if now >= deadline:
                if last in _UNATTENDED:
                    log.warning(format_event("scout_left_unattended", screen=last.value))
                return False, last
            self._sleep(self._cfg.poll_interval_s)
