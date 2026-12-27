"""The command ``cocbot attack``."""

import argparse
import contextlib
import sys
from collections.abc import Callable
from dataclasses import replace

from cocbot.attack import Attack, AttackStatus, require_attack_screens
from cocbot.attack_layout import load_attack_layout
from cocbot.attack_plan import edge_first
from cocbot.battle_layout import EDGES
from cocbot.battle_result import format_result
from cocbot.config import MAX_SCOUT_NEXT, Config
from cocbot.device import Device
from cocbot.enemy_aim import aim_for
from cocbot.enemy_edge import edge_finder
from cocbot.errors import InputError, VisionError
from cocbot.handlers import DryRunDevice
from cocbot.loot import format_loot
from cocbot.opponent import choice_for
from cocbot.plan_trial import plan_turns
from cocbot.scout import ScoutedEnemy
from cocbot.scout_cli import scout_layout
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier
from cocbot.zoom_dump import bar_dump_for, speed_dump_for, zoom_dump_for

EXIT_ATTACK_ABORTED = 3


def add_parsers(commands: argparse._SubParsersAction) -> None:
    attack = commands.add_parser(
        "attack",
        help="search for an opponent with enough loot, attack it by the plan and return home",
    )
    attack.add_argument(
        "--max-next",
        type=int,
        metavar="N",
        help=f'at most this many taps on "next" (0..{MAX_SCOUT_NEXT}, default: scout.max_next)',
    )
    attack.add_argument(
        "--edge",
        choices=EDGES,
        help="the edge tried first; the others follow in the plan's order (default: the plan)",
    )
    attack.add_argument(
        "--dry-run", action="store_true", help="log the first tap instead of sending it and stop"
    )


def cmd_attack(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], Device],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> int:
    if args.max_next is not None and not 0 <= args.max_next <= MAX_SCOUT_NEXT:
        raise InputError(f"--max-next must be between 0 and {MAX_SCOUT_NEXT}, got {args.max_next}")
    layout = load_attack_layout(config, TEMPLATES_DIR)
    if args.edge is not None:
        layout = replace(layout, plan=edge_first(layout.plan, args.edge))
    if not classifier.has_definitions:
        raise VisionError(f"no screen definitions for {config.size} frames: nothing can be tapped")
    require_attack_screens(classifier)
    device = connect()
    if args.dry_run:
        device = DryRunDevice(device)

    scout = scout_layout(config)
    choice = choice_for(config, layout, classifier, sleep, clock, scout.loot)

    def show(enemy: ScoutedEnemy) -> None:
        verdict = "attack" if enemy.accepted else "skip"
        print(f"enemy {enemy.number}: {format_loot(enemy.loot)} -> {verdict}", flush=True)

    attack = Attack(
        config.scout,
        layout,
        scout,
        classifier,
        device,
        sleep=sleep,
        clock=clock,
        on_enemy=show,
        zoom_dump=zoom_dump_for(config.logging.dir),
        speed_dump=speed_dump_for(config.logging.dir),
        bar_dump=bar_dump_for(config.capture.dir),
        aim=aim_for(config.zap, config.capture.dir),
        edge_finder=edge_finder(config.edge_points, layout.battle),
        step_out=config.edge_points.step_out,
        turns=plan_turns(config.logging.dir),
    )
    result = attack.run(args.max_next, choice(device))
    aborted = result.status is AttackStatus.ABORTED
    deployed = sum(result.report.deployed.values())
    lines = [
        f"{result.status.value}: {deployed} unit(s) deployed, "
        f"{len(result.report.wasted)} tap(s) without effect, "
        f"home village: {'yes' if result.home else 'no'}"
    ]
    if result.battle is not None:
        lines.append(f"result: {format_result(result.battle)}")
    # A closed output pipe made the routine go home; it does not hide the exit code.
    with contextlib.suppress(OSError):
        print("\n".join(lines))
    if result.reason:
        with contextlib.suppress(OSError):
            print(result.reason, file=sys.stderr if aborted else sys.stdout)
    return EXIT_ATTACK_ABORTED if aborted else 0
