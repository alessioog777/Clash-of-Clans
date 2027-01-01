"""The way home of the attack routine, from wherever a run stands.

One loop that looks and, per screen, does the one thing that leads home:

* an enemy village on which nothing is deployed: the free "end battle" (the tapper
  refuses it as soon as a troop may be out);
* a running battle, a reward popup, clouds, anything unknown: wait. On a reward popup
  ``reward_choice`` may tap one card, else it closes by itself; v1 never surrenders.
  Every look at a running battle goes to ``battle_speed.SpeedUp``, which taps the speed button;
* the result screen: read it (``battle_result.ResultWatch``), then "go home" (after a battle of the
  clan war the same button leads to the war map, see ``also_home``);
* the notification question and a news popup: their close button;
* the wish for a rating: "NEVER"; a lost connection: "TRY AGAIN";
* "star bonus earned": its one button, which claims the bonus;
* the star bonus chest: tap it until it is open, then "continue";
* the home village, lit, for ``HOME_SETTLE_S`` without another screen in between: done
  (the chest scene opens by itself a few seconds after the village first shows).

Every wait is bounded; what was last seen is returned when a bound is hit. In a battle that
counts (``patient``) ``fight_on`` may end the way home: the battle is on screen, and there still
is something to put down.
"""

import logging
from collections.abc import Callable

from cocbot.attack_plan import Timing
from cocbot.attack_tap import BUDGETS, FREE_END_SCREENS, AttackTapper, Outcome, Sight
from cocbot.battle_layout import MAP_SCREENS
from cocbot.battle_result import (
    BattleResult,
    ResultTemplates,
    ResultWatch,
    format_result,
    read_battle_result,
)
from cocbot.battle_speed import SpeedUp
from cocbot.errors import BotError, SessionLocked
from cocbot.geometry import Frame
from cocbot.reward_choice import RewardChoice
from cocbot.state import Screen
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.attack")

# The village must stay on screen this long before the run counts as home, in seconds.
HOME_SETTLE_S = 6.0
# The stars of a result fly in one after the other: after a battle that counts they are read only
# once the screen was shown so long. In the war (29.12.2026) the loot stands still from the start,
# and the first star lay there alone for about half a second; all was still after two.
STARS_S = 4.0
# A screen the routine only waits on is reported this often, in seconds.
WAIT_LOG_S = 15.0
BATTLE_SCREENS = MAP_SCREENS | {Screen.REWARD_POPUP}
# So long the clouds before a battle that counts may last; a search is never called off.
CLOUDS_S = 1800.0
_MAYBE_BATTLE = frozenset({Screen.UNKNOWN, Screen.ATTACK_SEARCH, Screen.BATTLE_RESULT})
_BUTTONS = {
    Screen.NOTIFICATION_POPUP: "notification_close",
    Screen.STAR_BONUS: "star_bonus_claim",
    Screen.BONUS_CHEST: "chest",
    Screen.CHEST_REWARD: "chest_continue",
    Screen.CARD_PACK: "card_pack",
}


class WayHome:
    def __init__(
        self,
        tapper: AttackTapper,
        templates: ResultTemplates,
        timing: Timing,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        *,
        act: bool = True,
        speed: SpeedUp | None = None,
        reward: RewardChoice | None = None,
        patient: bool = False,
        on_look: Callable[[Sight], None] | None = None,
        also_home: Callable[[Frame], bool] | None = None,
    ) -> None:
        self._tapper = tapper
        self._patient = patient
        # Asked at every look of a battle that counts whether its plan (still) has to be played.
        self.fight_on: Callable[[Sight], bool] | None = None
        # When the clouds before a battle that counts began, if somebody has waited in them.
        self.clouds_from: float | None = None
        # ``go`` ended because of it.
        self.battle_waits = False
        self._reward = reward
        # A battle that counts: also what is not known gets the time of a battle.
        self._battles = BATTLE_SCREENS | (_MAYBE_BATTLE if patient else frozenset())
        self._on_look = on_look
        # A screen no definition knows, from which the caller finds the village: it counts like it.
        self._also_home = also_home
        self._speed = speed
        self._templates = templates
        self._timing = timing
        self._sleep = sleep
        self._clock = clock
        # False for a dry run: only watch.
        self._act = act
        self._used: dict[str, int] = {}
        self._watch: ResultWatch | None = None
        self.battle_result: BattleResult | None = None

    def go(self) -> tuple[bool, Screen | None]:
        """Returns (the home village was reached, the last screen seen if it was not)."""
        timing = self._timing
        self.battle_waits = False
        start = self._clock()
        began = start if self.clouds_from is None else self.clouds_from
        deadline = start + timing.home_timeout_s
        last: Screen | None = None
        village_since: float | None = None
        reported = start
        while True:
            try:
                sight = self._tapper.look()
                if self._on_look is not None:
                    self._on_look(sight)
                now = sight.at
                if sight.screen is not last:
                    # Another screen is progress: the next wait starts anew.
                    deadline = max(deadline, now + timing.home_timeout_s)
                    reported = now
                last = sight.screen
                if self.fight_on is not None and self.fight_on(sight):
                    self.battle_waits = True
                    return False, last
                if self._arrived(sight):
                    village_since = now if village_since is None else village_since
                    if now - village_since >= HOME_SETTLE_S:
                        return True, None
                elif sight.screen is not Screen.UNKNOWN:
                    village_since = None
                if self._act:
                    if self._speed is not None:
                        self._speed.see(sight)
                    if self._reward is not None:
                        self._reward.see(sight)
                    self._step(sight)
            except SessionLocked:
                raise
            except BotError as exc:
                log.warning(format_event("attack_home_error", error=" ".join(str(exc).split())))
            now = self._clock()
            searching = last is Screen.ATTACK_SEARCH and not self._tapper.committed
            if self._patient and searching and now - began < CLOUDS_S:
                start = now  # the battle has not begun yet
            if last in self._battles:
                # A battle ends by itself: it gets its full time, but not more.
                deadline = max(
                    deadline, min(now + timing.home_timeout_s, start + timing.battle_timeout_s)
                )
            hard = start + timing.battle_timeout_s + 4 * timing.home_timeout_s
            if now >= min(deadline, hard):
                return False, last
            if last is not Screen.VILLAGE and now - reported >= WAIT_LOG_S:
                reported = now
                log.info(format_event("attack_waiting", screen="-" if last is None else last.value))
            self._sleep(timing.poll_interval_s)

    def _arrived(self, sight: Sight) -> bool:
        if sight.screen is Screen.UNKNOWN:
            return self._also_home is not None and self._also_home(sight.frame)
        return sight.screen is Screen.VILLAGE and sight.dimmed is not True

    @property
    def reconnected(self) -> bool:
        """Whether "Try again" of the "Connection lost" window was tapped on the way."""
        return self._used.get("try_again", 0) > 0

    def _press(self, kind: str, action: Callable[[], Outcome]) -> None:
        """One guarded input, unless the routine already spent what a run may send."""
        if self._used.get(kind, 0) >= BUDGETS[kind]:
            return
        if action().sent:
            self._used[kind] = self._used.get(kind, 0) + 1

    def _step(self, sight: Sight) -> None:
        screen = sight.screen
        if screen is not Screen.BATTLE_RESULT:
            self._watch = None
        if screen in FREE_END_SCREENS:
            self._press("end_battle", self._tapper.end_battle)
        elif screen is Screen.BATTLE_RESULT:
            if self._read_result(sight):
                self._press("go_home", lambda: self._tapper.button("go_home"))
        elif screen is Screen.POPUP:
            self._press("popup_close", self._tapper.popup_close)
        elif screen is Screen.RATE_DIALOG:
            self._press("rate_never", self._tapper.rate_never)
        elif screen is Screen.CONNECTION_LOST:
            self._press("try_again", self._tapper.try_again)
        elif screen in _BUTTONS:
            name = _BUTTONS[screen]
            self._press(name, lambda: self._tapper.button(name))

    def _read_result(self, sight: Sight) -> bool:
        """Read the result screen; True once it is read or was shown long enough."""
        if self._watch is None:
            self._watch = ResultWatch(sight.at, STARS_S if self._patient else 0.0)
        if self.battle_result is None:
            read = read_battle_result(sight.frame, self._templates)
            result = self._watch.add(sight.at, read)
            if result is not None:
                self.battle_result = result
                log.info(format_event("attack_result") + " " + format_result(result))
        return self.battle_result is not None
