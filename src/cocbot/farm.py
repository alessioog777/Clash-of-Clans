"""Farming in ``cocbot run --attack``: the attack routine between the village chores.

``Farm.handle`` is the handler of the village screen. It first does what the village
handler does (read the counters, collect), then starts one attack of ``attack.Attack``
when one is due:

- the village has been on screen for ``village.settle_s`` and no collect tap was sent in
  this tick;
- farming was not stopped (see below) and the limits of ``[farm]`` allow it: at most
  ``max_attacks`` per run and ``max_attacks_per_hour``, and ``min_interval_s`` since the
  start of the last one. The army is not read in the village (nothing on it shows whether
  it is ready without a tap); the interval gives it time, and a battle whose troop bar
  shows fewer than ``min_troops`` troop units is ended for free before anything is
  deployed (status ``skipped``);
- not every storage is full (``storage_fill.storages_full``: by its capacity where that is
  known, else by its bar), or ``full_interval_s`` is set and has passed since the start of the
  last attack that found a battle; a storage with a capacity whose counter was not read yet
  means: wait. Every attack forgets the storage values, so the next one waits until the
  village has confirmed new ones (two equal reads).

The attack keeps its own tapper, budgets and screen checks; this module never taps. What
follows an attack that was not made (the waits are in ``farm_results``):

- no village accepted (``no_target``): the next interval; from ``MAX_NO_TARGETS`` in a row on
  ``NO_TARGET_WAIT_S`` (searches cost gold, and a loot reader may read nothing for ever);
- given up before anything was deployed, home again (the zoom-out could not be proven, say):
  ``FREE_ABORT_WAITS_S``, longer each time in a row;
- nobody found (``no_opponent``: clouds to the end): ``NO_OPPONENT_WAITS_S``;
- the game ignored every tap on the attack button: the window is woken first
  (``WindowGame.wake_up``, which limits itself). That attack never began and does not count;
  the next one waits only ``WAKE_WAIT_S``.

Any other end is broken off (``_break_off``): the way home was not found, an error, troops
were out when it was given up, or a fresh frame after it does not show the village. Nothing
starts while the game is anywhere else; the supervisor deals with the screen (it closes a
window or restarts the game). Once the village is shown again farming goes on after
``AWAY_WAITS_S``, longer each time in a row, and not before ``BATTLE_S`` when a battle may have
been running. A ``done`` or ``skipped`` attack starts these counts again. Only a dry run,
Ctrl+C and an error that ends the run stop farming for good. An attack that a locked Windows
session interrupts (``SessionLocked``) counts as started: the supervisor waits for the unlock.

``before_attack`` (``cocbot run --items``: ``items_run.ItemsScheduler.before_attack``)
runs right before an attack that is due, with an ``Outlook``; when it returns False (the
village is not shown after it) the attack waits.

``once`` (``cocbot run --attack --once``) makes exactly one attack: ``ended`` then says how it
went and nothing starts any more. The user asked for this one, so full storages and the limits
of ``[farm]`` do not hold it back. A search that found no battle, or was given up for free, is
not the attack: it is repeated after ``ONCE_WAIT_S``, ``ONCE_TRIES`` in all. An attack
that was cut off may have fought, so it is the one. Broken off, it is over: no wait follows.
"""

import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

from cocbot.attack import Attack, AttackResult, AttackStatus, require_attack_screens
from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import BotError, SessionLocked
from cocbot.events import error_text, is_fatal
from cocbot.farm_config import STORAGE_NAMES, FarmConfig
from cocbot.farm_results import (
    AWAY_WAITS_S,
    BATTLE_S,
    FREE_ABORT_WAITS_S,
    MAX_FREE_ABORTS,
    NO_OPPONENT_WAITS_S,
    connection_lost,
    free_abort,
    ignored,
    no_battle,
    no_opponent,
    wait_after,
)
from cocbot.state import BarLooks, Resources, Screen
from cocbot.storage_fill import storages_full
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.farm")

HOUR_S = 3600.0
# Outcomes after which farming goes on.
_GOES_ON = (AttackStatus.DONE, AttackStatus.SKIPPED)
# From this many searches in a row without an accepted village on, farming waits this long.
MAX_NO_TARGETS = 3
NO_TARGET_WAIT_S = 3600.0
# The same for battles left at once because hardly any troops were there: each costs the
# search, and an army that is not ready three times needs more than ``min_interval_s``.
MAX_SKIPPED = 3
SKIPPED_WAIT_S = 900.0
# How long no attack starts after one that ended on the "Connection lost" window.
CONNECTION_WAIT_S = 120.0
# From the start of an attack whose taps were ignored to the next one, after the window was
# woken: the two taps took 14 s on 25.12., waking takes about 4 s.
WAKE_WAIT_S = 30.0
# With ``once``: so many searches until one finds a battle, and the time between two.
ONCE_TRIES = 3
ONCE_WAIT_S = 20.0
# After so long with a storage counter that cannot be read, ``free_s`` counts on no attack.
# A counter that can be read is confirmed within seconds; from 18.12. to 23.12. there were
# phases of 5 to 10 minutes without one.
UNREAD_S = 180.0

# Makes one attack on a device: ``cocbot run`` builds an ``attack.Attack`` for it.
AttackStarter = Callable[[Device], AttackResult]


@dataclass(frozen=True)
class Outlook:
    """What the farm knows right before a due attack."""

    # Attacks the run may still make (this one included).
    attacks_left: int
    # At most this many of them can start within the next hour ([farm] limits only: a
    # storage that fills up or a backoff can make it fewer).
    within_hour: int
    # The last attack of this run ended ``done`` (the army was there and an attack really
    # happened); False for the first one of a run and after one that was interrupted.
    last_done: bool
    # Every storage is full (``full_interval_s``): the attack brings no loot.
    full: bool = False


# Runs right before a due attack; False: the village is not shown, the attack waits.
BeforeAttack = Callable[[TickContext, Outlook], bool]


class Farm:
    """Village handler with attacks. One instance lives for the whole run."""

    def __init__(
        self,
        cfg: FarmConfig,
        settle_s: float,
        village: Handler,
        start_attack: AttackStarter,
        classifier: ScreenClassifier,
        before_attack: BeforeAttack | None = None,
        *,
        once: bool = False,
    ) -> None:
        self._cfg = cfg
        self._once = once
        # How the one attack of ``once`` ended (``control_files.ONCE_ENDS``); "" before that.
        self.ended = ""
        self._before_attack = before_attack
        self._settle_s = settle_s
        self._village = village
        self._start_attack = start_attack
        self._classifier = classifier
        # Start times of the attacks of this run.
        self.started: list[float] = []
        # Start of the last one that found a battle (or may have: it was interrupted).
        self.fought_at: float | None = None
        self.results: list[AttackResult] = []
        # Why farming stopped for this run; None while it goes on.
        self.stopped: str | None = None
        self._waiting: str | None = None
        # Searches in a row that accepted no village.
        self.no_targets = 0
        # Battles in a row that were left for want of troops.
        self.skipped = 0
        # Attacks in a row given up for free, and until when the next one waits for that.
        self.free_aborts = 0
        self.resume_at: float | None = None
        # Attacks in a row that were broken off, and how long the next one waits from the
        # moment the village is shown again; None: it was.
        self.broken_off = 0
        self._away_wait: float | None = None
        # The last attack has no result: an error or a locked session interrupted it.
        self._cut_off = False
        # Searches in a row that were given up in the clouds.
        self.no_opponents = 0
        # Since when only a counter that was not read holds the next attack back.
        self._unread_at: float | None = None
        # The bars of the storages as the village showed them last.
        self._bars: BarLooks = {}

    def handle(self, ctx: TickContext) -> None:
        self._village(ctx)
        self._bars = ctx.state.bars
        if self.stopped is not None or self.ended:
            return
        if self._away_wait is not None and ctx.classification.screen is Screen.VILLAGE:
            wait, self._away_wait = self._away_wait, None
            self.resume_at = max(ctx.now + wait, self.resume_at or 0.0)
            log.info(format_event("farm_village_back", wait_s=wait))
        why = self._not_now(ctx)
        if why is not None:
            if why != self._waiting:
                log.info(format_event("farm_wait", why=why))
            self._waiting = why
            return
        self._waiting = None
        if self._before_attack is not None:
            full = storages_full(ctx.state.resources, self._cfg, self._bars) is True
            if not self._before_attack(ctx, self.outlook(full)):
                log.info(format_event("farm_wait", why="before_attack"))
                return
        self._attack(ctx)

    def free_s(self, now: float, resources: Resources) -> float:
        """For so long no attack can be due, by the clocks and the storages (for the trips to
        the night village); ``inf``: none is, before something else changes."""
        cfg = self._cfg
        if self.stopped is not None or self.ended or len(self.started) >= cfg.max_attacks:
            return math.inf
        waits = [0.0]
        if self.started:
            waits.append(self.started[-1] + cfg.min_interval_s - now)
        hour = [at for at in self.started if now - at < HOUR_S]
        if len(hour) >= cfg.max_attacks_per_hour:
            waits.append(hour[-cfg.max_attacks_per_hour] + HOUR_S - now)
        if self.resume_at is not None:
            waits.append(self.resume_at - now)
        if self._away_wait is not None:
            waits.append(self._away_wait)
        if self._unread_at is not None and now - self._unread_at >= UNREAD_S:
            return math.inf
        if storages_full(resources, cfg, self._bars):
            if cfg.full_interval_s <= 0:
                return math.inf
            if self.fought_at is not None:
                waits.append(self.fought_at + cfg.full_interval_s - now)
        return max(waits)

    def outlook(self, full: bool = False) -> Outlook:
        cfg = self._cfg
        left = cfg.max_attacks - len(self.started)
        # Starts at 0, interval, 2 * interval, ... before the hour is over.
        interval = max(cfg.min_interval_s, cfg.full_interval_s) if full else cfg.min_interval_s
        by_interval = math.ceil(HOUR_S / interval) if interval > 0 else left
        within = min(left, cfg.max_attacks_per_hour, by_interval)
        ended = bool(self.results) and not self._cut_off
        last_done = ended and self.results[-1].status is AttackStatus.DONE
        return Outlook(left, within, last_done, full)

    def _not_now(self, ctx: TickContext) -> str | None:
        """Why no attack starts in this tick; None when one is due."""
        if ctx.classification.screen is not Screen.VILLAGE:
            return "not_village"
        if ctx.state.screen_age(ctx.now) < self._settle_s:
            return "settling"
        if ctx.state.last_collect_at == ctx.now:
            return "collected"
        if self._once:
            return self._once_waits(ctx.now)
        cfg = self._cfg
        if len(self.started) >= cfg.max_attacks:
            return "run_limit"
        if sum(1 for at in self.started if ctx.now - at < HOUR_S) >= cfg.max_attacks_per_hour:
            return "hour_limit"
        if self.started and ctx.now - self.started[-1] < cfg.min_interval_s:
            return "interval"
        if self.resume_at is not None and ctx.now < self.resume_at:
            return "backoff"
        full = storages_full(ctx.state.resources, cfg, self._bars)
        if full is None:
            self._unread_at = ctx.now if self._unread_at is None else self._unread_at
            return "resources_unknown"
        self._unread_at = None
        if full:
            wait = cfg.full_interval_s
            # A search without a battle (none accepted, or given up for free) does not count
            # as the attack of this interval: its own, shorter waits above are enough.
            if wait <= 0 or (self.fought_at is not None and ctx.now - self.fought_at < wait):
                return "storages_full"
        return None

    def _once_waits(self, now: float) -> str | None:
        if self.started and now - self.started[-1] < ONCE_WAIT_S:
            return "interval"
        return "backoff" if self.resume_at is not None and now < self.resume_at else None

    def _attack(self, ctx: TickContext) -> None:
        if not self._once:
            self._one(ctx)
            return
        before = len(self.results)
        woken = False
        try:
            self._one(ctx)
            # Its taps were ignored and the window was woken: that attack never began.
            woken = len(self.results) == before
        finally:
            result = self.results[-1] if len(self.results) > before else None
            if woken:
                pass  # the next one is the one attack
            elif result is None:
                self.ended = "interrupted"
            elif result.committed or result.report.deployed or result.status is AttackStatus.DONE:
                self.ended = "done"
            elif self.stopped is not None or len(self.started) >= ONCE_TRIES:
                self.ended = "no_battle"
            if self.ended:
                log.info(format_event("farm_once_end", end=self.ended))

    def _one(self, ctx: TickContext) -> None:
        self.started.append(ctx.now)
        fought_before, self.fought_at = self.fought_at, ctx.now
        log.info(format_event("farm_attack", number=len(self.started)))
        self._forget_storages(ctx)
        cut_off_before, self._cut_off = self._cut_off, True
        try:
            result = self._start_attack(ctx.device)
        except SessionLocked:
            # Not a failure of farming: the attack counts as started (it may have spent
            # gold), farming goes on after the unlock.
            log.warning(format_event("farm_attack_interrupted", reason="session_locked"))
            raise
        except BotError as exc:
            why = f"the attack failed: {error_text(exc)}"
            if is_fatal(exc):
                self._stop(why)
            else:
                self._break_off(why, battle=True)
            raise
        except BaseException:
            self._stop("the attack was interrupted")
            raise
        self._cut_off = False
        self.results.append(result)
        if no_battle(result):
            self.fought_at = fought_before
        how = {"status": result.status.value, "home": result.home, "reason": result.reason or "-"}
        log.info(format_event("farm_attack_end", **how))
        if ignored(result) and self._wake(ctx):
            self.started.pop()
            self.results.pop()
            self._cut_off = cut_off_before
            self.resume_at = ctx.now + WAKE_WAIT_S
            log.warning(format_event("farm_window_woken", wait_s=WAKE_WAIT_S))
            return  # the next tick looks at the screen
        self.no_opponents = self.no_opponents + 1 if no_opponent(result) else 0
        if result.status is AttackStatus.NO_TARGET:
            self.no_targets += 1
            if self.no_targets >= MAX_NO_TARGETS:
                self.resume_at = ctx.now + NO_TARGET_WAIT_S
                counts = {"searches": self.no_targets, "wait_s": NO_TARGET_WAIT_S}
                log.warning(format_event("farm_no_target_wait", **counts))
        elif result.status in _GOES_ON:
            self.no_targets = 0
            self.free_aborts = 0
            self.broken_off = 0
            self.skipped = self.skipped + 1 if result.status is AttackStatus.SKIPPED else 0
            if self.skipped >= MAX_SKIPPED:
                self.resume_at = ctx.now + SKIPPED_WAIT_S
                log.warning(format_event("farm_skipped_wait", wait_s=SKIPPED_WAIT_S))
        elif connection_lost(result):
            # The supervisor answers the window on the next ticks; farming goes on in the
            # village behind it. No cap: while the window is there there is no village tick.
            self.resume_at = ctx.now + CONNECTION_WAIT_S
            why = "attacked" if result.left_on is Screen.ATTACKED else "connection_lost"
            log.warning(format_event(f"farm_{why}", wait_s=CONNECTION_WAIT_S))
            return
        elif self.no_opponents:
            wait = ONCE_WAIT_S if self._once else wait_after(self.no_opponents, NO_OPPONENT_WAITS_S)
            self.resume_at = ctx.now + wait
            log.warning(format_event("farm_no_opponent", searches=self.no_opponents, wait_s=wait))
            return  # the next tick looks at the screen
        elif free_abort(result):
            self.free_aborts += 1
            if self._once and self.free_aborts >= MAX_FREE_ABORTS:
                self._stop(
                    f"{self.free_aborts} attacks in a row were given up before anything was "
                    f"deployed (last: {result.reason or '-'})"
                )
                return
            # The user waits for the one attack of ``once``: its few tries come soon.
            wait = ONCE_WAIT_S if self._once else wait_after(self.free_aborts, FREE_ABORT_WAITS_S)
            self.resume_at = ctx.now + wait
            log.warning(
                format_event("farm_backoff", aborts=self.free_aborts, wait_s=wait)
                + f" - nothing was deployed: {result.reason or '-'}"
            )
        else:
            why = f"attack status {result.status.value}: {result.reason or '-'}"
            if result.status is AttackStatus.DRY_RUN:
                self._stop(why)
            else:
                self._break_off(why, battle=not no_battle(result))
            return
        self._verify_home(ctx)

    @staticmethod
    def _wake(ctx: TickContext) -> bool:
        """Only the game of the window backend can be woken."""
        wake_up = getattr(ctx.game, "wake_up", None)
        return wake_up is not None and wake_up()

    @staticmethod
    def _forget_storages(ctx: TickContext) -> None:
        """An attack changes the storages (search fees, loot): their values from before
        are stale. Until the village has confirmed new ones, the storage check waits."""
        ctx.state.resources = replace(ctx.state.resources, **dict.fromkeys(STORAGE_NAMES, None))
        ctx.state.resources_at = ctx.now
        ctx.state.bars = {}

    def _verify_home(self, ctx: TickContext) -> None:
        """A fresh frame must show the village before anything else happens."""
        try:
            screen = self._classifier.classify(ctx.device.screenshot()).screen
        except BotError as exc:
            self._break_off(f"the village could not be verified: {error_text(exc)}")
            return
        if screen is not Screen.VILLAGE:
            self._break_off(f"the screen after the attack is {screen.value}, not the village")
            return
        log.info(format_event("farm_home"))

    def _break_off(self, why: str, *, battle: bool = False) -> None:
        """No attack before the village is shown again, and then a while later. ``battle``:
        troops may be out."""
        if self._once:
            self._stop(why)
            return
        self.broken_off += 1
        wait = wait_after(self.broken_off, AWAY_WAITS_S)
        self._away_wait = max(wait, BATTLE_S) if battle else wait
        log.warning(
            format_event("farm_broken_off", count=self.broken_off, wait_s=self._away_wait)
            + f" - {why}; farming goes on once the village is shown again"
        )

    def _stop(self, why: str) -> None:
        self.stopped = why
        log.warning(format_event("farm_stopped") + f" - {why}; no more attacks in this run")


def make_farm(
    config: Config,
    classifier: ScreenClassifier,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    templates_dir=None,
    before_attack: BeforeAttack | None = None,
    once: bool = False,
    made: Callable[[Farm], None] = lambda _farm: None,
) -> Callable[[Handler], Handler]:
    """For ``build_registry``: wraps the village handler into a ``Farm``. Every layout file
    of an attack is loaded and checked here, before the run starts. ``made`` gets the farm."""
    from cocbot.attack_layout import load_attack_layout
    from cocbot.enemy_aim import aim_for
    from cocbot.enemy_edge import edge_finder
    from cocbot.opponent import choice_for
    from cocbot.plan_trial import plan_turns
    from cocbot.scout_layout import load_scout_layout
    from cocbot.siege_trial import siege_trial_for
    from cocbot.vision import TEMPLATES_DIR
    from cocbot.zoom_dump import bar_dump_for, speed_dump_for, zoom_dump_for

    require_attack_screens(classifier)
    templates = TEMPLATES_DIR if templates_dir is None else templates_dir
    layout = load_attack_layout(config, templates)
    scout = load_scout_layout(config.scout.layout_file, templates, config.size)
    assert scout is not None  # load_attack_layout has refused a layout of another size
    choice = choice_for(config, layout, classifier, sleep, clock, scout.loot)
    zoom_dump = zoom_dump_for(config.logging.dir)
    speed_dump = speed_dump_for(config.logging.dir)
    bar_dump = bar_dump_for(config.capture.dir)
    aim = aim_for(config.zap, config.capture.dir)
    edges = edge_finder(config.edge_points, layout.battle)
    siege = siege_trial_for(config, layout.plan)

    def start_attack(device: Device) -> AttackResult:
        attack = Attack(
            config.scout,
            layout,
            scout,
            classifier,
            device,
            sleep=sleep,
            clock=clock,
            min_troops=config.farm.min_troops,
            zoom_dump=zoom_dump,
            speed_dump=speed_dump,
            bar_dump=bar_dump,
            aim=aim,
            edge_finder=edges,
            step_out=config.edge_points.step_out,
            turns=plan_turns(config.logging.dir),
            siege_trial=siege,
        )
        return attack.run(None, choice(device))

    def wrap(village: Handler) -> Handler:
        farm = Farm(
            config.farm, config.village.settle_s, village, start_attack, classifier, before_attack,
            once=once,
        )  # fmt: skip
        made(farm)
        return farm.handle

    return wrap
