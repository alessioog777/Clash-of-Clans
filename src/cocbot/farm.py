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

The attack keeps its own tapper, budgets and screen checks; this module never taps. A
search that accepted no village (``no_target``) waits for the next interval like any
other attack; from ``MAX_NO_TARGETS`` of them in a row on farming waits
``NO_TARGET_WAIT_S`` after each (every search costs gold, and a loot reader that reads
nothing would search on and on). An attack that was given up
before anything was deployed and that found its way home (``aborted``, not committed, home:
the zoom-out could not be proven, say) waits ``FREE_ABORT_WAITS_S`` (10 min after the
first, 30 min after the second) before the next one; ``MAX_FREE_ABORTS`` of them in a row
stop farming. When the game ignored every tap on the attack button, the window is woken
first (``WindowGame.wake_up``, which limits itself): that attack never began and does not
count, and the next one waits only ``WAKE_WAIT_S``. A ``done`` or ``skipped`` attack starts
the count of the given-up ones again. Any other outcome than ``done``,
``skipped`` or ``no_target`` stops farming for the rest of the run. After an attack a fresh
frame must show the village; otherwise farming stops too and the
supervisor deals with the screen on its next tick as with any other. An attack that a
locked Windows session interrupts (``SessionLocked``) counts as started but does not stop
farming: the supervisor waits for the unlock and looks at the screen afresh.

``before_attack`` (``cocbot run --items``: ``items_run.ItemsScheduler.before_attack``)
runs right before an attack that is due, with an ``Outlook``: how many attacks the run
may still make, how many of them can start within the next hour at most, and whether the
last attack of this run was ``done`` (the army was there and an attack really happened);
when it returns False (the village is not shown after it) the attack waits.

``once`` (``cocbot run --attack --once``) makes exactly one attack: ``ended`` then says how it
went and nothing starts any more. The user asked for this one, so full storages and the limits
of ``[farm]`` do not hold it back. A search that found no battle, or was given up for free, is
not the attack: it is repeated after ``ONCE_WAIT_S``, ``ONCE_TRIES`` in all. An attack
that was cut off may have fought, so it is the one.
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
from cocbot.farm_config import STORAGE_NAMES, FarmConfig
from cocbot.scout_tap import no_effect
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
# Waits before the next attack after the first and the second attack in a row that was
# given up for free (nothing deployed, home again); the third such attack stops farming.
FREE_ABORT_WAITS_S = (600.0, 1800.0)
MAX_FREE_ABORTS = len(FREE_ABORT_WAITS_S) + 1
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
    # The last attack of this run ended ``done``; False for the first one of a run.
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
        # Since when only a counter that was not read holds the next attack back.
        self._unread_at: float | None = None
        # The bars of the storages as the village showed them last.
        self._bars: BarLooks = {}

    def handle(self, ctx: TickContext) -> None:
        self._village(ctx)
        self._bars = ctx.state.bars
        if self.stopped is not None or self.ended:
            return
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
        # An attack interrupted by a locked session has no result: it does not count.
        last_done = (
            bool(self.results)
            and len(self.results) == len(self.started)
            and self.results[-1].status is AttackStatus.DONE
        )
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
        try:
            result = self._start_attack(ctx.device)
        except SessionLocked:
            # Not a failure of farming: the attack counts as started (it may have spent
            # gold), farming goes on after the unlock.
            log.warning(format_event("farm_attack_interrupted", reason="session_locked"))
            raise
        except BotError as exc:
            self._stop(f"the attack failed: {' '.join(str(exc).split())}")
            raise
        except BaseException:
            self._stop("the attack was interrupted")
            raise
        self.results.append(result)
        if _no_battle(result):
            self.fought_at = fought_before
        log.info(
            format_event(
                "farm_attack_end",
                status=result.status.value,
                home=result.home,
                reason=result.reason or "-",
            )
        )
        if _ignored(result) and self._wake(ctx):
            self.started.pop()
            self.results.pop()
            self.resume_at = ctx.now + WAKE_WAIT_S
            log.warning(format_event("farm_window_woken", wait_s=WAKE_WAIT_S))
            return  # the next tick looks at the screen
        if result.status is AttackStatus.NO_TARGET:
            self.no_targets += 1
            if self.no_targets >= MAX_NO_TARGETS:
                self.resume_at = ctx.now + NO_TARGET_WAIT_S
                log.warning(
                    format_event(
                        "farm_no_target_wait", searches=self.no_targets, wait_s=NO_TARGET_WAIT_S
                    )
                )
        elif result.status in _GOES_ON:
            self.no_targets = 0
            self.free_aborts = 0
            self.skipped = self.skipped + 1 if result.status is AttackStatus.SKIPPED else 0
            if self.skipped >= MAX_SKIPPED:
                self.resume_at = ctx.now + SKIPPED_WAIT_S
                log.warning(format_event("farm_skipped_wait", wait_s=SKIPPED_WAIT_S))
        elif _connection_lost(result):
            # The supervisor answers the window on the next ticks; farming goes on in the
            # village behind it. No cap: while the window is there there is no village tick.
            self.resume_at = ctx.now + CONNECTION_WAIT_S
            why = "attacked" if result.left_on is Screen.ATTACKED else "connection_lost"
            log.warning(format_event(f"farm_{why}", wait_s=CONNECTION_WAIT_S))
            return
        elif _free_abort(result):
            self.free_aborts += 1
            if self.free_aborts >= MAX_FREE_ABORTS:
                self._stop(
                    f"{self.free_aborts} attacks in a row were given up before anything was "
                    f"deployed (last: {result.reason or '-'})"
                )
                return
            # The user waits for the one attack of ``once``: its few tries come soon.
            wait = ONCE_WAIT_S if self._once else FREE_ABORT_WAITS_S[self.free_aborts - 1]
            self.resume_at = ctx.now + wait
            log.warning(
                format_event("farm_backoff", aborts=self.free_aborts, wait_s=wait)
                + f" - nothing was deployed: {result.reason or '-'}"
            )
        else:
            self._stop(f"attack status {result.status.value}: {result.reason or '-'}")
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
            self._stop(f"the village could not be verified: {' '.join(str(exc).split())}")
            return
        if screen is not Screen.VILLAGE:
            self._stop(f"the screen after the attack is {screen.value}, not the village")
            return
        log.info(format_event("farm_home"))

    def _stop(self, why: str) -> None:
        self.stopped = why
        log.warning(format_event("farm_stopped") + f" - {why}; no more attacks in this run")


def _connection_lost(result: AttackResult) -> bool:
    """Whether ``result`` ended by the "Connection lost" window: no fault of farming. It is
    still shown, or the way home has answered it (25.12.: it came with the first troop, the
    game was home again, and farming stopped for the whole run). Nor is the result of an
    attack on the own village that came before the battle."""
    if result.status is not AttackStatus.ABORTED:
        return False
    if result.left_on is Screen.ATTACKED:
        # Also when the game loaded again in a battle, after a lost connection.
        return not result.home and (result.reconnected or _no_battle(result))
    return result.reconnected if result.home else result.left_on is Screen.CONNECTION_LOST


def _no_battle(result: AttackResult) -> bool:
    """Whether ``result`` was only a search: no village accepted, or it ended (given up,
    connection lost) before the attack was committed to one."""
    if result.status is AttackStatus.NO_TARGET:
        return True
    return (
        result.status is AttackStatus.ABORTED
        and not result.committed
        and not result.report.deployed
    )


def _ignored(result: AttackResult) -> bool:
    """Whether the village stayed on screen although the attack button was tapped."""
    return _free_abort(result) and result.reason == no_effect("attack")


def _free_abort(result: AttackResult) -> bool:
    """Whether ``result`` is an attack given up before anything was deployed, and the
    game is home again."""
    return (
        result.status is AttackStatus.ABORTED
        and result.home
        and not result.committed
        and not result.report.deployed
    )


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
    from cocbot.vision import TEMPLATES_DIR
    from cocbot.zoom_dump import bar_dump_for, speed_dump_for, zoom_dump_for

    require_attack_screens(classifier)
    templates = TEMPLATES_DIR if templates_dir is None else templates_dir
    layout = load_attack_layout(config, templates)
    scout = load_scout_layout(config.scout.layout_file, templates, config.size)
    assert scout is not None  # load_attack_layout has refused a layout of another size
    choice = choice_for(config, layout, classifier, sleep, clock)
    zoom_dump = zoom_dump_for(config.logging.dir)
    speed_dump = speed_dump_for(config.logging.dir)
    bar_dump = bar_dump_for(config.capture.dir)
    aim = aim_for(config.zap, config.capture.dir)
    edges = edge_finder(config.edge_points, layout.battle)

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
