"""The attack routine: scout, fight by the plan, wait for the end, go home.

``Attack.run`` lets the scout routine (stage 3a) search until the decision callback
accepts a village, hands that village to ``attack_battle.Battle`` (troop bar, zoom,
deployment by the plan) and then goes the way home of ``attack_home.WayHome``: before
anything is deployed the free "end battle"; after that waiting for the battle to end by
itself, the result screen, what the game shows after it, the home village.

Every input after the scout routine goes through one ``AttackTapper``. However a run ends
(Ctrl+C and unexpected exceptions included) the way home is gone first. One call is at
most one attack.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from cocbot.attack_battle import Aim, BarDump, Battle, PlanStopped, TooFewTroops, ZoomDump
from cocbot.attack_edge import EdgeFinder
from cocbot.attack_home import WayHome
from cocbot.attack_layout import AttackLayout
from cocbot.attack_report import Report, format_report
from cocbot.attack_tap import AttackTapper, BarReader, TapRecord
from cocbot.battle_result import BattleResult
from cocbot.battle_speed import SpeedDump, SpeedUp
from cocbot.config import ScoutConfig
from cocbot.device import Device, sends_input
from cocbot.errors import BotError, SessionLocked, VisionError
from cocbot.plan_trial import PlanTurns
from cocbot.reward_choice import RewardChoice
from cocbot.scout import Decision, Scout, ScoutedEnemy, ScoutResult, ScoutStatus, always_skip
from cocbot.scout_layout import ScoutLayout
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.troop_bar import read_troop_bar
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.attack")

# Screens no attack can do without: the battle once a troop is down (its red button reads
# "Surrender") and the result screen with the way home. Without them every frame after the
# first deploy is unknown: the attack would stop after one unit and lose the battle.
ATTACK_NEEDS = (Screen.BATTLE_ACTIVE, Screen.BATTLE_RESULT)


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
        self._scout = Scout(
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
            speed=SpeedUp(tapper, self._layout.battle.speed, self._speed_dump),
            reward=reward,
        )
        result = AttackResult(taps=tapper.taps)
        log.info(format_event("attack_start"))
        scouted = self._scout.run(max_next, decide)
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
            return self._end(result, tapper, home)
        battle = Battle(
            tapper,
            self._layout,
            self._sleep,
            self._clock,
            self._min_troops,
            self._zoom_dump,
            self._bar_dump,
            on_sight=None if reward is None or not sends_input(self._device) else reward.see,
            aim=self._aim,
            edge_finder=self._edge_finder,
            step_out=self._step_out,
            turns=self._turns,
        )
        too_few = False
        result.report = battle.report
        try:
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
            result.home, result.left_on = home.go()
        except SessionLocked:
            # Not even the way home can be sent while the session is locked: the
            # supervisor waits for the unlock and then looks at the screen afresh.
            log.warning(format_event("attack_interrupted", error="SessionLocked"))
            raise
        except BaseException as exc:
            # Ctrl+C or a bug, in the battle or on the way home: the game is not left in
            # a battle for that.
            self._interrupted(exc, result, tapper, home)
            raise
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

    @staticmethod
    def _end(result: AttackResult, tapper: AttackTapper, home: WayHome) -> AttackResult:
        result.committed = tapper.committed
        result.battle = home.battle_result
        result.reconnected = home.reconnected
        if result.committed:
            log.info(format_report(result.report, result.battle))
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
        try:
            result.home, result.left_on = home.go()
        except Exception:
            log.exception("the way home after an interruption failed")
        self._end(result, tapper, home)
