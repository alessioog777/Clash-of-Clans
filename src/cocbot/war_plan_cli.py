"""``cocbot war-plan``: which army a member should take against an enemy base, and how.

``--profile IMAGE ... --base IMAGE`` works on saved pictures: no device, no lock, nothing sent.
``--member N --enemy M`` gets the pictures from the running game (``war_plan_hand``) and writes
the plan to ``war_plan.json`` in the log directory. Both numbers are the user's; it never attacks,
never requests troops and never picks a base. ``--friend`` words it for a member of the clan.
"""

import argparse
import contextlib
import time
from collections.abc import Callable
from pathlib import Path

from cocbot.config import Config
from cocbot.control import RunControl
from cocbot.control_files import WAR_REASON, write_json
from cocbot.errors import InputError
from cocbot.geometry import Frame
from cocbot.items_cli import dump_saver
from cocbot.screencap import decode_frame
from cocbot.vision import ScreenClassifier
from cocbot.war_advice import shipped_rules
from cocbot.war_hand import STOPS, WarStatus
from cocbot.war_plan import WarPlan, plan_for_friend, plan_for_own
from cocbot.war_plan_hand import make_plan_hand

PLAN_FILE = "war_plan.json"
MOST_BASES = 50
MIN_CAMP = 100


def add_war_plan_parser(commands: argparse._SubParsersAction) -> None:
    plan = commands.add_parser(
        "war-plan",
        help="advise an army, a side and castle troops for one war attack (never attacks)",
        description="Reads the profile of a member and one enemy base and says which army fits, "
        "from which side to attack, in which order, and what to request for the clan castle.",
    )
    plan.add_argument("--profile", nargs="+", type=Path, metavar="IMAGE",
                      help="saved pictures of one profile, scrolled once and twice")  # fmt: skip
    plan.add_argument("--base", type=Path, metavar="IMAGE",
                      help="saved, zoomed out scout picture of the enemy base")  # fmt: skip
    plan.add_argument("--member", type=int, metavar="N",
                      help="live: the number of our member on the war map")  # fmt: skip
    plan.add_argument("--enemy", type=int, metavar="N",
                      help="live: the number of the enemy base")  # fmt: skip
    plan.add_argument("--hall", type=int, metavar="N",
                      help="the attacker's town hall, if the profile does not tell it")  # fmt: skip
    plan.add_argument("--camp", type=int, metavar="PLACES",
                      help="troop places of the attacker's camps (default: full size)")  # fmt: skip
    plan.add_argument("--friend", action="store_true", help="the advice is for a friend")
    plan.add_argument("--dry-run", action="store_true",
                      help="live: log the first tap instead of sending it")  # fmt: skip


def _load(path: Path, config: Config) -> Frame:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise InputError(f"cannot read image {path}: {exc}") from exc
    return decode_frame(raw, config.size, reject_blank=False)


def _say(plan: WarPlan) -> int:
    print("\n".join(plan.lines()))
    return 0 if plan.offer is not None else 1


def _live(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], object],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> int:
    directory = config.logging.dir
    # An older plan must not be taken for the answer to this one.
    (directory / PLAN_FILE).unlink(missing_ok=True)
    with RunControl(directory, war=True) as control:
        control.step(clock())
        hand = make_plan_hand(
            config, classifier, connect(),  # type: ignore[arg-type]
            member=args.member, enemy=args.enemy, dry_run=args.dry_run,
            save=dump_saver(config.capture.dir), sleep=sleep, clock=clock,
            halt=control.asked_to_halt,
        )  # fmt: skip
        result = hand.run()
        plan = None
        try:
            if hand.base is not None and hand.profile and result.status is not WarStatus.DRY:
                make = plan_for_friend if args.friend else plan_for_own
                plan = make(hand.profile, hand.base, hall=args.hall, camp=args.camp)
                picks = {"member": args.member, "enemy": args.enemy, "made_at": time.time()}
                write_json(directory / PLAN_FILE, picks | plan.as_dict())
        finally:
            # Only now: a page that sees the job finished finds its plan.
            control.finish(f"{WAR_REASON}{result.status.value}", clock())
    print(f"war-plan: {result.status.value} inputs={len(result.taps)} ({result.reason or '-'})")
    if plan is None:
        return 1
    said = _say(plan)
    return 1 if result.status in STOPS else said


def cmd_war_plan(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], object],
    locked: Callable[[str], contextlib.AbstractContextManager],
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    live = args.member is not None or args.enemy is not None
    saved = args.profile is not None or args.base is not None
    if live == saved or (live and None in (args.member, args.enemy)) or (args.dry_run and saved):
        raise InputError("war-plan needs --profile and --base, or --member and --enemy")
    camps = shipped_rules().camp
    if args.hall is not None and not 1 <= args.hall <= max(camps):
        raise InputError(f"--hall is a town hall from 1 to {max(camps)}")
    if args.camp is not None and not MIN_CAMP <= args.camp <= max(camps.values()):
        raise InputError(f"--camp is a number from {MIN_CAMP} to {max(camps.values())}")
    if live:
        if not all(1 <= n <= MOST_BASES for n in (args.member, args.enemy)):
            raise InputError(f"--member and --enemy are numbers from 1 to {MOST_BASES}")
        with locked("reading a profile and a base of the clan war"):
            return _live(args, config, classifier, connect, sleep, clock)
    if not args.profile:
        raise InputError("--base needs --profile: whose attack is it?")
    make = plan_for_friend if args.friend else plan_for_own
    base = None if args.base is None else _load(args.base, config)
    frames = [_load(path, config) for path in args.profile]
    return _say(make(frames, base, hall=args.hall, camp=args.camp))
