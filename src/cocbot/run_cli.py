"""``cocbot run``: which routines go into the loop, and the loop itself.

With ``[bot] detect_account`` the run has two parts under one control: the look at the
account (``account_run``), then the routines with what was read. A dry run does not look.
"""

import argparse
import logging
import time
from collections.abc import Callable
from dataclasses import replace
from functools import partial

from cocbot import scaled
from cocbot.account_run import detect_account
from cocbot.apprentice_run import chain, make_apprentice_routine
from cocbot.army_run import make_army_routine
from cocbot.castle_request import make_castle_routine
from cocbot.castle_wait import make_castle_wait
from cocbot.config import Config
from cocbot.control import RunControl, make_control
from cocbot.control_files import RANKED_REASON
from cocbot.equipment_cli import add_to_run
from cocbot.errors import InputError
from cocbot.farm import Farm, make_farm
from cocbot.game import AdbGame
from cocbot.handlers import DryRunSession, build_registry
from cocbot.items_cli import dump_saver, items_for_run, items_village_wrap
from cocbot.night_home import add_way_home
from cocbot.night_run import check_play, night_for_run, night_village_wrap
from cocbot.obstacles_cli import obstacles_village_wrap
from cocbot.ranked_run import RankedRoutine, make_ranked
from cocbot.ranked_status import StatusFile
from cocbot.research_cli import research_village_wrap
from cocbot.rewards_cli import rewards_village_wrap
from cocbot.scout_home import stray_clouds
from cocbot.supervisor import Handler, HandlerRegistry, Supervisor, TickContext
from cocbot.unknown_dump import unknown_dump_for
from cocbot.upgrade_menu_close import StrayCloser
from cocbot.upgrade_run import make_upgrader
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier, load_screens
from cocbot.win32 import go_first

log = logging.getLogger("cocbot.cli")


def build_classifier(config: Config) -> ScreenClassifier:
    definitions = load_screens(
        config.vision.screens_file, TEMPLATES_DIR, config.vision, config.size
    )
    return ScreenClassifier(definitions, config.vision.min_score, config.vision.ambiguity_margin)


def cmd_run(
    args: argparse.Namespace,
    config: Config,
    session_factory,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> int:
    if args.max_ticks is not None and args.max_ticks < 1:
        raise InputError(f"--max-ticks must be at least 1, got {args.max_ticks}")
    check_play(args)
    if args.castle is not None:
        config = replace(config, castle=replace(config.castle, enabled=args.castle))
    if not args.dry_run:
        go_first()
    classifier = build_classifier(config)
    control = make_control(config.logging.dir, args)
    if args.ranked:
        # Before the state of the run: when it is cut off now, no battle was begun.
        StatusFile(config.logging.dir, control.state.run_id, time.time).save()
    if not config.bot.detect_account or args.dry_run:
        registry = _run_registry(args, config, classifier, control, sleep, clock)
        make = _supervisors(args, _session(args, session_factory), classifier, sleep, clock)
        return _run_loop(make(config, registry, control), control, args.max_ticks)
    make = _supervisors(args, _session(args, session_factory), classifier, sleep, clock)
    try:
        with control:
            found = detect_account(
                config,
                classifier,
                control,
                partial(make, config),
                sleep=sleep,
                clock=clock,
                farms=args.attack and not args.ranked,
            )
            if found is not None:
                registry = _run_registry(args, found, classifier, control, sleep, clock)
                supervisor = make(found, registry, control)
                supervisor.run(args.max_ticks)
    except KeyboardInterrupt:
        found = None
    if found is None:
        print("stopped")
        return 0
    print(f"stopped after {supervisor.ticks} tick(s)")
    return 0


def _session(args: argparse.Namespace, session_factory):
    session = session_factory()
    if args.dry_run:
        session = DryRunSession(session)
        log.info("dry run: taps, swipes and watchdog restarts are logged, not carried out")
    return session


def _run_loop(supervisor: Supervisor, control: RunControl, max_ticks: int | None) -> int:
    try:
        with control:
            supervisor.run(max_ticks)
    except KeyboardInterrupt:
        # Ctrl+C is the intended way to stop: game and emulator are left running.
        supervisor.log_stop("interrupt")
        print("stopped")
        return 0
    print(f"stopped after {supervisor.ticks} tick(s)")
    return 0


def _run_registry(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    control: RunControl,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> HandlerRegistry:
    """The routines of this run, as its switches and the configuration say."""
    if args.ranked:
        return _ranked_registry(args, config, classifier, control, sleep, clock)
    if args.walls_only:
        menu = config.upgrade.menu.only_walls()
        config = replace(config, upgrade=replace(config.upgrade, menu=menu))
    # Magic items (--items, [items] enabled): potions before an attack, treats, inside the farm.
    items = items_for_run(args, config, classifier, sleep, clock)
    hook: dict = {} if items is None else {"before_attack": items.before_attack}
    # The farm itself, for ``--once`` and ``--night-farm``: it is built with the registry.
    farms: list[Farm] = []
    if args.once or args.night_farm:
        hook |= {"once": args.once, "made": farms.append}
    farm = make_farm(config, classifier, sleep=sleep, clock=clock, **hook) if args.attack else None
    farm = items_village_wrap(items, farm)
    upgrade = make_upgrader(config, classifier, sleep=sleep, clock=clock) if args.upgrade else None
    extra: dict[str, object] = {} if upgrade is None else {"upgrade": upgrade}
    if args.army:
        army = make_army_routine(config, classifier, sleep=sleep, clock=clock)
        if upgrade is not None and upgrade.menu is not None:
            army.hero_buys = upgrade.menu.hero_buys
        extra["army"] = army.wrap
    # Lab research (--research, [research] enabled) runs inside the farm's wrapper.
    wrapped = research_village_wrap(args, config, classifier, farm, sleep, clock)
    apprentice = make_apprentice_routine(config, classifier, sleep=sleep, clock=clock)
    if apprentice is not None:  # [apprentice] enabled: after the army, before the attack
        extra["army"] = chain(extra.get("army"), apprentice.wrap)  # type: ignore[arg-type]
    _add_castle(config, classifier, extra, sleep, clock)
    if (upgrade is not None and upgrade.menu is not None) or wrapped is not farm:
        # The builder menu or research is on: a menu, placement or popup left open is closed.
        extra["closers"] = StrayCloser(classifier, clock).handlers()
    add_to_run(config, classifier, extra, sleep, clock)  # [equipment] enabled: after them
    if args.attack:  # the clouds of a search nobody waits in
        clouds = stray_clouds(config, classifier, sleep=sleep, clock=clock)
        extra["closers"] = {**extra.get("closers", {}), **clouds}  # type: ignore[dict-item]
    farm = obstacles_village_wrap(args, config, classifier, wrapped, sleep, clock)
    farm = rewards_village_wrap(config, classifier, farm, sleep, clock)
    # --night: a trip to the night village when nothing else sent an input in this tick.
    night = night_for_run(
        args, config, classifier, control.asked_to_halt, sleep, clock,
        home=lambda: farms[0] if farms else None,
    )  # fmt: skip
    farm = night_village_wrap(night, farm, extra)
    if night is None:  # it may still be started there
        add_way_home(config, classifier, extra, sleep, clock)
    if args.once:
        at = (lambda: farms[0]) if night is None else (lambda: night[0].pace)
        control.ended = lambda: at().ended
    return build_registry(config, classifier, sleep=sleep, farm=farm, **extra)


def _add_castle(config: Config, classifier: ScreenClassifier, extra: dict, sleep, clock) -> None:
    """[castle] enabled: the clan is asked for troops, before the next attack."""
    castle = make_castle_routine(config, classifier, sleep=sleep, clock=clock)
    if castle is not None:
        extra["army"] = chain(extra.get("army"), castle.wrap)


def _not_wide(village: Handler) -> Handler:
    """Before anything of a ranked run is done in the village."""

    def handle(ctx: TickContext) -> None:
        scaled.require_usual("ranked attacks")
        village(ctx)

    return handle


def _ranked_registry(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    control: RunControl,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> HandlerRegistry:
    """Ranked battles go alone: of what the configuration switches on for other runs only the
    request for castle troops is here, and the wait for them."""
    routines: list[RankedRoutine] = []
    extra: dict[str, object] = {}
    army = None
    if args.army:
        army = make_army_routine(config, classifier, sleep=sleep, clock=clock)
        extra["army"] = army.wrap
    halt = control.asked_to_halt
    castle = make_castle_wait(config, classifier, halt=halt, sleep=sleep, clock=clock)
    ranked = make_ranked(
        config, classifier, run_id=control.state.run_id, halt=halt,
        save=dump_saver(config.capture.dir), once=args.once, sleep=sleep, clock=clock,
        made=routines.append, not_ready=lambda: "" if army is None else army.failed,
        castle=castle,
    )  # fmt: skip
    extra["army"] = chain(extra.get("army"), _not_wide)  # type: ignore[arg-type]
    add_way_home(config, classifier, extra, sleep, clock)
    control.end_reason = RANKED_REASON
    control.ended = lambda: routines[0].ended if routines else ""
    return build_registry(config, classifier, sleep=sleep, farm=ranked, **extra)


def _supervisors(
    args: argparse.Namespace,
    session,
    classifier: ScreenClassifier,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> Callable[..., Supervisor]:
    """Builds the loop of a run: ``make(config, registry, control)``."""

    def make(config: Config, registry: HandlerRegistry, control) -> Supervisor:
        lock_state = None
        if config.bot.backend == "window":
            # The window backend has one game object for the whole run: it is not tied to a
            # device connection.
            def game_factory(_device):
                return session.game

            # Input is ignored while the Windows session is locked: the loop pauses then.
            lock_state = session.lock_state
        else:

            def game_factory(device):
                return AdbGame(
                    device.adb,
                    config.game,
                    poll_interval_s=config.timeouts.poll_interval_s,
                    sleep=sleep,
                    clock=clock,
                )

        return Supervisor(
            config,
            session,
            classifier,
            registry,
            game_factory=game_factory,
            sleep=sleep,
            clock=clock,
            dry_run=args.dry_run,
            unknown_dump=unknown_dump_for(config.capture.dir),
            lock_state=lock_state,
            control=control,
        )

    return make
