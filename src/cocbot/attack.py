"""The attack routine: scout, fight by the plan, wait for the end, go home.

``Attack.run`` lets the scout routine (stage 3a) search until the decision callback
accepts a village, hands that village to ``attack_battle.Battle`` (troop bar, zoom,
deployment by the plan) and then goes the way home of ``attack_home.WayHome``: before
anything is deployed the free "end battle"; after that waiting for the battle to end by
itself, the result screen, what the game shows after it, the home village.

Every input after the scout routine goes through one ``AttackTapper``. However a run ends
(Ctrl+C and unexpected exceptions included) the way home is gone first. One call is at
most one attack.

``cocbot run --ranked`` gives a ``search`` of its own and ``counted``: that battle is one of a
tournament. It is never ended or surrendered, also not while nothing is deployed, and its speed
is left alone. While it lasts its plan goes on after whatever stopped it, and a battle the search
did not recognise is fought as soon as it shows (``_FightOn``). The farm does none of it.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from cocbot.attack_battle import Aim, BarDump, Battle, PlanStopped, TooFewTroops, ZoomDump
from cocbot.attack_edge import EdgeFinder
from cocbot.attack_home import WayHome
from cocbot.attack_layout import AttackLayout
from cocbot.attack_report import Report, format_report
from cocbot.attack_tap import AttackTapper, BarReader, Sight, TapRecord
from cocbot.battle_result import BattleResult
from cocbot.battle_speed import SpeedDump, SpeedUp
from cocbot.config import ScoutConfig
from cocbot.device import Device, sends_input
from cocbot.errors import BotError, SessionLocked, VisionError
from cocbot.geometry import Frame
from cocbot.plan_trial import PlanTurns
from cocbot.reward_choice import RewardChoice
from cocbot.scout import Decision, Scout, ScoutedEnemy, ScoutResult, ScoutStatus, always_skip
from cocbot.scout_layout import ScoutLayout
from cocbot.siege_trial import SiegeTrial
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.troop_bar import read_troop_bar
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.attack")

# Screens no attack can do without: the battle once a troop is down (its red button reads
# "Surrender") and the result screen with the way home. Without them every frame after the
# first deploy is unknown: the attack would stop after one unit and lose the battle.
ATTACK_NEEDS = (Screen.BATTLE_ACTIVE, Screen.BATTLE_RESULT)


# So many looks in a row must show a lit battle before the plan of a counted one goes on.
FIGHT_ON_LOOKS = 2


class Search(Protocol):
    """What finds the enemy village: ``scout.Scout``, or ``ranked_search.RankedSearch``."""

    def run(self, max_next: int | None, decide: Decision) -> ScoutResult: ...


def require_attack_screens(classifier: ScreenClassifier) -> None:
    """Refuse to attack while a screen of ``ATTACK_NEEDS`` has no definition."""
    missing = [screen.value for screen in ATTACK_NEEDS if not classifier.defines(screen)]
    if missing:
        raise VisionError(
            "attacking is refused: no screen definition for "
            + ", ".join(missing)
            + " (not captured in the English game yet)"
        )


class AttackStatus(StrEnum):
    # A village was attacked and the game is back on the home village.
    DONE = "done"
    # No village was accepted; the scout routine went home.
    NO_TARGET = "no_target"
    DRY_RUN = "dry_run"
    # The troop bar showed fewer troops than ``min_troops``: the battle was ended before
    # anything was deployed and the game is back on the home village.
    SKIPPED = "skipped"
    # Something unexpected happened; ``reason`` says what.
    ABORTED = "aborted"


@dataclass
class AttackResult:
    status: AttackStatus = AttackStatus.ABORTED
    reason: str = ""
    home: bool = False
    left_on: Screen | None = None
    # Whether the way home had to answer the "Connection lost" window.
    reconnected: bool = False
    scout: ScoutResult | None = None
    # Whether a tap was sent to the map: troops may be out.
    committed: bool = False
    report: Report = field(default_factory=Report)
    battle: BattleResult | None = None
    taps: list[TapRecord] = field(default_factory=list)


class _FightOn:
    """For ``WayHome.fight_on``: a counted battle is on screen, and its plan is not done or the
    game has added a troop since. For ``most_s`` from the first time on: a picture that stands
    still is no battle for ever."""

    def __init__(self, battle: Battle, most_s: float) -> None:
        self._battle = battle
        self._most_s = most_s
        self._until: float | None = None
        self._looks = 0

    def __call__(self, sight: Sight) -> bool:
        waits = sight.clear and (not self._battle.done or self._battle.can_lay(sight.bar))
        self._looks = self._looks + 1 if waits else 0
        if self._looks < FIGHT_ON_LOOKS:
            return False
        self._looks = 0
        if self._until is None:
            self._until = sight.at + self._most_s
        return sight.at < self._until


class Attack:
    """One instance attacks on one device; ``run`` may be called again."""

    def __init__(
        self,
        scout_cfg: ScoutConfig,
        layout: AttackLayout,
        scout_layout: ScoutLayout,
        classifier: ScreenClassifier,
        device: Device,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        read_bar: BarReader | None = None,
        on_enemy: Callable[[ScoutedEnemy], None] | None = None,
        min_troops: int = 0,
        zoom_dump: ZoomDump | None = None,
        speed_dump: SpeedDump | None = None,
        bar_dump: BarDump | None = None,
        aim: Aim | None = None,
        edge_finder: EdgeFinder | None = None,
        step_out: str = "off",
        turns: PlanTurns | None = None,
        search: Search | None = None,
        counted: bool = False,
        on_look: Callable[[Sight], None] | None = None,
        also_home: Callable[[Frame], bool] | None = None,
        by_button: bool = False,
        siege_trial: SiegeTrial | None = None,
    ) -> None:
        if type(min_troops) is not int or min_troops < 0:
            raise ValueError("min_troops must be a non-negative integer")
        require_attack_screens(classifier)
        self._min_troops = min_troops
        self._zoom_dump = zoom_dump
        self._speed_dump = speed_dump
        self._bar_dump = bar_dump
        self._aim = aim
        self._edge_finder = edge_finder
        self._step_out = step_out
        self._turns = turns or PlanTurns(None, on=False)
        self._layout = layout
        self._classifier = classifier
        self._device = device
        self._sleep = sleep
        self._clock = clock
        self._read_bar = read_bar or (lambda frame: read_troop_bar(frame, layout.bar))
        self._counted = counted
        self._on_look = on_look
        # Where a battle may lead to instead of the village (``WayHome``).
        self._also_home = also_home
        # The battle may show no resource counters (``attack_look``).
        self._by_button = by_button
        # Which siege machine is used, while two are compared; never in a battle that counts.
        self._siege_trial = None if counted else siege_trial
        # A ``begun`` search has started a battle, however it ended: that is waited out.
        self._scout: Search = search or Scout(
            scout_cfg,
            scout_layout,
            classifier,
            device,
            sleep=sleep,
            clock=clock,
            on_enemy=on_enemy,
            read_bar=self._read_bar,
        )

    def run(self, max_next: int | None = None, decide: Decision = always_skip) -> AttackResult:
        """Scout up to ``max_next`` + 1 villages and attack the first one ``decide``
        accepts. At most one attack per call."""
        timing = self._layout.plan.timing
        tapper = AttackTapper(
            self._device,
            self._classifier,
            self._layout,
            self._read_bar,
            self._clock,
            timing.tap_min_interval_s,
            counted=self._counted,
            by_button=self._by_button,
        )
        rules = self._layout.reward
        reward = None if rules is None else RewardChoice(tapper, rules)
        home = WayHome(
            tapper,
            self._layout.result,
            timing,
            self._sleep,
            self._clock,
            act=sends_input(self._device),
            speed=None
            if self._counted
            else SpeedUp(tapper, self._layout.battle.speed, self._speed_dump),
            reward=reward,
            patient=self._counted,
            on_look=self._on_look,
            also_home=self._also_home,
        )
        result = AttackResult(taps=tapper.taps)
        log.info(format_event("attack_start"))
        try:
            scouted = self._scout.run(max_next, decide)
        except SessionLocked:
            raise
        except BaseException as exc:
            if self._begun:
                self._interrupted(exc, result, tapper, home)
            raise
        result.scout = scouted
        if scouted.status is not ScoutStatus.ACCEPTED:
            result.status = {
                ScoutStatus.DONE: AttackStatus.NO_TARGET,
                ScoutStatus.DRY_RUN: AttackStatus.DRY_RUN,
            }.get(scouted.status, AttackStatus.ABORTED)
            result.reason, result.home, result.left_on = (
                scouted.reason,
                scouted.home,
                scouted.left_on,
            )
            if not self._begun:
                return self._end(result, tapper, home)
        too_few = False
        battle = self._battle(tapper, reward)
        battle.siege_trial, battle.enemy_at = self._siege_trial, scouted.enemy_at
        # A search that waited in the clouds: that time is not given a second time.
        home.clouds_from = getattr(self._scout, "begun_at", None)
        try:
            if scouted.status is ScoutStatus.ACCEPTED:
                too_few = self._fight(battle, result)
            if self._counted:
                home.fight_on = _FightOn(battle, timing.battle_timeout_s)
            result.home, result.left_on = home.go()
            while home.battle_waits:
                tapper.begin_anew()
                self._fight(battle, result)
                result.home, result.left_on = home.go()
        except SessionLocked:
            # Not even the way home can be sent while the session is locked: the
            # supervisor waits for the unlock and then looks at the screen afresh.
            log.warning(format_event("attack_interrupted", error="SessionLocked"))
            if self._siege_trial is not None:
                self._siege_trial.finish(result.report, None)
            raise
        except BaseException as exc:
            # Ctrl+C or a bug, in the battle or on the way home: the game is not left in
            # a battle for that.
            self._interrupted(exc, result, tapper, home)
            raise
        if self._counted and not result.reason and battle.left:
            result.reason = f"still in the troop bar at the end: {battle.left}"
        if result.home and tapper.committed and not result.reason:
            result.status = AttackStatus.DONE
        elif result.home and too_few and not tapper.committed:
            result.status = AttackStatus.SKIPPED
        if not result.home:
            screen = "-" if result.left_on is None else result.left_on.value
            result.reason = (result.reason + "; " if result.reason else "") + (
                f"the home village was not reached (last screen: {screen})"
            )
        return self._end(result, tapper, home)

    @property
    def _begun(self) -> bool:
        return getattr(self._scout, "begun", False)

    def _battle(self, tapper: AttackTapper, reward: RewardChoice | None) -> Battle:
        see = None if reward is None or not sends_input(self._device) else reward.see
        return Battle(
            tapper,
            self._layout,
            self._sleep,
            self._clock,
            self._min_troops,
            self._zoom_dump,
            self._bar_dump,
            on_sight=see,
            aim=self._aim,
            edge_finder=self._edge_finder,
            step_out=self._step_out,
            turns=self._turns,
            counted=self._counted,
        )

    @staticmethod
    def _fight(battle: Battle, result: AttackResult) -> bool:
        """The plan; ``result.reason`` says why it ended early. True: too few troops for it."""
        result.report, result.reason = battle.report, ""
        too_few = False
        try:
            battle.fight()
        except PlanStopped as stop:
            result.reason = str(stop)
            too_few = isinstance(stop, TooFewTroops)
        except SessionLocked:
            raise
        except BotError as exc:
            # A device or vision error, or an input the tapper refused for good.
            result.reason = " ".join(str(exc).split())
        if not result.reason and not battle.report.deployed:
            result.reason = "nothing was deployed: no step of the plan put a unit down"
        if result.reason:
            log.warning(format_event("attack_plan_stopped") + f" - {result.reason}")
        return too_few

    def _end(self, result: AttackResult, tapper: AttackTapper, home: WayHome) -> AttackResult:
        result.committed = tapper.committed
        result.battle = home.battle_result
        result.reconnected = home.reconnected
        if result.committed:
            log.info(format_report(result.report, result.battle))
        if self._siege_trial is not None:
            self._siege_trial.finish(result.report, result.battle)
        log.info(
            format_event(
                "attack_end",
                status=result.status.value,
                committed=result.committed,
                deployed=sum(result.report.deployed.values()),
                wasted=len(result.report.wasted),
                home=result.home,
                reason=result.reason or "-",
            )
        )
        return result

    def _interrupted(
        self, exc: BaseException, result: AttackResult, tapper: AttackTapper, home: WayHome
    ) -> None:
        """The way home after Ctrl+C or an exception nobody expected; never raises one of
        its own (a second Ctrl+C does end it)."""
        log.warning(
            format_event("attack_interrupted", error=type(exc).__name__)
            + " - going home first; Ctrl+C again stops at once"
        )
        result.reason = f"interrupted ({type(exc).__name__})"
        home.fight_on = None
        try:
            result.home, result.left_on = home.go()
        except Exception:
            log.exception("the way home after an interruption failed")
        self._end(result, tapper, home)
